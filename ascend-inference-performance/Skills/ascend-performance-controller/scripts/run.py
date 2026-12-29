"""S0. Offline by default. Explicit online actions use a separate journal."""
import argparse, datetime, hashlib, json, os, re, sys, subprocess, tempfile, fcntl, uuid
from pathlib import Path
from contextlib import contextmanager
ROOT=Path(__file__).resolve().parents[2]
TOOLS=dict(S1='ascend-discovery', S2='ascend-benchmark', S3='ascend-profile', S4='ascend-reason',
           S5='ascend-trials', S9='ascend-knowledge')
ALLOW=dict(S1={'snapshot'}, S2={'analyze','reconcile-offline'}, S3={'extract-depth','measure','link','depth-index','coverage'},
           S4={'pool','roofline','semantics','space','gaps','reassess','synthesis','synthesis-check'},
           S5={'trial-plan','trial-audit'}, S9={'verify','resolve','attest'})
GATES=('benchmark','profiling','supplement','experiment')
def need(v,s):
    if not v: raise ValueError(s)
def js(x):return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True)
def key(x):return hashlib.sha256(js(x).encode()).hexdigest()
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write(p,x):
    p=Path(p);p.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile('w',dir=p.parent,delete=False,encoding='utf8') as f:
        f.write(js(x)+'\n');f.flush();os.fsync(f.fileno())
    os.replace(f.name,p)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def files(p):
    need(not p.is_symlink() and p.exists(),'missing or linked path '+str(p))
    if p.is_file():return {'.':sha(p)}
    out={}
    for f in sorted(p.rglob('*')):
        need(not f.is_symlink(),'linked input not accepted '+str(f))
        if f.is_file() and '__pycache__' not in f.parts and f.name!='.DS_Store':out[str(f.relative_to(p))]=sha(f)
    return out
def snapshot(p):return key(files(p))
def name(s):
    need(re.fullmatch(r'[\w-]+',s) and len(s)<=90,'invalid name '+s);return s
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def packet(p):
    x=read(p/'data.json');need((p/'id').read_text().strip()==sha(p/'data.json'),'packet digest mismatch '+str(p))
    need(isinstance(x,dict) and isinstance(x.get('data'),dict) and isinstance(x.get('meta'),dict),'malformed packet')
    need(x.get('format')=='observations/1' and x.get('meta',{}).get('contract')=='ascend/1','unsupported packet')
    return x
def installed():
    return {k:snapshot(ROOT/d) for k,d in TOOLS.items() if (ROOT/d/'scripts/run.py').is_file()}
def baseline(config):
    root=Path(config['inputs'])
    return dict(inputs=files(root),tools=installed(),controller=snapshot(Path(__file__).resolve().parents[1]),
        kb=snapshot(Path(config['kb'])) if config.get('kb') else None)
@contextmanager
def lock(job):
    with (job/'.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
def event(job,kind,**x):
    with (job/'history.jsonl').open('a',encoding='utf8') as f:
        f.write(js(dict(at=stamp(),event=kind,**x))+'\n');f.flush();os.fsync(f.fileno())
def create(a):
    job=a.job;root=a.inputs.resolve()
    need(root.is_dir() and root!=job and root not in job.parents and job not in root.parents,'separate input and output')
    cfg=dict(inputs=str(root),goal=a.goal,mode='offline',kb=str(a.kb.resolve()) if a.kb else None,
             tasks=a.only or ['all'],rated_only=a.rated_only,markdown=a.markdown,environment=a.environment or 'unspecified')
    if a.kb:need(a.kb.resolve() not in job.parents and a.kb.resolve()!=job,'keep KB separate')
    snap=baseline(cfg)
    cfg['job_id']=uuid.uuid4().hex
    cfg['snapshot']=snap;cfg['revision']=key(cfg)
    job.mkdir(parents=True,exist_ok=False)
    write(job/'task.json',cfg)
    write(job/'state.json',dict(status='READY',revision=cfg['revision'],steps={},gates={},todo=[],issues=[]))
    (job/'agent').mkdir()
    event(job,'CREATED',revision=cfg['revision']);print(job,cfg['revision'])
def current(job):
    cfg=read(job/'task.json');state=read(job/'state.json')
    need(state['revision']==cfg['revision']==key({k:v for k,v in cfg.items() if k!='revision'}),'task configuration changed')
    try: valid=baseline(cfg)==cfg['snapshot']
    except (ValueError,OSError):valid=False
    if not valid:
        state['status']='STALE';write(job/'state.json',state);event(job,'INPUT_OR_CODE_CHANGED')
        raise ValueError('STALE: input, tool or registry changed; preserve this task and init a new revision')
    return cfg,state
def summary(s):
    return dict(status=s['status'],steps={k:v['status'] for k,v in s['steps'].items()},issues=s['issues'],todo=s['todo'],
                gates={k:[g['decision'],g['id']] for k,g in s['gates'].items()})
def proposal(job,s,label,kind,detail):
    name(label);need(kind in GATES,'unknown approval kind')
    payload=dict(task=s['revision'],kind=kind,label=label,plan=detail)
    pid=key(payload)
    if label not in s['gates'] or s['gates'][label]['id']!=pid:
        s['gates'][label]=dict(id=pid,decision='WAITING_APPROVAL',payload=payload)
        write(job/'approvals'/(pid+'.json'),payload);event(job,'PROPOSED',label=label,plan=pid)
    return pid
def verify_plans(job,s):
    for label,g in s['gates'].items():
        p=g['payload']
        need(key(p)==g['id'] and p['task']==s['revision'] and p['label']==label,'proposal binding mismatch')
        need(read(job/'approvals'/(g['id']+'.json'))==p,'changed proposal')
        if label.startswith('trial-'):
            need(p['plan']['design_sha']==sha(job/'agent/design.json'),'trial design changed; resume')
def decision(a,s):
    g=s['gates'][a.label]
    need(g['decision']=='WAITING_APPROVAL' and g['id']==a.plan==key(g['payload']),'stale, replayed or wrong plan')
    need(read(a.job/'approvals'/(g['id']+'.json'))==g['payload'],'proposal modified')
    if a.label.startswith('trial-'):
        need(g['payload']['plan'].get('design_sha')==sha(a.job/'agent/design.json'),'trial design changed; resume before recording decisions')
    need(a.reference.strip(),'explicit user confirmation reference required')
    g.update(decision='CONFIRMED_OFFLINE' if a.action=='approve' else 'DECLINED',ref=a.reference)
    event(a.job,'DECISION_RECORDED',label=a.label,action=a.action,plan=a.plan,ref=a.reference)
    print(g['decision'],'no device operation is available')
class Pause(Exception):pass
class Flow:
    def __init__(self,a,c,s):
        self.a=a;self.c=c;self.s=s;self.job=a.job;self.inputs=Path(c['inputs']);self.art=self.job/'artifacts'
        self.art.mkdir(exist_ok=True)
        self.agent=self.job/'agent'
        self.visited=set();self.results={};self.reused=0;self.ran=0
    def save(self):write(self.job/'state.json',self.s)
    def issue(self,k,e):
        self.s['issues'].append(dict(step=k,reason=str(e)[-750:]))
        event(self.job,'ISSUE',stage=k,reason=str(e)[-750:])
    def call(self,k,tool,cmd,args,out=True):
        name(k);need(k not in self.visited,'stage name collision '+k);self.visited.add(k)
        need(cmd in ALLOW[tool] and '--probe' not in args,'offline command disabled')
        steps=self.s['steps'];prev=steps.get(k,{})
        if tool not in self.c['snapshot']['tools']:
            self.issue(k,tool+' not installed');steps[k]=dict(status='BLOCKED');return
        args=[str(v) for v in args]
        deps={str(p):snapshot(p) for p in map(Path,args) if p.is_absolute() and p.exists()}
        signature=key([self.c['revision'],tool,cmd,args,deps])
        if prev.get('sig')==signature and prev.get('status')=='COMPLETED':
            dst=self.job/prev['location']
            try:
                if snapshot(dst)==prev['digest']:
                    self.results[k]=dst;self.reused+=1;return dst
            except (OSError,ValueError):pass
            event(self.job,'DAMAGED',stage=k)
        if prev.get('status')=='RUNNING':event(self.job,'INTERRUPTED',stage=k)
        loc=Path('artifacts')/(k+'-'+uuid.uuid4().hex[:10]);dst=self.job/loc
        info=steps[k]=dict(status='RUNNING',tool=tool,command=cmd,sig=signature,location=str(loc))
        self.save();event(self.job,'START',stage=k,tool=tool)
        try:
            run=[sys.executable,'-IB',str(ROOT/TOOLS[tool]/'scripts/run.py'),cmd]+[str(dst) if v=='@OUT' else v for v in args]
            env=dict(os.environ,ASCEND_RT_VISIBLE_DEVICES='',ASCEND_VISIBLE_DEVICES='none',PYTHONDONTWRITEBYTECODE='1')
            proc=subprocess.run(run,capture_output=True,text=True,env=env,timeout=self.a.timeout)
            need(proc.returncode==0,proc.stderr[-720:] or proc.stdout[-720:] or 'command failed')
            if not out:
                dst.mkdir();write(dst/'result.json',json.loads(proc.stdout) if proc.stdout.strip().startswith('{') else {'text':proc.stdout})
            need(dst.is_dir() and files(dst),'missing stage output')
            if (dst/'data.json').exists():packet(dst)
            if out and cmd!='synthesis':need((dst/'data.json').exists(),'expected evidence packet')
            if cmd=='synthesis' and '--review' in args:need((dst/('report.md' if '--markdown' in args else 'report.docx')).is_file(),'expected document')
            need(all(snapshot(Path(p))==v for p,v in deps.items()),'dependency changed during execution')
            info.update(status='COMPLETED',digest=snapshot(dst));self.results[k]=dst;self.ran+=1
            event(self.job,'COMPLETE',stage=k,digest=info['digest'])
            self.save()
            if self.a.pause_after==k:raise Pause(k)
            return dst
        except (ValueError,OSError,subprocess.TimeoutExpired,KeyError) as exc:
            info['status']='BLOCKED';self.issue(k,exc);self.save();event(self.job,'FAILED',stage=k,reason=str(exc)[-640:])
    def todo(self,msg):
        self.s['todo'].append(msg)
    def run(self):
        from workflow import dispatch
        self.s.update(status='RUNNING',issues=[],todo=[])
        self.active_gates=set()
        self.s['agent_digest']=snapshot(self.agent)
        if (self.job/'delivery.json').exists():(self.job/'delivery.json').rename(self.job/'previous_delivery.json')
        self.save()
        try:dispatch(self)
        except Pause as e:
            self.s['status']='PAUSED';self.todo('resume after '+str(e));event(self.job,'PAUSE',stage=str(e),executed=self.ran,reused=self.reused);self.save();return
        except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError) as e:self.issue('workflow',e)
        for k in list(self.s['gates']):
            if k.startswith('trial-') and k not in self.active_gates:
                event(self.job,'RETIRED',label=k,plan=self.s['gates'].pop(k)['id'])
        for k,r in self.s['steps'].items():
            if k not in self.visited:r['status']='STALE'
        try:verify_plans(self.job,self.s)
        except (ValueError,OSError,KeyError,TypeError) as e:self.issue('proposal',e)
        usable=any(x not in ('registry','resolve','ingest') for x in self.results)
        self.s['status']=('PARTIAL' if usable else 'BLOCKED') if self.s['issues'] else (
            'WAITING_APPROVAL' if any(g['decision']=='WAITING_APPROVAL' for g in self.s['gates'].values()) else (
            'NEEDS_AGENT' if self.s['todo'] else 'COMPLETED'))
        if self.s['agent_digest']!=snapshot(self.agent) or baseline(self.c)!=self.c['snapshot']:
            self.s['status']='STALE';self.save();raise ValueError('inputs changed during execution')
        self.save()
        write(self.job/'delivery.json',dict(status=self.s['status'],revision=self.c['revision'],artifacts={
            k:dict(path=str(v),digest=self.s['steps'][k]['digest'],files=files(v)) for k,v in self.results.items()},
            pending=self.s['todo'],issues=self.s['issues'],approval={k:v['decision'] for k,v in self.s['gates'].items()}))
        event(self.job,'FINISH',status=self.s['status'],executed=self.ran,reused=self.reused)
def main():
    os.umask(0o077)
    import portable,zipfile,survey,online
    p=argparse.ArgumentParser(description='S0 controller. Device operations require online execute.');sub=p.add_subparsers(dest='cmd',required=True)
    portable.register(sub)
    survey.register(sub)
    online.register(sub)
    for cmd in ['init','resume','status','check','propose','decide','show']:
        q=sub.add_parser(cmd);q.add_argument('job',type=Path)
        if cmd=='show':
            q.add_argument('step');q.add_argument('--keys',nargs='+');q.add_argument('--list',action='store_true')
            q.add_argument('--section',choices=('candidates','facts','results','items','review','references','index'))
        if cmd=='init':
            q.add_argument('--markdown',action='store_true',help='CPU-only field report without Word libraries')
            q.add_argument('--inputs',type=Path,required=True);q.add_argument('--kb',type=Path);q.add_argument('--goal',required=True)
            q.add_argument('--only',nargs='+',choices=['environment','benchmark','profile','analysis'])
            q.add_argument('--environment');q.add_argument('--rated-only',action='store_true')
        if cmd=='resume':
            q.add_argument('--pause-after');q.add_argument('--timeout',type=int,default=1800)
        if cmd in ('propose','decide'):q.add_argument('label')
        if cmd=='propose':q.add_argument('kind',choices=GATES);q.add_argument('details',type=Path)
        if cmd=='decide':q.add_argument('plan');q.add_argument('action',choices=['approve','decline']);q.add_argument('--reference',required=True)
    a=p.parse_args()
    if a.cmd=='doctor':return survey.doctor()
    if hasattr(a,'job'):a.job=a.job.resolve()
    if a.cmd=='online':return online.route(a)
    if a.cmd=='survey':return survey.run(a)
    if a.cmd in ('prepare','pack','unpack'):
        try:return portable.transfer(a)
        except (subprocess.CalledProcessError,zipfile.BadZipFile) as e:sys.exit('S0 transfer: '+str(e))
    if a.cmd=='init':return create(a)
    with lock(a.job):
        cfg,s=current(a.job)
        if a.cmd=='show':
            if a.step=='proposals':
                verify_plans(a.job,s)
                print(js(s['gates']));return
            if a.step=='events':
                print((a.job/'history.jsonl').read_text(),end='');return
            if a.step=='inputs':
                print(js(dict(revision=s['revision'],files=cfg['snapshot']['inputs'])));return
            if a.step.startswith('input-'):
                p=Path(cfg['inputs'])/name(a.step[6:]);x=packet(p);body=x['data']
                print(js(dict(id=sha(p/'data.json'),kind=x['kind'],values=list(body) if a.list else {k:body[k] for k in a.keys} if a.keys else body)));return
            info=s['steps'][a.step];need(info['status']=='COMPLETED','incomplete step')
            path=a.job/info['location'];need(snapshot(path)==info['digest'],'damaged stage')
            if (path/'data.json').exists():
                data=packet(path);body=data['data'];v=body[a.section] if a.section else body.get('facts',body)
                print(js(dict(path=str(path),id=sha(path/'data.json'),sources=data['sources'],values=list(v) if a.list else {k:v[k] for k in a.keys} if a.keys else v)))
            elif a.step=='report':
                index=read(path/'index.json')
                v=read(path/(a.section+'.json')) if a.section else index
                if a.keys:need(isinstance(v,dict),'keys require a named object')
                output=path/('report.md' if cfg.get('markdown') else 'report.docx')
                print(js(dict(path=str(output),id=sha(output),values=list(v) if a.list else {k:v[k] for k in a.keys} if a.keys else v)))
            elif (path/'result.json').is_file():print(js(read(path/'result.json')))
            else:print(path)
            return
        if a.cmd=='resume':
            flow=Flow(a,cfg,s);flow.run()
            print('executed',flow.ran,'reused',flow.reused)
        elif a.cmd=='check':
            need(s['status'] not in ('READY','RUNNING','STALE','PAUSED','BLOCKED'),'resume before checking')
            need(s.get('agent_digest')==snapshot(a.job/'agent'),'changed decisions; resume')
            manifest=read(a.job/'delivery.json')
            need(manifest['approval']=={k:g['decision'] for k,g in s['gates'].items()},'approval state changed')
            verify_plans(a.job,s)
            need(manifest['revision']==s['revision'] and manifest['status']==s['status'],'outdated manifest')
            need(manifest['issues']==s['issues'] and manifest['pending']==s['todo'],'changed issues or todo')
            valid={k:r for k,r in s['steps'].items() if r['status']=='COMPLETED'}
            need(valid and set(valid)==set(manifest['artifacts']),'incomplete manifest')
            for k,r in valid.items():
                d=a.job/r['location']
                need(str(d)==manifest['artifacts'][k]['path'] and d.parent.resolve()==a.job/'artifacts','artifact path mismatch')
                need(snapshot(d)==r['digest']==manifest['artifacts'][k]['digest'] and files(d)==manifest['artifacts'][k]['files'],'damaged '+k)
            print('verified',len(valid),'stages; approval pending does not authorize execution')
        elif a.cmd=='propose':
            need(not a.label.startswith('trial-'),'reserved experiment namespace')
            detail=read(a.details)
            need(isinstance(detail,dict),'proposal must be an object')
            need(all(detail.get(k) for k in ('scope','resources','cases','budget','risk','stop','environment')),'missing scope/resources/cases/budget/risk/stop/environment')
            print(proposal(a.job,s,a.label,a.kind,detail));s['status']='WAITING_APPROVAL';write(a.job/'state.json',s)
        elif a.cmd=='decide':
            verify_plans(a.job,s)
            decision(a,s);s['status']='READY';write(a.job/'state.json',s)
        print(js(summary(s)))
        if a.cmd=='resume' and s['status'] in ('BLOCKED','PARTIAL'):sys.exit(2)
if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    try:main()
    except (ValueError,KeyError,TypeError,OSError) as e:sys.exit('S0: '+str(e))
