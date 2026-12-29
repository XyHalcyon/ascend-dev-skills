"""Independent evidence for a captured request. Never infer cached or full work from step position."""
from collections import Counter,defaultdict
from pathlib import Path
import re,math,csv
from integrity import require
from intake import read
from scope import sha
from collection_policy import verify,recommend

def infer_steps(details,policy):
    cache=policy.get('cache')
    if policy.get('check_cache'):require(isinstance(cache,list),'no request-specific cache evidence')
    require(all(type(j)==int and 0<=j<len(details) for j in (cache or [])),'cache indices not in captured request')
    require(len(cache or [])==len(set(cache or [])),'duplicate cache step')
    depth=policy['depth'];routes=policy['routes']
    require(type(depth)==int and depth>0 and routes in (['dense','sparse'],['iteration']),'unverified depth or branch mapping')
    # The long-path signature must occur at model depth in at least one non-cached instance.
    sig=policy.get('signatures',{})
    if sig:require(set(sig)==set(routes),'incomplete route map')
    def expected(route):return sig.get(route,{}).get('calls',depth)
    main=defaultdict(set)
    for i,c in enumerate(details):
        if i in (cache or []):continue
        for k,n in c.items():
            if sig:
                hits=[r for r,v in sig.items() if k[0]==v['type'] and k[1].strip() and v.get('shape',k[1])==k[1]]
                require(len(hits)<=1,'overlapping kernel definitions')
                if hits and n==expected(hits[0]):main[hits[0]].add(k)
            elif n==depth and k[1].strip():
                label='iteration' if len(routes)==1 else ('sparse' if re.search('sparse',k[0],re.I) else 'dense')
                main[label].add(k)
    # A main dense shape must recur on all dense full steps and disappear on sparse ones.
    if not sig and routes==['dense','sparse'] and len(main['sparse'])==1 and len(main['dense'])>1:
        sparse_key=next(iter(main['sparse']))
        full=[c for i,c in enumerate(details) if i not in (cache or [])]
        if any(not c.get(sparse_key) for c in full) and any(c.get(sparse_key)==depth for c in full):
            dense=[c for c in full if not c.get(sparse_key)]
            sparse=[c for c in full if c.get(sparse_key)]
            main['dense']={k for k in main['dense'] if all(c.get(k)==depth for c in dense) and not any(c.get(k) for c in sparse)}
    require(all(len(main[r])==1 for r in routes),'missing or ambiguous repeated main kernel. Inspect fusion, shapes or sharding')
    keys={next(iter(v)):k for k,v in main.items()}
    result=[];short=defaultdict(set)
    for i,c in enumerate(details):
        used=[(k,v) for k,v in keys.items() if c.get(k,0)>0]
        require(len(used)==1,'multiple main signatures or inactive kernel')
        key,label=used[0];cached=i in (cache or [])
        if cached:
            require(0<c[key]<expected(label),'cache contradicts repeated kernel evidence')
            short[label].add(c[key])
        else:require(c[key]==expected(label),'incomplete step signature')
        result.append((label+('/cache' if cached else '/full'),key))
    require(all(len(x)==1 for x in short.values()),'multiple cache execution roles. Need independent attribution')
    phases=[q.split('/')[0] for q,_ in result]
    require(phases==sorted(phases,key=routes.index),'nonmonotonic transition, require route-specific markers')
    return result

def audit(root,plan,goal):
    ranks=plan['ranks'];events=[];ops=Counter();steps={};issues=[];target=plan['tasks'][0]
    for rank in ranks:
        base=root/('rank_'+str(rank))
        rows=read(base/'steps.json')
        require([q['step'] for q in rows]==list(range(1,goal['steps']+1)),'truncated steps')
        require(all(q['rank']==rank for q in rows),'rank mismatch')
        steps[rank]=[q['path'] for q in rows]
        path=base/'kernel_details.csv'
        with path.open(encoding='utf-8-sig') as f:
            keys=set(next(csv.reader(f)))
            if not {'Type','Input Shapes','Input Data Types'}<=keys:issues.append('missing shape/dtype columns')
        for q in rows:
            if not q['main'] or not q['calls'] or not q.get('parts_ms') or not q['main'][1]:issues.append('incomplete step signature')
            if 'collectives' in goal['essential'] and not q.get('collectives'):issues.append('missing per-step collective '+str(rank))
            ops.update(q['ops'])
            events.append(dict(path=q['path'],rank=rank,instance=q['step'],confirmed=bool(q['main'] and q['calls']),source='kernel_details+worker markers',complete=True))
    seq=steps[ranks[0]]
    if any(q!=seq for q in steps.values()):issues.append('different paths for same step')
    rules={k:dict(v) for k,v in plan['path_rules'].items()}
    for k in goal['conditional']:
        if k.endswith('/cache'):rules[k]=dict(min=1,prefer=2,required=k in seq)
    detail=verify(events,rules,ranks)
    if 'transition' in goal['essential'] and not any(a.startswith('dense/') and b.startswith('sparse/') for a,b in zip(seq,seq[1:])):issues.append('transition missing')
    if 'reference' in goal['essential'] and not target['payload'].get('refs'):issues.append('missing reference asset')
    # Only coarse input/output intervals are proven by these markers.
    windows=read(root/'windows.json')
    if len(windows)!=len(ranks) or any(len(v['phases'])!=len(seq)+2 or any(b<=a for _,a,b in v['phases']) for v in windows):issues.append('truncated input or output window')
    detail['verified']=detail['verified'] and not issues
    detail['issues']=sorted(set(issues))
    detail['scope']='step and coarse device window only'
    detail['observed_switch_step_1based']=next((i for i,k in enumerate(seq,1) if k.startswith('sparse/')),None)
    detail['first_full_sparse_step_1based']=next((i for i,k in enumerate(seq,1) if k=='sparse/full'),None)
    detail['ready_for_repeated_comparison']=detail['verified'] and all(
        q['status']=='covered' for q in detail['coverage'].values() if q['required'])
    detail['unresolved']=['独立编码与解码边界','各卡真实角色划分','完整成片分段','额定资源效率']
    detail['evidence']=dict(operators=dict(top_by_accumulated_ms_all_ranks=ops.most_common(20),scope='captured steps only'),
            models=dict(sequence=seq,counts=dict(Counter(seq))),optimizations=dict(branches=sorted(set(seq)),scope='observed in this input only'),
            hardware=dict(observed_ranks=ranks))
    return detail

def supplemental(gaps,observations,limits):
    """Return an unapproved diagnostic proposal only, never an executable workload."""
    proposals=[]
    for g in gaps:
        evidence=observations.get(g)
        if evidence and evidence.get('sufficient'):continue
        proposals.append(dict(scope=g,observed=evidence,missing=g,action='collect only missing instance or metric',
                preserve=['input','model revision','precision','ranks','cache configuration'],
                success='independent source plus complete aligned instances',budget=limits,
                approval_required=True))
    return proposals

