"""Read-only audit of the completed benchmark; never launch a service or alter the handoff."""
import json, math
from statistics import median
from pathlib import Path
from itertools import groupby
from intake import read
from integrity import digest, require
from scope import sha
from planner import needs_warmup
from runner import stable
from service_metrics import normalize,video_events

def inspect_history(plan, events):
    raw=dict(plan)
    key=raw.pop('approval')
    require(key==digest(raw),'modified task plan')
    require(events and all(e['plan']==key for e in events),'mixed task journals')
    elapsed=[e['elapsed'] for e in events]
    require(elapsed==sorted(elapsed) and all(math.isfinite(v) and v>=0 for v in elapsed),'invalid elapsed time')
    groups=[(k,list(v)) for k,v in groupby(events,key=lambda e:e['task'])]
    require([k for k,v in groups]==list(range(len(raw['tasks']))),'missing or repeated job')
    ready=set(); policy=raw['warmup']; result=[]; sent=0
    for i,log in groups:
        task=raw['tasks'][i]
        require(task['phase']=='benchmark','expected a benchmark journal')
        warm=[e['sample'] for e in log if e['status']=='warmup']
        hits=[e['sample'] for e in log if e['status']=='request']
        sent+=len(warm)+len(hits)
        fresh=needs_warmup(task,policy,ready)
        order=['started']+['warmup']*len(warm)+['warmup_ready' if fresh else 'warmup_reused']+['request']*task['repeats']+['complete']
        require([e['status'] for e in log]==order,'warmup or formal order mismatch')
        for e in log:
            if e['status'] not in ('request','warmup'):continue
            sample=e['sample']
            require(e['case']==task['id'] and e['phase']=='benchmark' and sample.get('quality') is True
                    and sample.get('healthy',True) and math.isfinite(sample['seconds']) and sample['seconds']>0,
                    'invalid sample or case')
            obs=sample.get('observed',{})
            require(all(obs.get(k)==v for k,v in task.get('expected',{}).items()),'unexpected observed workload')
            if 'steps_reported' in obs:require(obs['steps_reported']==obs['steps_requested'],'reported steps mismatch')
        require(not any(s.get('compiling') for s in hits),'compilation during formal run')
        if fresh:
            require(len(warm)<=policy['max_runs'] and log[1+len(warm)]['runs']==len(warm)
                    and stable(warm,policy),'unverified warmup')
        else:require(not warm,'unexpected extra warmup')
        tail=[s['seconds'] for s in warm[-policy['window']:]]
        result.append(dict(case=task['id'],scenario=task.get('scenario'),input_digest=digest(task['payload']),
                       warmup_s=[s['seconds'] for s in warm],reused=not fresh,
                       window_spread=(max(tail)-min(tail))/median(tail) if tail else None,
                       formal=hits))
    require(sent<=raw['max_requests'],'excess requests')
    return result

def audit(path,allow_partial=False):
    p=read(path/'plan.json');key=p.pop('plan_id')
    require(p['phase']=='benchmark' and key==digest(p),'invalid benchmark plan')
    decision=read(path/'decision.json')
    require(decision['plan']==key and decision['phase']=='benchmark' and decision['reference'].strip(),'missing decision')
    run=path/'execution';doc=read(run/'handoff.json')
    partial=not doc['valid']
    require(doc['stage']=='benchmark' and doc['plan']==key,'wrong handoff')
    jobs=p['services']
    if partial:
        require(allow_partial and (run/'failure.json').is_file() and doc['approved'],'no verified completed subset')
        jobs=jobs[:len(doc['approved'])]
        rest=p['services'][len(jobs):]
        require(rest and all(not (run/q['key']).exists() for q in rest),'unsettled job, no replay')
    expected=[q['key'] for q in jobs]
    require(expected==doc['approved'] and set(doc.get('task_updates',doc.get('knowledge_updates',{})))==set(expected),'partial release')
    rows=[];offset=0;requests=set();checks={};n=0
    for job in jobs:
        stage=run/job['key'];history=stage/'run'/'execution.jsonl'
        raw=read(stage/'plan.json')
        require((stage/'complete.json').is_file() and raw['warmup']==job['warmup']
                and [t['id'] for t in raw['tasks']]==job['ids'] and raw['max_requests']==job['max_requests'],
                'inconsistent job identity')
        events=[json.loads(s) for s in history.read_text().splitlines()]
        checked=inspect_history(raw,events)
        runtime=video_events(stage/'service.log',events)
        lifecycle=journal(stage/'lifecycle.jsonl')
        checks[job['key']]=dict(journal_sha256=sha(history),execution_s=events[-1]['elapsed'],
            health_wait_s=next((e['elapsed_s'] for e in lifecycle if e['event']=='healthy'),None))
        for record in checked:
            ref=next(c for c in p['selected'] if c['id']==record['case'] and c['service']==job['service'])
            require(record['input_digest']==ref['request_sha'],'payload differs from selected request')
            formal=[]
            for i,s in enumerate(record.pop('formal'),1):
                r=doc['rows'][offset];offset+=1
                obs=s.get('observed',{});rid=s.get('request_id')
                if rid:
                    require((job['service'],rid) not in requests,'duplicate request id')
                    requests.add((job['service'],rid))
                require(r['case']==record['case'] and r['replicate']==i and r['service']==job['service']
                        and r['measurement']=='benchmark' and r['input_digest']==record['input_digest']
                        and r['scenario']==record['scenario'] and r['version']==raw['version']
                        and r['seconds']==s['seconds'] and r.get('memory_mb')==s.get('memory_mb')
                        and r.get('metrics',{}).get('request_id')==rid and r.get('observed',{})==obs,
                        'published measurement differs from journal')
                stage_data=obs.get('stage_durations_raw',s.get('stages_s',{}))
                durations=normalize(stage_data)
                if 'stage_durations_raw' in obs:
                    require(durations['seconds']==s.get('stages_s',{}),'inconsistent stage conversion')
                require(s.get('stages_s')==r.get('metrics',{}).get('stages_s'),'stage metrics differ from journal')
                runtime_counts=runtime.get(rid)
                if runtime_counts and runtime_counts.get('executed') and obs.get('steps_requested')!=runtime_counts['executed']:
                    runtime_counts={'scope':'conflicting_runtime_log'}
                formal.append(dict(seconds=s['seconds'],scope=r['scope'],memory_mb=s.get('memory_mb'),
                                   server_intervals_s=durations['seconds'],unknown_units=durations['unresolved'],
                                   step_summary=runtime_counts,
                                   observed={k:obs[k] for k in ('duration','actual_duration','width','height','fps','frames',
                                   'audio','steps_requested','steps_reported','wall_s') if k in obs}))
            n+=len(record['warmup_s'])
            rows.append(dict(record,service=job['service'],formal=formal))
    require(offset==len(doc['rows']) and (offset<p['summary']['formal_requests'] if partial else offset==p['summary']['formal_requests']),'formal count mismatch')
    return dict(plan=key,verified=True,partial=partial,warmups=n,formal=offset,services=checks,cases=rows,
                handoff_sha256=sha(run/'handoff.json'),device_paths_verified=False)

def anchors(case,deployment,prior,old=None):
    """A matching task name or even an identical payload is insufficient across deployments."""
    service=case['service']
    previous=[r for r in prior['rows'] if r.get('service')==service and r.get('measurement')=='benchmark']
    identical=bool(old and old.get('deployments',{}).get(service)==deployment)
    matches=[r for r in previous if identical and r['input_digest']==digest(case['payload'])
             and r['scenario']==case['scenario']]
    return dict(count=len(matches),deployment_matched=identical,
                comparisons=[dict(case=r['case'],scenario=r['scenario'],duration=r.get('observed',{}).get('duration'),
                     seconds=r['seconds'],scope=r['scope']) for r in previous],
                exact_median_s=median(r['seconds'] for r in matches) if matches else None)

def journal(path):
    # Skip an uncommitted final line without swallowing malformed, committed records.
    if not path.is_file():return []
    with path.open('rb') as stream:
        return [json.loads(line) for line in stream if line.endswith(b'\n')]

def status(path):
    """Progress from local files only. Never use partial events for the published baseline."""
    plan=read(path/'plan.json')
    key=plan.pop('plan_id')
    require(digest(plan)==key,'invalid plan')
    run=path/'execution'
    services=[]
    for q in plan['services']:
        root=run/q['key']; directory=root/'run'
        rows=journal(directory/'execution.jsonl')
        lifecycle=journal(root/'lifecycle.jsonl')
        log=root/'service.log'
        state='not_started'
        if log.is_file():state='waiting_for_health'
        if rows:state=rows[-1]['status']
        info=dict(job=q['key'],warmups=sum(e['status']=='warmup' for e in rows),
             requests_recorded=sum(e['status']=='request' for e in rows),
             warmup_ready=any(e['status']=='warmup_ready' for e in rows))
        if rows:
            folder=directory/f"task-{int(rows[-1]['task'])}"
            active=journal(folder/'client.jsonl')
            if active and active[-1].get('event') in ('submit','queued','completed','exception','post_error'):
                info['last_client_event']=active[-1]['event']
                info['last_client_action']=active[-1].get('action')
        if lifecycle:
            info['lifecycle']=lifecycle[-1]['event']
            info['health_wait_s']=next((e['elapsed_s'] for e in lifecycle if e['event']=='healthy'),None)
        if (root/'complete.json').is_file():state='job_finished'
        services.append(dict(info,state=state))
    receipt=run/'handoff.json'
    if (run/'failure.json').is_file():phase='failed'
    elif receipt.is_file() and receipt.stat().st_size:
        try:phase='verified' if read(receipt)['valid'] else 'incomplete'
        except json.JSONDecodeError:phase='publishing'
    elif (path/'decision.json').is_file():phase='decision_recorded'
    else:phase='blocked' if plan['blockers'] else 'awaiting_user_confirmation'
    return dict(plan=key,phase=plan['phase'],state=phase,services=services)


def normalize_snapshot(body):
    """Upgrade legacy service duration fields, leaving total request time unchanged."""
    raw=body.get('metrics',{}).get('stages_s',{})
    if not raw or 'stage_durations_raw' in body.get('observed',{}):return body
    converted=normalize(raw)
    if not converted['seconds']:return body
    metrics=dict(body['metrics'],stages_s=converted['seconds'])
    observed=dict(body['observed'],stage_durations_raw=raw)
    if converted['unresolved']:observed['stage_units_unresolved']=converted['unresolved']
    return dict(body,observed=observed,metrics=metrics)

def reconcile(path,store,identity):
    """Append only to this run's local checkpoints. No HTTP, model or profiler calls."""
    from task_state import TaskState
    summary=audit(path,allow_partial=True)
    p=read(path/'plan.json')
    require(identity==summary['plan']==p['plan_id'] and path==Path(p['directory']),'wrong benchmark or folder')
    require(store==Path(p['runtime']) and (store/'task.db').is_file(),'wrong task directory')
    handoff=path/'execution'/'handoff.json'
    require(sha(handoff)==summary['handoff_sha256'],'handoff changed')
    doc=read(handoff)
    revisions=[]
    db=TaskState(store)
    try:
        with db.transaction():
            db.verify()
            for row in doc['rows']:
                job=next(q['key'] for q in p['services'] if q['service']==row['service'] and row['case'] in q['cases'])
                source='collection/'+identity+'/'+job
                key=source+'/'+row['case']+'/'+str(row['replicate'])
                ctx=dict(phase=p['phase'],plan=identity,batch=job,services=p['deployments'])
                before=dict(row,context=ctx)
                current=db.get('benchmarks',key)
                after=normalize_snapshot(before)
                require(current and current['source']==source and current['sha'] in [digest(before),digest(after)],
                        'different or missing current task snapshot')
                if current['sha']==digest(after):continue
                require(current['id'] in doc.get('task_updates',doc.get('knowledge_updates',{}))[job]['revisions'],'unrelated revision')
                rev=db.put('benchmarks',key,after,source)
                revisions.append(dict(case=row['case'],prior=current['id'],current=rev))
            verified=db.verify()
        return dict(plan=identity,changes=revisions,active=verified,handoff_sha256=summary['handoff_sha256'])
    finally:db.close()

def outstanding(path,selected,bindings,job):
    """Allow a new review for an untouched suffix only, never replay interrupted jobs."""
    prior=read(path/'plan.json')
    result=audit(path,allow_partial=True)
    require(result['partial'] and not (path/'continuation.json').exists(),'no available continuation')
    require(not prior.get('continuation') and str(path)==prior['directory'],'invalid prior directory or chain')
    original=read(Path(prior['source']))
    require(original=={k:v for k,v in job.items() if k!='remaining_from'},'changed scope for remainder')
    for name,h in prior['bindings'].items():
        require(sha(Path(name))==h,'prior input changed')
        bindings[name]=h
    for item in [path/'plan.json',path/'decision.json',path/'execution'/'failure.json',path/'execution'/'handoff.json']:
        bindings[str(item)]=sha(item)
    require([(v['id'],v['service'],digest(v['payload'])) for v in selected]==[
        (v['id'],v['service'],v['request_sha']) for v in prior['selected']],'changed selection')
    completed={v['case'] for v in result['cases']}
    pending=[v for v in selected if v['id'] not in completed]
    require([v['id'] for v in pending]==[c for q in prior['services'] if q['key'] not in result['services'] for c in q['cases']],
            'unsafe remaining case list')
    return pending,dict(benchmark=str(path),completed=sorted(completed),plan=result['plan'])

def wait_free(probe,expected,timeout=90,interval=3):
    """Wait only for device cleanup. Never signal an unrelated process."""
    import re,time
    deadline=time.monotonic()+timeout
    while True:
        raw=probe()
        free={int(k) for k in re.findall(r'No running processes found in NPU\s+(\d+)',raw)}
        if free==expected:return True
        require(time.monotonic()<deadline,'NPU still occupied or unknown after service exit')
        time.sleep(interval)

def bundle(last,bindings):
    """Join a verified, untouched service suffix to the completed prefix for planning only."""
    recent=read(last/'plan.json')
    link=recent.get('continuation')
    paths=[last]
    if link:
        parent=Path(link['benchmark'])
        mark=parent/'continuation.json'
        require(read(mark)==dict(path=str(last),plan=recent['plan_id']),'unrelated continuation')
        bindings[str(mark)]=sha(mark)
        paths.insert(0,parent)
    cases=[];rows=[];services={};plans=[];warmups=0;receipts=[]
    for p in paths:
        earlier=p!=last
        summary=audit(p,allow_partial=earlier)
        require(summary['partial']==earlier,'overlapping completed runs')
        metadata=read(p/'plan.json')
        if p==paths[0]:
            origin=metadata
            require(not metadata.get('continuation'),'unexpected chain')
        if earlier:
            require(ordered_ids(summary)==link['completed'] and summary['plan']==link['plan'],'wrong prior jobs')
            require(metadata['runtime']==recent['runtime'] and all(
                metadata['deployments'].get(svc)==spec for svc,spec in recent['deployments'].items()
            ),'deployment drift across runs')
        run=p/'execution'
        files=[p/'plan.json',p/'decision.json',run/'handoff.json']
        if earlier:files.append(run/'failure.json')
        for name in summary['services']:
            require(name not in services,'duplicate service batch')
            folder=run/name
            files.extend([folder/'plan.json',folder/'complete.json',folder/'run'/'execution.jsonl'])
            for opt in ['service.log','lifecycle.jsonl']:
                if (folder/opt).is_file():files.append(folder/opt)
        for f in files:
            h=sha(f)
            require(bindings.get(str(f),h)==h,'input changed during audit')
            bindings[str(f)]=h
        require(summary['handoff_sha256']==bindings[str(run/'handoff.json')],'handoff changed')
        rows+=read(run/'handoff.json')['rows'];cases+=summary['cases'];warmups+=summary['warmups']
        services.update(summary['services']);plans.append(summary['plan']);receipts.append(summary['handoff_sha256'])
    require([(r['case'],r['service'],r['input_digest']) for r in cases]==[
        (r['id'],r['service'],r['request_sha']) for r in origin['selected']],'missing, duplicated or changed request')
    require(len(rows)==origin['summary']['formal_requests'],'missing formal results')
    combined=dict(verified=True,plans=plans,handoffs=receipts,formal=len(rows),warmups=warmups,
                  services=services,cases=cases,device_paths_verified=False)
    return combined,dict(rows=rows),origin

def ordered_ids(summary):
    return sorted(r['case'] for r in summary['cases'])
