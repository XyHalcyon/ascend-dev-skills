"""S0 online orchestration. Only execute() can call a device workload."""
import argparse, contextlib, datetime, fcntl, json, os, platform, shutil, subprocess, sys, time, uuid
from pathlib import Path
from __main__ import (ROOT,TOOLS,name,need,read,write,js,sha,key,snapshot,files,packet,
                      event,lock,installed,stamp,current,verify_plans)
import survey
import device_access
HERE=Path(__file__).resolve()
KINDS=('benchmark','profiling','experiment')
ROUTES={'benchmark':('S2',[]),'profiling':('S3',['collect'])}
def register(sub):
    p=sub.add_parser('online',help='reviewed, one-stage-at-a-time device workflow',allow_abbrev=False)
    s=p.add_subparsers(dest='action',required=True)
    diag=s.add_parser('diagnose',help='read management access only, without a job or execution',allow_abbrev=False)
    diag.add_argument('--wait-seconds',type=int,default=0,help='only retry DEVICE_IN_USE, up to 900 seconds')
    for action in ('init','plan','review','decide','execute','status','analyze','check','recover'):
        t=s.add_parser(action,allow_abbrev=False)
        t.add_argument('job',type=Path)
        if action=='init':
            t.add_argument('spec',type=Path);t.add_argument('--kb',type=Path,required=True)
            t.add_argument('--preview-map',type=Path,help='static plans only. Permanently ineligible for approval')
        if action in ('plan','review','decide','execute','recover'):
            t.add_argument('kind',choices=KINDS)
        if action=='plan':
            t.add_argument('--tests',nargs='+',help='S5 proposed event designs, in replay order')
        if action in ('decide','execute'):
            t.add_argument('digest')
        if action=='decide':
            t.add_argument('decision',choices=('approve','decline'));t.add_argument('--reference',required=True)
        if action=='analyze':
            t.add_argument('--jobs',type=int,default=2)
            t.add_argument('--markdown',action='store_true')
            t.add_argument('--from-stage',type=Path,help='separate retrospective analysis of verified S0 evidence')
def cli(tool,args,*,cpu=False,timeout=None):
    entry=ROOT/TOOLS[tool]/'scripts/run.py' if tool else HERE.with_name('run.py')
    need(entry.is_file(),'missing '+str(entry))
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
    if cpu:env.update(ASCEND_RT_VISIBLE_DEVICES='',ASCEND_VISIBLE_DEVICES='none')
    r=subprocess.run([sys.executable,'-IB',str(entry),*map(str,args)],capture_output=True,text=True,
                     timeout=timeout,env=env,stdin=subprocess.DEVNULL)
    need(r.returncode==0,(tool or 'S0')+' '+str(args[0])+' failed: '+(r.stderr.strip() or r.stdout.strip())[-1000:])
    return r.stdout.strip()
def management():
    return ' '.join(device_access.mapping().split())
def environment():
    return dict(host=platform.node(),arch=platform.machine(),python=sys.version,interpreter=sys.executable,
        visibility={k:os.environ.get(k) for k in ('ASCEND_VISIBLE_DEVICES','ASCEND_RT_VISIBLE_DEVICES','NPU_VISIBLE_DEVICES')})
def tree(j):
    return dict(software=installed(),controller=snapshot(HERE.parents[1]),deployment=snapshot(j/'config'))
def resolve(root,val):
    return str((root/val).resolve(strict=True))
def compile_config(j,spec,settings):
    """Bind S2/S3 native manifests to the current discovery, ignoring old runtime & permissions."""
    stores={};paths={};versions=set()
    for kind,native in (('benchmark','benchmark'),('profiling','profile')):
        if not settings.get(kind):continue
        f=Path(resolve(spec.parent,settings[kind]));root=f.parent
        q=read(f);paths[str(f)]=sha(f)
        need(q.get('exclusive') is True and q.get('services'),'exclusive deployment required')
        versions.add((q['protocol'],q.get('version')))
        for stale in ['authorization_basis','benchmark_handoff','remaining_from','approval','approved','confirmation']:
            q.pop(stale,None)
        for item in ('benchmark','profile'):
            if q.get(item):q[item]=resolve(root,q[item])
        need(q.get(native),'provide user manifest for '+kind)
        if kind=='benchmark' and 'cases' in settings:
            ids=settings['cases']
            need(isinstance(ids,list) and ids and len(set(ids))==len(ids) and all(isinstance(i,str) for i in ids),'case selection')
            q.update(limit=len(ids),include=ids)
        if kind=='profiling':
            q['authorization_basis']='Independent diagnostic window. No runtime authorized by this specification.'
            q['budgets']['profile'].update(settings.get('profile_budget',{}))
        q.update(runtime=str(j/'runtime'),check_s1_snapshot=True)
        for token,svc in q['services'].items():
            name(token)
            for t in ('model_dir','start_script'):svc[t]=resolve(root,svc[t])
            svc['s1']=str(j/'survey'/token/'inputs/inventory')
            need(stores.setdefault(token,svc)==svc,'different deployments share service name '+token)
        write(j/'config'/(kind+'.json'),q)
    need(stores and len(versions)==1,'one release/protocol per task')
    return stores,paths
def initialize(a):
    j=a.job;spec=a.spec.resolve(strict=True);kb=a.kb.resolve(strict=True);settings=read(spec)
    need(not j.exists() and kb.is_dir() and not j.is_relative_to(kb),'fresh job outside knowledge required')
    need(set(settings)<={'goal','benchmark','profiling','precision','framework','platform_dir','cases','profile_budget'},'unknown online settings')
    need(settings['goal'].strip() and isinstance(settings['framework'],list) and settings['framework'] and settings['precision'],'goal/framework/precision')
    j.mkdir(parents=True,mode=0o700)
    raw=sha(spec);stores,paths=compile_config(j,spec,settings)
    paths[str(spec)]=raw
    live=a.preview_map is None
    mapping=management() if live else None
    plat=Path(resolve(spec.parent,settings['platform_dir'])) if settings.get('platform_dir') else None
    surveys={}
    for alias,svc in stores.items():
        dest=j/'survey'/alias
        survey.run(argparse.Namespace(job=dest,kb=kb,framework=settings['framework'],platform_dir=plat,
            model_dir=Path(svc['model_dir']),start_script=Path(svc['start_script']),live=live,
            mapping=a.preview_map,precision=settings['precision'],shared_runtime=j/'runtime'))
        inv=dest/'inputs/inventory';e=read(inv/'environment.json')
        if live:
            need(e.get('origin')=='npu-smi' and e.get('mapping_status')=='observed','missing live device binding')
            need(mapping==' '.join((dest/'mapping.txt').read_text().split()),'device assignment changed')
        surveys[alias]=snapshot(dest/'inputs')
    # Native collector verifies the S1 framework cache in this task database.
    need((j/'runtime/task.db').is_file(),'missing S1 runtime')
    if live:need(management()==mapping,'mapping changed during discovery')
    d=dict(schema='online/1',job=str(j),nonce=uuid.uuid4().hex,goal=settings['goal'],tree=tree(j),
           environment=environment(),mode='live' if live else 'preview',kb=str(kb),registry=snapshot(kb),
           sources=paths,mapping=mapping,surveys=surveys)
    cfg=dict(d,revision=key(d));write(j/'online.json',cfg)
    write(j/'status.json',dict(revision=cfg['revision'],gates={}))
    event(j,'DISCOVERY',revision=cfg['revision'],mode=d['mode'])
    return dict(mode=d['mode'],services=list(stores),next='online plan',workloads_started=0)
def validate(j,c,s):
    need(c['job']==str(j) and s['revision']==c['revision']==key({k:v for k,v in c.items() if k!='revision'}),'job changed or relocated')
    need(tree(j)==c['tree'] and snapshot(Path(c['kb']))==c['registry'],'software, configuration or registry changed')
    need(all(sha(Path(p))==v for p,v in c['sources'].items()),'source specification changed')
    need(environment()==c['environment'],'execution environment changed')
    for token,h in c['surveys'].items():
        need(snapshot(j/'survey'/name(token)/'inputs')==h,'inventory changed')
def native(j,k,act,*args):
    tool,pre=ROUTES[k]
    return cli(tool,[*pre,act,*args],cpu=act=='plan')
def store_gate(j,c,s,k,folder,details,blocked):
    info=dict(revision=c['revision'],mode=c['mode'],kind=k,folder=folder.name,details=details,
              review=sha(folder/'Review.md'),blocked=blocked)
    code=key(info);write(folder/'scope.json',info)
    phase='BLOCKED' if blocked else 'PREVIEW_ONLY' if c['mode']!='live' else 'WAITING_APPROVAL'
    s['gates'][k]=dict(digest=code,folder=folder.name,state=phase)
    write(j/'status.json',s);event(j,'PLAN',kind_name=k,digest=code,state=phase)
    return dict(kind=k,digest=code,state=phase,review=str(folder/'Review.md'),blocked=blocked)
def verify(j,c,s,k):
    g=s['gates'][k];p=j/name(g['folder']);info=read(p/'scope.json')
    need(key(info)==g['digest'] and info['revision']==c['revision'] and info['kind']==k and info['folder']==p.name and
         info['mode']==c['mode'] and sha(p/'Review.md')==info['review'],'scope or review changed')
    d=info['details']
    if k in ROUTES:
        need(sha(p/'plan.json')==d['plan_sha'] and snapshot(p/'private')==d['private_sha'],'native plan changed')
        plan=read(p/'plan.json')
        need(plan['plan_id']==d['native_id'] and plan['directory']==str(p),'unbound native plan')
        need(all(sha(Path(f))==fp for f,fp in plan['bindings'].items()),'changed input, replan required')
    else:
        for path,h in d['bound'].items():need(sha(Path(path))==h,'experiment evidence changed')
    return g,p,info
def collect_plan(j,c,s,k,folder):
    spec=j/'config'/(k+'.json');need(spec.is_file(),'missing native configuration')
    q=read(spec)
    if k=='profiling' and s['gates'].get('benchmark',{}).get('state')=='COMPLETE':
        _,src,_=verify(j,c,s,'benchmark')
        q['benchmark_handoff']=str(src/'execution/handoff.json')
        spec=j/(folder.name+'.json');write(spec,q)
    native(j,k,'plan',spec,folder)
    p=read(folder/'plan.json')
    need(p['phase']==('benchmark' if k=='benchmark' else 'profile'),'phase mismatch')
    blockers=list(p['blockers'])
    if not p['services']:blockers.append('no scheduled service')
    for run in p['services']:
        need(run['warmup']['min_runs']>=1,'independent warmup required')
        ranks=p['deployments'][run['service']]['ranks']
        env=read(j/'survey'/run['service']/'inputs/inventory/environment.json')
        need(set(ranks)<={r['chip_logic_id'] for r in env['device_mapping']['rows']},'unexpected rank mapping')
    if not blockers and c['mode']=='live':
        try:native(j,k,'inspect',folder)
        except ValueError as e:blockers.append(str(e))
    details=dict(native_id=p['plan_id'],plan_sha=sha(folder/'plan.json'),private_sha=snapshot(folder/'private'),
                 summary=p['summary'],services=list(p['deployments']))
    return store_gate(j,c,s,k,folder,details,blockers)
def analysis_root(j,s):
    return j/name(s.get('analysis','analysis'))
def result_path(job,state,label):
    ref=state['steps'][label]
    p=job/ref['location']
    need(ref['status']=='COMPLETED' and p.resolve().parent==job/'artifacts' and snapshot(p)==ref['digest'],'invalid stage '+label)
    return p
def experiment_plan(j,c,s,folder,ids):
    job=analysis_root(j,s);need(ids and len(ids)==len(set(ids)) and (job/'state.json').is_file(),'select pending S5 questions after analysis')
    cli(None,['check',job],cpu=True)
    _,state=current(job);verify_plans(job,state)
    audit=result_path(job,state,'audit')
    ledger=result_path(job,state,'ledger')
    results=packet(audit)['data']['results']
    designs=[]
    for q in ids:
        entry=results[name(q)]
        gate=state['gates']['trial-'+q]
        t=entry['design']
        need(entry['status']=='pending' and gate['decision']=='WAITING_APPROVAL' and t['mode']=='propose' and t['format']=='events','pending event design required')
        designs.append(t)
    first=designs[0]['match'];trace=first['trace'];op=first['op']
    need(trace and op and not trace.startswith('-') and not op.startswith('-'),'invalid selector')
    plan=json.loads(cli('S5',['replay',ledger,trace,op,'--top',len(ids)],cpu=True))
    z=plan['plan'];groups=z['groups']
    need(len(groups)==len(ids),'unreviewed shape or incomplete selection')
    for t,r in zip(designs,groups):
        m=t['match']
        need((trace,op,r['source_shape'],r['precision'])==(m['trace'],m['op'],m['shape'],m['precision']),'shape/precision or order mismatch')
        need((t['warmup'],t['pairs'],t['baseline'],t['candidate'],t.get('cost_variant'))==
             (z['warmups'],z['paired_iterations'],*z['variants'],'copy'),'test protocol differs from runner')
        need(all(z.get(k)==v for k,v in t['controls'].items()),'runner does not implement one or more controls')
    bound={str(f):sha(f) for f in [ledger/'data.json',ledger/'id',audit/'data.json',audit/'id',job/'agent/design.json',job/'agent/operations.json']}
    lines=['# 专项实验确认单','仅使用逻辑卡 0。合成张量独立计时，不启动服务。仅可判断局部耗时。','']
    for t,g in zip(designs,groups):
        lines.extend(['## '+t['id']+' '+t['question'],t['prior']+' '+t['missing'],
                      f"{trace} · {op} · {g['precision']} · M={g['m']} K={g['k']} N={g['n']}",
                      t['method'],t['accept']+' '+t['reject'],t['cost']+' '+t['risk']+' '+t['stop'],''])
    lines.append(f"每个形状独立预热 {z['warmups']} 轮，正式 {z['paired_iterations']} 对。分别记录转置视图、连续布局和向预分配缓冲区实际写入转置权重的耗时。校验输出等价性。")
    folder.mkdir();(folder/'Review.md').write_text('\n\n'.join(lines)+'\n')
    return store_gate(j,c,s,'experiment',folder,dict(native_id=plan['plan_id'],query=z,ledger=str(ledger),
        bound=bound,tests=ids,analysis=str(job)),[])
def authorize(j,c,s,k,digest,action,reference):
    g,p,info=verify(j,c,s,k)
    need(c['mode']=='live' and not info['blocked'] and g['state']=='WAITING_APPROVAL' and g['digest']==digest,'not a current approvable plan')
    need(0<len(reference.strip())<=240 and reference.strip() not in (digest,info['details']['native_id']),'need explicit user reply reference')
    need(all(v.get('ref')!=reference.strip() for v in s['gates'].values()),'separate user confirmation for each phase')
    decision=dict(revision=c['revision'],digest=digest,kind=k,ref=reference.strip(),action=action,at=stamp())
    with (p/'authorization.json').open('x') as f:
        f.write(js(decision));f.flush();os.fsync(f.fileno())
    g.update(ref=reference.strip(),state='APPROVED' if action=='approve' else 'DECLINED',authorization=key(decision))
    write(j/'status.json',s);event(j,'USER_DECISION',stage=k,digest=digest,action=action)
    return dict(kind=k,state=g['state'],executed=False)
def permitted(j,c,s,k,h):
    g,p,info=verify(j,c,s,k)
    need(g['digest']==h and g['state']=='APPROVED' and c['mode']=='live' and not info['blocked'],'execution blocked: separate approval for this live digest required')
    d=read(p/'authorization.json')
    need(g['authorization']==key(d) and d['action']=='approve' and d['digest']==h and d['kind']==k and
         d['revision']==c['revision'] and d['ref']==g['ref'],'invalid authorization')
    age=(datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(d['at'])).total_seconds()
    need(0<=age<=86400,'approval expired')
    need(not any((p/f).exists() for f in ('consumed.json','decision.json','execution','observation')),'already attempted')
    need(not any(v['state'] in ('RUNNING','INTERRUPTED','FAILED') for v in s['gates'].values()),'resolve interrupted work before another launch')
    return g,p,info['details']
def validate_output(k,p,d,g):
    if k=='experiment':
        dest=p/'observation';doc=packet(dest);obj=doc['data']
        need(doc['kind']=='trial' and obj['query']==d['query'] and obj['approval']==d['native_id'] and obj['confirmation']==g['ref'],'trial binding')
        need(obj['rows']['events'] and all(x['check'] for x in obj['rows']['events']),'invalid trial')
        return snapshot(dest)
    e=p/'execution';h=read(e/'handoff.json');plan=read(p/'plan.json')
    need(not (e/'failure.json').exists() and h['valid'] is True and h['plan']==d['native_id'] and h['stage']==plan['phase'],'failed execution')
    dec=read(p/'decision.json')
    need(dec['reference']==g['ref'] and dec['plan']==h['plan'],'decision mismatch')
    need(len(h['rows'])==plan['summary']['formal_requests'] and set(h['approved'])=={q['key'] for q in plan['services']},'incomplete handoff')
    checks={}
    for q in plan['services']:
        sub=e/name(q['key'])
        need(h['quality'][q['key']]['verified'] is True,'unverified evidence')
        for f in ('complete.json','released.json','run/execution.jsonl'):checks[q['key']+'/'+f]=sha(sub/f)
        if k=='profiling':
            need((sub/'run/accepted/profile-0').is_dir() and (sub/'trace').is_dir(),'missing capture')
    if k=='benchmark':checks['results']=sha(e/'results.csv')
    return key([sha(e/'handoff.json'),checks])
def collect_result(j,s,k,g,p,d):
    g['output']=validate_output(k,p,d,g)
    g['state']='COMPLETE'
    write(j/'status.json',s);event(j,'ACCEPTED',stage=k,digest=g['output'])
    return dict(kind=k,state='COMPLETE',result=g['output'],next='online analyze')
def execute(j,c,s,k,h):
    g,p,d=permitted(j,c,s,k,h)
    # A process lock across controllers in the same container. Never open a driver for locking.
    fd=os.open('/tmp/ascend-s0-device.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,'r+b') as handle:
        import stat
        need(stat.S_ISREG(os.fstat(fd).st_mode) and os.fstat(fd).st_uid==os.geteuid(),'unsafe controller lock')
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        need(c['mapping']==management(),'live device mapping changed')
        if k in ROUTES:native(j,k,'inspect',p)
        else:
            run=Path(d['analysis']);cli(None,['check',run],cpu=True)
            q=d['query']
            args=['replay',d['ledger'],q['trace'],q['operator'],'--top',len(d['tests'])]
            need(json.loads(cli('S5',args,cpu=True))==dict(plan_id=d['native_id'],plan=q),'replay changed')
        validate(j,c,s);permitted(j,c,s,k,h)
        with (p/'consumed.json').open('x') as f:
            f.write(js(dict(digest=h,started=stamp())));f.flush();os.fsync(f.fileno())
        g['state']='RUNNING';write(j/'status.json',s);event(j,'EXECUTE',stage=k,digest=h)
        try:
            if k in ROUTES:
                native(j,k,'run',p,'--approve',d['native_id'],'--user-confirmation',g['ref'])
            else:
                cli('S5',[*args,'--approve',d['native_id'],'--confirmation',g['ref'],'--out',p/'observation'])
            return collect_result(j,s,k,g,p,d)
        except BaseException as exc:
            g['state']='FAILED';g['error']=str(exc)[-700:];write(j/'status.json',s);event(j,'STOP_NO_RETRY',stage=k)
            raise
def publish_inputs(j,c,s,jobs):
    packet_args=[];caps=[];tables=[];counts=set();hardware=set()
    for n in c['surveys']:
        root=j/'survey'/n/'inputs'
        packet_args.extend(['--packet','env-'+n,root/'inventory'])
        if (root/'models0').is_dir():packet_args.extend(['--packet','model-'+n,root/'models0'])
        if (root/'hardware0').is_dir():
            identity=packet(root/'hardware0')['data']['resolution']['identity']
            if identity not in hardware:
                packet_args+=['--packet','hardware-'+n,root/'hardware0'];hardware.add(identity)
    if len(hardware)>1:raise ValueError('use separate workflows for heterogeneous hardware')
    ready={}
    for k in ROUTES:
        if s['gates'].get(k,{}).get('state')!='COMPLETE':continue
        g,p,info=verify(j,c,s,k)
        need(validate_output(k,p,info['details'],g)==g['output'],'changed execution evidence')
        ready[k]=g['output'];plan=read(p/'plan.json')
        if k=='benchmark':
            # Preserve the link to the exact inventory used to launch each service.
            result=p/'service'
            if not result.exists():
                tmp=p/('partial-'+uuid.uuid4().hex)
                bind=[v for n in plan['deployments'] for v in ('--service-inventory',n,j/'survey'/n/'inputs/inventory')]
                stream=read(plan['source'])['protocol']!='async_video'
                if stream:
                    need(len(plan['deployments'])==1,'one stream endpoint per analytical cohort')
                    bind=['--inventory',bind[-1]]
                cli('S2',['analyze',p,tmp,'--measurement',plan['plan_id'],*bind],cpu=True)
                packet(tmp);tmp.rename(result)
            packet_args+=['--packet','service',result]
            if read(plan['source'])['protocol']=='async_video':
                tables+=['--table','export',p/'execution/results.csv']
        else:
            for i,q in enumerate(plan['services']):
                service=q['service'];run=p/'execution'/name(q['key'])
                alias='capture'+str(i+1)
                counts.add(len(plan['deployments'][service]['ranks']))
                caps+=['--capture',alias,run/'run/accepted/profile-0','--sidecar',alias,run/'trace']
                raw=read(p/'private'/(q['key']+'.json'))
                for path in raw['required_paths']:caps+=['--require',alias,path]
    need(ready and len(counts)<=1,'supply accepted measurements with compatible ranks')
    token=key(ready)[:16]
    st=j/('observations-'+token)
    if (st/'stage.json').is_file() and read(st/'stage.json').get('ready'):
        seal=read(st/'stage.json')
        need(s.get('stages',{}).get(token)==sha(st/'stage.json') and seal['outputs']==files(st/'inputs'),'prepared evidence changed')
        return st,token
    cli(None,['prepare',st,'--jobs',jobs,*packet_args,*caps,*tables,*(['--expect',next(iter(counts))] if counts else [])],cpu=True)
    s.setdefault('stages',{})[token]=sha(st/'stage.json')
    write(j/'status.json',s)
    return st,token
def analyze(a,c,s):
    j=a.job;need(1<=a.jobs<=8,'invalid worker count')
    if a.from_stage:
        need(c['mode']=='preview','archived evidence requires preview mode')
        st=a.from_stage.resolve(strict=True)
        need(not any(v['state']=='COMPLETE' for v in s['gates'].values()),'cannot mix archived evidence with new runs')
        token=key([str(st),sha(st/'stage.json')])[:16]
    else:
        need(c['mode']=='live','preview requires existing observations')
        st,token=publish_inputs(j,c,s,a.jobs)
    sd=read(st/'stage.json')
    need(sd.get('ready') and files(st/'inputs')==sd['outputs'],'damaged or incomplete observation set')
    base=j/('analysis-'+token)
    job=base
    if s['gates'].get('experiment',{}).get('state')=='COMPLETE':
        g,p,info=verify(j,c,s,'experiment');d=info['details']
        need(d['analysis']==str(base) and g['output']==validate_output('experiment',p,d,g),'trial changed or unrelated evidence')
        job=j/('review-'+token)
    if not job.exists():
        cli(None,['init',job,'--inputs',st/'inputs','--kb',c['kb'],'--goal',c['goal'],*(['--markdown'] if a.markdown else [])],cpu=True)
    need(Path(read(job/'task.json')['inputs'])==st/'inputs','observation mismatch')
    if job!=base:
        # Keep the original hypotheses and baseline untouched. Require new judgments.
        for f in ('operations.json','design.json'):
            dst=job/'agent'/f
            if not dst.exists():shutil.copyfile(base/'agent'/f,dst)
            need(sha(dst)==sha(base/'agent'/f),'experimental design changed')
        dst=job/'agent/trials'/p.name
        if not dst.exists():shutil.copytree(p/'observation',dst)
        need(snapshot(dst)==g['output'],'trial packet mismatch')
    s.update(analysis=job.name,stage=str(st));write(j/'status.json',s)
    cli(None,['resume',job],cpu=True)
    cli(None,['check',job],cpu=True)
    state=read(job/'state.json')
    out=dict(task=str(job),scope='historical' if a.from_stage else 'current',status=state['status'],todo=state['todo'],
             pending=list(state['gates']),agent=str(job/'agent'),issues=state['issues'])
    if state['steps'].get('verify',{}).get('status')=='COMPLETED':
        out['report']=str(result_path(job,state,'report')/('report.md' if read(job/'task.json')['markdown'] else 'report.docx'))
    event(j,'ANALYSIS',**out)
    return out
def summary(j,c,s,check=False):
    out=dict(mode=c['mode'],stages={},analysis=s.get('analysis'),workloads_attempted=0)
    for k,r in s['gates'].items():
        if check:
            g,p,info=verify(j,c,s,k)
            if g['state']=='COMPLETE':
                need(validate_output(k,p,info['details'],g)==g['output'],'changed run')
            if g['state']=='APPROVED':permitted(j,c,s,k,g['digest'])
        out['stages'][k]={a:r[a] for a in ['digest','state','error'] if a in r}
        if (j/name(r['folder'])/'consumed.json').is_file():out['workloads_attempted']+=1
    if check and s.get('analysis'):out['analysis_check']=cli(None,['check',analysis_root(j,s)],cpu=True)
    return out
def handle(a,j,c,s):
    act=a.action
    if act=='status':return summary(j,c,s)
    validate(j,c,s)
    if act=='check':return summary(j,c,s,True)
    if act=='analyze':return analyze(a,c,s)
    k=a.kind
    if act=='plan':
        need(not any(x['state'] in ('FAILED','INTERRUPTED','RUNNING') for x in s['gates'].values()),'review interrupted attempt before planning')
        need(not a.tests or k=='experiment','unexpected questions')
        prior=s['gates'].get(k,{})
        need(prior.get('state') in (None,'BLOCKED','WAITING_APPROVAL','PREVIEW_ONLY'),'cannot replace a decided plan')
        path=j/(k+'-'+uuid.uuid4().hex[:12])
        if k in ROUTES:return collect_plan(j,c,s,k,path)
        return experiment_plan(j,c,s,path,a.tests)
    if act=='decide':return authorize(j,c,s,k,a.digest,a.decision,a.reference)
    if act=='execute':return execute(j,c,s,k,a.digest)
    g,p,info=verify(j,c,s,k)
    if act=='review':
        text=(p/'Review.md').read_text()
        if c['mode']=='preview':
            text=text.replace('待用户明确确认。仅授权本阶段，其他阶段须另行确认。','仅预览。需在设备探测恢复后重新生成正式方案。')
            print('预览任务禁止授权和执行。')
        print(text)
        return dict(kind=k,mode=c['mode'],state=g['state'],digest=g['digest'],blocked=info['blocked'])
    if act=='recover':
        need(g['state'] in ('RUNNING','FAILED','INTERRUPTED') and (p/'consumed.json').is_file(),'no interrupted work')
        need(read(p/'consumed.json')['digest']==g['digest'] and key(read(p/'authorization.json'))==g['authorization'],'missing authorization receipt')
        return collect_result(j,s,k,g,p,info['details'])
    raise ValueError('unknown online action')
def route(a):
    if a.action=='diagnose':
        report=device_access.diagnose(a.wait_seconds)
        print(js(report))
        if report['status']=='BLOCKED':sys.exit(2)
        return
    try:
        j=a.job
        if a.action=='init':result=initialize(a)
        elif a.action=='status' and (j/'blocked.json').is_file():result=read(j/'blocked.json')
        else:
            with lock(j):
                c=read(j/'online.json');s=read(j/'status.json')
                result=handle(a,j,c,s)
        print(js(result))
    except device_access.Unavailable as e:
        if a.action=='init':
            write(j/'blocked.json',dict(e.report,stage='management',checked_at=stamp()))
        elif a.action=='execute':
            event(j,'DEVICE_UNAVAILABLE',stage=a.kind,diagnosis=e.report)
        raise
    except (subprocess.SubprocessError,IndexError,AttributeError) as e:
        raise ValueError('online request stopped: '+str(e)) from e
