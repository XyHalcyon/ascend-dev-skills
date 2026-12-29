"""Only the explicitly approved adapter is executable. No shell, no implicit service change."""
import json,os,shutil,subprocess,sys,time,math
from pathlib import Path
from statistics import median
from planner import path_check,needs_warmup
from scope import sha
from integrity import digest,require

def tree_bytes(root):
    """One physical file may be linked into both raw and accepted traces."""
    total=0;seen=set()
    for p in root.rglob('*'):
        try:
            if p.is_symlink() or not p.is_file():continue
            st=p.stat()
        except FileNotFoundError:
            continue
        key=(st.st_dev,st.st_ino)
        if key not in seen:
            total+=st.st_size
            seen.add(key)
    return total

def stable(records,policy):
    tail=records[-policy['window']:]
    if len(records)<policy['min_runs']:return False
    times=[e['seconds'] for e in tail]
    if any(e.get('compiling') or e.get('healthy') is False for e in tail):return False
    if (max(times)-min(times))/median(times)>policy['relative_spread']:return False
    if 'memory_spread_mb' in policy:
        mem=[x.get('memory_mb') for x in tail]
        if None in mem or max(mem)-min(mem)>policy['memory_spread_mb']:return False
    return True

def execute(plan,adapter,out,approval):
    import fcntl
    plan=dict(plan);claimed=plan.pop('approval')
    require(claimed==digest(plan)==approval,'plan changed or missing approval')
    require(not plan['missing'] and plan['tasks'],'incomplete plan')
    if adapter.resolve()==Path(__file__).resolve().parent/'stream.py':
        require(all(t['phase']=='benchmark' for t in plan['tasks']),'stream adapter is benchmark only')
    adapter=adapter.resolve();require(sha(adapter)==plan['adapter_sha256'],'adapter changed')
    out.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=(out/'execute.lock').open('a')
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return _locked(plan,adapter,out,approval)
    finally:lock.close()
def _locked(plan,adapter,out,approval):
    start=time.monotonic();budget=plan['budget']
    history=out/'execution.jsonl'
    events=[json.loads(x) for x in history.read_text().splitlines()] if history.exists() else []
    require(all(e['plan']==approval for e in events),'separate run directories required')
    done={e['task'] for e in events if e['status']=='complete'}
    require(not events or events[-1]['status']=='complete','incomplete operation: confirm service and capture status before a new plan')
    elapsed=events[-1]['elapsed'] if events else 0
    sent=sum(e['status'] in ('request','warmup') for e in events)
    def record(status,**data):
        with history.open('a') as f:
            f.write(json.dumps(dict(plan=approval,task=idx,status=status,elapsed=elapsed+time.monotonic()-start,**data),ensure_ascii=False,allow_nan=False)+'\n')
            f.flush();os.fsync(f.fileno())
    def limits():
        remain=budget['seconds']-elapsed-(time.monotonic()-start)
        budget_root=out.parent if (out.parent/'plan.json').is_file() else out
        used=tree_bytes(budget_root)/1e6
        require(remain>0 and used<budget['disk_mb'] and shutil.disk_usage(out).free>budget.get('reserve_mb',0)*1e6,'budget exceeded')
        return min(remain,budget['timeout'])
    def call(action,payload=None):
        nonlocal sent
        if action in ('request','warmup'):
            require(sent<plan['max_requests'],'request budget exhausted; review remaining tasks')
            sent+=1
        timeout=budget['timeout'] if action=='stop' else limits()
        require(sha(adapter)==plan['adapter_sha256'],'adapter changed')
        request=dict(action=action,payload=payload,phase=t['phase'],case_id=t['id'],ranks=plan['ranks'],target=plan['target'],window=t.get('window'),attempt=attempt,
                     requested_paths=t.get('paths',[]),cache_policy=t.get('cache_policy'),output=str(folder.resolve()),timeout=timeout)
        proc=subprocess.run([sys.executable,str(adapter)],input=json.dumps(request),capture_output=True,text=True,timeout=timeout)
        if proc.returncode:
            # Never print prompts, server bodies or raw tracebacks in a public summary.
            errors=[s.split(':',1)[0] for s in proc.stderr.splitlines() if s and not s[0].isspace()]
            code=errors[-1].rsplit('.',1)[-1] if errors else ''
            detail=code if code.isidentifier() and code.endswith(('Error','Exception')) else 'driver failure'
            raise ValueError(f'{action}: {detail}, exit {proc.returncode}. Check private log for task {idx}')
        z=json.loads(proc.stdout)
        require(z.get('ok') is True and z.get('target')==plan['target'],'adapter failure or target mismatch')
        if action in ('warmup','request'):
            if t['phase']=='cold':require(z.get('cold_proof')==t['cold_proof'],'cold start not confirmed')
            s=z['seconds'];require(math.isfinite(s) and s>0 and z.get('quality') is True and z.get('healthy',True) is True,'invalid reply or quality failure')
            require(all(z.get('observed',{}).get(k)==v for k,v in t.get('expected',{}).items()),'runtime workload mismatch')
            if t.get('cache_policy'):require(z.get('cache_policy')==t['cache_policy'],'cache state mismatch')
            if t['phase']=='profile' and not z.get('defer_to_raw_trace'):require(set(t['paths'])<=set(z.get('paths',[])),'target paths not confirmed in workload')
            z={k:v for k,v in z.items() if k in ['seconds','memory_mb','output_tokens','input_tokens','healthy','compiling','paths','quality','ttft_s','last_s','request_id','observed','stages_s','focus','steps','gap_s','run','start_s','end_s','first_s','cache_policy','cold_proof']}
            record(action,case=t['id'],phase=t['phase'],sample=z)
        return z
    ready=set()
    for idx,t in enumerate(plan['tasks']):
        if idx in done:continue
        attempt=0;folder=out/f'task-{idx}'
        limits();folder.mkdir();record('started',phase=t['phase'])
        try:
            if needs_warmup(t,plan['warmup'],ready):
                warm=[]
                for _ in range(plan['warmup']['max_runs']):
                    warm.append(call('warmup',t.get('warmup_payload',t['payload'])))
                    if stable(warm,plan['warmup']):break
                else:raise ValueError('warmup unstable; no formal sample')
                record('warmup_ready',phase=t['phase'],runs=len(warm))
            elif t['phase']=='benchmark':
                record('warmup_reused',phase=t['phase'])
            if t['phase']=='profile':
                for attempt in range(plan['window_retries']+1):
                    folder=out/f'task-{idx}'/f'capture-{attempt}';folder.mkdir()
                    limits();record('start_requested')
                    try:
                        a=call('start');require(a.get('active') and sorted(a['ranks'])==sorted(plan['ranks']),'worker start not verified')
                        record('active');call('request',t['payload'])
                    finally:
                        record('stop_requested')
                        z=call('stop');require(z.get('closed') is True,'capture state unknown')
                        record('closed')
                    traces=list(folder.rglob('kernel_details.csv'))
                    require(len(traces)==len(plan['ranks']) and all(p.stat().st_size>0 for p in traces),'missing raw worker files')
                    from profile_data import signatures
                    require(sorted(plan['ranks'])==list(range(len(traces))),'map physical ranks to contiguous logical ranks')
                    require(all(p.resolve().is_relative_to(folder.resolve()) for p in traces),'invalid capture output')
                    files=signatures(folder,len(traces))
                    events=verify_signatures(files,z.get('events',[]),plan['path_rules'])
                    check=path_check(events,t['paths'],plan['ranks'],plan['path_rules'])
                    record('coverage',coverage=check)
                    if check['verified']:break
                require(check['verified'],'missing target path; collect a corrected window')
                accepted=out/'accepted';accepted.mkdir(exist_ok=True)
                meta=dict(requested_paths=t['paths'],scenario=t.get('scenario',t['id']),scope=t.get('workload',t['id']),cards=len(traces),version=plan['version'],verified=check,events=events)
                (folder/'capture.json').write_text(json.dumps(meta,ensure_ascii=False))
                folder.rename(accepted/f'profile-{idx}')
            else:
                for _ in range(t['repeats']):
                    response=call('request',t['payload'])
                    require(not response.get('compiling',False),'compilation detected during formal request')
            limits();record('complete')
        except BaseException as exc:
            record('failed',error=type(exc).__name__);raise
    return dict(accepted=publish(plan,out,history),completed=len(plan['tasks']),previous=len(done),path=str(history))

from kernel_counts import verify_signatures

def publish(plan,out,history):
    import csv
    rows=[];streams=[];requests=[];exp=[];cold=[]
    clean=out/'accepted';clean.mkdir(exist_ok=True)
    repeats={}
    for event in (json.loads(r) for r in history.read_text().splitlines()):
        if event['status']!='request':continue
        task=plan['tasks'][event['task']];p=event['sample']
        if task['phase']=='profile':continue
        if task['phase']!='benchmark':
            (cold if task['phase']=='cold' else exp).append(dict(id=task['id'],hypothesis=task.get('hypothesis'),control=task.get('control'),sample=p));continue
        name=task['id'];n=repeats[name]=1+repeats.get(name,0);uid=name+'-'+str(n)
        rows.append(dict(case=name,replicate=n,workload=task.get('workload',task.get('stratum','未标注')),scenario=task.get('scenario','默认'),
                    version=plan['version'],seconds=p['seconds'],memory_mb=p.get('memory_mb')))
        if 'first_s' in p:
            streams.append({**p,'version':plan['version'],'run':p.get('run','formal'),'id':uid,'ok':True})
        if 'stages_s' in p:
            requests.append({**p,'id':uid,'wall_s':p['seconds']})
    if rows:
        with (clean/'service.csv').open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    for p,values in [(clean/'streams.jsonl',streams),(clean/'requests.jsonl',requests),(out/'experiments.jsonl',exp),(out/'cold.jsonl',cold)]:
        if values:p.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in values))
    if plan.get('identity'):
        required=sorted({path for t in plan['tasks'] if t['phase']=='profile' for path in t.get('paths',[])})
        (clean/'project.json').write_text(json.dumps(dict(**plan['identity'],required_paths=required,path_rules=plan['path_rules'])))
    return str(clean)
