"""Approved local service lifecycle. No customer code execution in discovery or plan."""
import subprocess,os,json,signal,time,sys,re,socket,shutil,contextlib
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from integrity import require,digest
from intake import read,write
from scope import sha,local
import planner,runner
CORE=Path(__file__).resolve().parent

def pilot(sequence,goals,minimum=1):
    from collections import Counter
    seen=Counter()
    for i,name in enumerate(sequence):
        seen[name]+=1
        if all(seen[k]>=minimum for k in goals):return dict(steps=i+1,seen=seen,missing=[])
    return dict(steps=None,seen=seen,missing=[k for k in goals if seen[k]<minimum])

def suite(path,config):
    raw=read(path);root=path.parent
    assets={a['key']:local(root,a['file']) for a in raw.get('assets',[])}
    hashes={k:sha(f) for k,f in assets.items()}
    for a in raw.get('assets',[]):require(not a.get('sha256') or a['sha256']==hashes[a['key']],'asset mismatch')
    result=[];seen=set()
    for s in raw['samples']:
        scenario=s['scenario']
        if config.get('scenarios') and scenario not in config['scenarios']:continue
        name=s.get('id') or s['description'].split()[0]
        require(name not in seen,'duplicate request ID');seen.add(name)
        refs=[a['asset_id'] for a in sorted(s.get('assets',[]),key=lambda a:a.get('order',0))]
        dur=int(s['output_seconds'])
        fields={**config['fields'],**config.get('overrides',{}).get(scenario,{})}
        payload=dict(fields=fields,steps=config['steps'],duration=dur,prompt=s['prompt'],scenario=scenario,audio=config.get('audio',False),
                     refs=[dict(path=str(assets[k]),sha256=hashes[k]) for k in refs])
        result.append(dict(id=name,scenario=scenario,workload=f'{dur}s',payload=payload,expected=dict(duration=dur,steps_requested=payload['steps'])))
        if 'warmup_group' in s:result[-1]['warmup_group']=s['warmup_group']
    return result

def switch(q):
    import requests
    url=q['target'];on=q['action']=='start'
    dest=Path(os.environ['VERIFY_CAPTURE'])
    session=requests.Session();session.trust_env=False;session.max_redirects=0
    log_file=Path(os.environ['PERF_SERVER_LOG'])
    if on:
        write(dest/'log-offset.json',{'bytes':log_file.stat().st_size})
    res=session.post(url+('/start_profile' if on else '/stop_profile'),json={},timeout=q['timeout'])
    res.raise_for_status();ans=dict(ok=True,target=url)
    if on:
        ranks=sorted(int(v.name.split('rank')[-1]) for v in dest.glob('diffusion_rank[0-9]*') if v.is_dir())
        return dict(ans,active=True,ranks=ranks)
    return export_window(q,dest,log_file,json.loads(os.environ['PERF_MARKERS']),ans)

def export_window(q,dest,log_file,opts,ans):
    from trace_adapter import rank_info
    from concurrent.futures import ThreadPoolExecutor
    events=[]
    def export(rank):
        directory=dest/f'diffusion_rank{rank}'
        require(directory.resolve().is_relative_to(dest.resolve()),'invalid rank root')
        folders=list(directory.glob('*_ascend_pt'))
        require(len(folders)==1 and not folders[0].is_symlink(),'expected one capture per rank')
        def complete():
            return [p for p in directory.rglob(f'ascend_pytorch_profiler_{rank}.db') if p.stat().st_size and p.with_name('kernel_details.csv').is_file()]
        db=complete()
        if not db:
            with (Path(q['output'])/f'export-{rank}.log').open('xb') as log:
                subprocess.run([sys.executable,'-c','import torch_npu,sys;torch_npu.profiler.profiler.analyse(sys.argv[1])',str(folders[0])],check=True,stdout=log,stderr=subprocess.STDOUT,timeout=q['timeout'])
            db=complete()
        require(len(db)==1,'incomplete capture or multiple windows, use a fresh trace root')
        return db
    workers=opts.get('export_workers',1)
    require(type(workers)==int and 1<=workers<=4,'export_workers must be 1 to 4')
    with ThreadPoolExecutor(max_workers=workers) as workers_pool:
        exported=list(workers_pool.map(export,q['ranks']))
    for rank,db in zip(q['ranks'],exported):
        with log_file.open('rb') as stream:
            stream.seek(read(dest/'log-offset.json')['bytes'])
            log=stream.read().decode(errors='replace')
        from service_metrics import cache_summary
        flags=cache_summary(log,opts.get('steps'))
        if flags:opts['cache']=flags['cache_indices']
        w,f,e,*_=rank_info(db[0],rank,dict(dict(input='输入及编码',output='解码及收尾'),**opts))
        if opts.get('steps'):require(len(f)==opts['steps'],'incomplete step markers')
        events+=e
        require(e and set(q['requested_paths'])<=set(v['path'] for v in e),'missing real branch evidence')
        out=Path(q['output'])/f'rank_{rank}';out.mkdir()
        for file in [db[0],db[0].with_name('kernel_details.csv')]:os.link(file,out/file.name)
        write(out/'steps.json',f);write(out/'intervals.json',w)
    write(Path(q['output'])/'windows.json',[read(Path(q['output'])/f'rank_{i}'/'intervals.json') for i in q['ranks']])
    return dict(ans,closed=True,events=events)

def design(file):
    job=read(file);root=file.parent
    default=CORE/'stream.py' if job.get('protocol') in ('chat','completion') else CORE/'async_video.py'
    adapter=(root/job['adapter']).resolve() if job.get('adapter') else default.resolve()
    if job.get('source_dir'):
        from model_map import graph
        hints=graph(local(root,job['source_dir']))['hook_candidates']
        if len(hints)==1:
            for k in ('module','function'):job.setdefault('hook',{}).setdefault(k.upper(),hints[0][k])
    job['adapter_sha256']=sha(adapter)
    if not job.get('identity'):
        from scope import scan
        env=scan(root,{})
        job['identity']={k:env.get(k) for k in ['model','hardware','framework']}
    if job.get('manifest'):
        cases=suite(local(root,job['manifest']),job['video'])
        job.setdefault('benchmark_cases',cases)
    if job.get('profile_manifest'):
        cases=suite(local(root,job['profile_manifest']),job['profile_video'])
        job.setdefault('profile_cases',cases)
    if job.get('profile_manifest') and not job.get('pilot'):
        job.setdefault('markers',{})['steps']=job['profile_video']['steps']
    if job.get('pilot') and not job.get('explicit_short_workload'):
        raise ValueError('pilot may not modify production inference steps without explicit authorization')
    if job.get('pilot'):
        p=pilot(job['pilot'],job['required_paths'],job.get('min_instances',1))
        require(p['steps'],'pilot missing '+str(p['missing']))
        for c in job['profile_cases']:
            c['payload']['steps']=p['steps'];c['expected']['steps_requested']=p['steps']
        job.setdefault('markers',{})['steps']=p['steps']
    if job.get('phases')==['profile'] and job.get('markers',{}).get('cut') is not None:
        keys=job.get('required_paths',[])
        require(keys and set(keys)==set(job.get('path_rules',{})),'declare each branch and signature rule')
    env=dict(structures=[],components=[],**{k:v for k,v in job['identity'].items() if k not in ('structures','components')})
    if not job.get('benchmark_cases') and not job.get('profile_cases'):
        from scope import scan
        z=scan(root,{})
        env.update(structures=z['structures'],components=z['components'])
    plan=planner.make_plan(root,job,env)
    require(not plan['missing'],str(plan['missing']))
    script=job.get('start_script')
    if script:
        script=str((root/script).resolve());require(Path(script).is_file(),'provided script missing')
    profile=any(t['phase']=='profile' for t in plan['tasks'])
    require(len({t['phase'] for t in plan['tasks']})==1,'one reviewed stage per service')
    require(not profile or len(plan['tasks'])==1 and not plan['window_retries'],'isolate each capture job')
    service=dict(script=script,argv=None if script else job.get('argv'),digest=sha(Path(script)) if script else None,
                 adapter=str(adapter),markers=job.get('markers',{}),profile=profile,hook=job.get('hook',{}),startup=job.get('startup_timeout',600),health=job.get('health','/health'))
    return dict(plan=plan,launch=service,code={str(f.relative_to(CORE)):sha(f) for f in CORE.rglob('*.py')})

@contextlib.contextmanager
def service(a,out):
    cfg=a['launch'];u=urlsplit(a['plan']['target'])
    require(u.hostname in ('127.0.0.1','localhost','::1') and u.port and not u.username and not u.query,'local service only')
    cmd=['bash',cfg['script']] if cfg['script'] else cfg['argv']
    if not cmd:
        require(not cfg['profile'],'use managed dedicated profiling service')
        yield;return
    require(isinstance(cmd,list) and cmd,'command must be argv')
    with socket.socket() as s:require(s.connect_ex((u.hostname,u.port))!=0,'occupied service port')
    out.mkdir(parents=True,exist_ok=False)
    log=out/'service.log'
    env=os.environ.copy()
    if cfg['profile']:
        trace=out/'trace';trace.mkdir()
        env.update(VERIFY_CAPTURE=str(trace),PERF_MARKERS=json.dumps(cfg['markers']),PERF_SERVER_LOG=str(log))
        for k in ['MODULE','FUNCTION','PROFILER_MODULE','PROFILER_CLASS']:
            if k in cfg['hook']:env['PERF_'+k]=cfg['hook'][k]
        env['PYTHONPATH']=str(CORE/'hooks')+os.pathsep+env.get('PYTHONPATH','')
        if cfg['script'] and cfg['hook'].get('append_profiler'):
            env['PERF_SETTINGS']=json.dumps(dict(profiler='torch',torch_profiler_dir=str(trace),torch_profiler_record_shapes=True,torch_profiler_with_stack=False))
            cmd=['bash','-c','vllm(){ command vllm "$@" --profiler-config "$PERF_SETTINGS"; }; export -f vllm; exec bash "$1"','launch',cfg['script']]
    launched=time.monotonic()
    def event(name):
        with (out/'lifecycle.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(event=name,elapsed_s=round(time.monotonic()-launched,3)))+'\n')
    with log.open('xb') as f:
        proc=subprocess.Popen(cmd,cwd=Path(cfg['script']).parent if cfg['script'] else None,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            event('launched')
            end=time.monotonic()+cfg['startup']
            while time.monotonic()<end and proc.poll() is None:
                try:
                    with urlopen(u.scheme+'://'+u.netloc+cfg['health'],timeout=4) as res:
                        if res.status==200:break
                except OSError:time.sleep(2)
            else:raise RuntimeError('service unavailable')
            event('healthy')
            with contextlib.ExitStack() as stack:
                for name in ['VERIFY_CAPTURE','PERF_MARKERS','PERF_SERVER_LOG']:
                    if name in env:
                        if name in os.environ:stack.callback(os.environ.__setitem__,name,os.environ[name])
                        else:stack.callback(os.environ.pop,name,None)
                        os.environ[name]=env[name]
                yield
        finally:
            if proc.poll() is None:os.killpg(proc.pid,signal.SIGTERM);proc.wait(timeout=120)
            event('launcher_exited')

def command(action,file,argv):
    if action=='pilot':return pilot(**read(file))
    a=design(file);token=digest(a)
    if action=='live-plan':return dict(approval=token,service=a['launch'],tasks=len(a['plan']['tasks']),max_requests=a['plan']['max_requests'],budget=a['plan']['budget'])
    require(len(argv)==2 and argv[1]==token,'plan, input or script changed')
    out=Path(argv[0]).resolve();require(not out.exists(),'fresh output needed')
    with service(a,out):
        out.mkdir(parents=True,exist_ok=True)
        write(out/'plan.json',a['plan'])
        r=runner.execute(a['plan'],Path(a['launch']['adapter']),out/'run',a['plan']['approval'])
    return r

def campaign(file,args):
    """Bind a sequence of independently isolated services to one reviewed specification."""
    data=read(file);root=file.parent
    cfg=local(root,data['config'])
    require(cfg.is_dir(),'config directory required')
    specs={k:local(root,path) for k,path in data['jobs'].items()}
    require(specs and all(re.fullmatch('[a-zA-Z0-9_-]+',k) for k in specs),'invalid job name')
    plans={k:design(path) for k,path in specs.items()}
    for v in plans.values():
        require(v['launch']['script'] or v['launch']['argv'],'dedicated service required for campaign')
        require(Path(v['launch']['adapter'])==CORE/'async_video.py','campaign import requires async video journals')
    cost=sum(v['plan']['budget']['seconds']+v['launch']['startup'] for v in plans.values())
    require(cost<=data['max_seconds'],'total budget exceeded')
    binding=digest([data,plans,{x.name:sha(x) for x in cfg.iterdir() if x.is_file()}])
    if not args:return dict(approval=binding,jobs=list(plans),seconds=cost,requests=sum(v['plan']['max_requests'] for v in plans.values()))
    raise ValueError('use a separately reviewed plan for each phase')
