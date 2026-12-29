"""S2 selection, static goals, window advice and coverage checks. No workload execution."""
from collections import Counter,defaultdict
from statistics import median
import math,re
from integrity import require,digest

def value(x):
    try:return float(x)
    except (TypeError,ValueError):return None

def features(case):
    p=case['payload']
    refs=p.get('refs',[])
    length=value(p.get('duration',case.get('input_tokens',case.get('seconds'))))
    estimate=length if length is not None else len(str(p.get('messages',p.get('prompt',''))))
    return dict(service=case['service'],scenario=case.get('scenario') or case.get('stratum') or 'default',
                size=case.get('workload') or case.get('stratum') or str(estimate),cost=estimate,refs=len(refs),
                output_limit=p.get('max_tokens') or p.get('max_completion_tokens'))

def choose(pool,limit=None,must=(),promote=None):
    """Fixed user choices first. Fair sampling by service, scenario and shape, with an explicit tail."""
    ids={x['id']:x for x in pool}
    require(pool and len(ids)==len(pool),'missing or ambiguous case IDs')
    limit=len(pool) if limit is None else limit
    require(type(limit)==int and 0<limit<=len(pool),'invalid case limit')
    must=list(dict.fromkeys([*must,*[c['id'] for c in pool if c.get('primary')]]))
    require(set(must)<=set(ids) and len(must)<=limit,'unavailable or excess required cases')
    d={k:features(v) for k,v in ids.items()}
    taken={}
    def add(i,why):
        if len(taken)<limit:taken.setdefault(i,why)
    for i in must:add(i,'指定保留')
    strata=defaultdict(list)
    for k,v in d.items():strata[v['service'],v['scenario']].append(k)
    center={k:median([d[x]['refs'] for x in vs]) for k,vs in strata.items()}
    def score(i):
        a=d[i];old=[d[j] for j in taken]
        grp=a['service'],a['scenario']
        return (sum(t['scenario']==a['scenario'] and t['service']==a['service'] for t in old),
                sum(t['size']==a['size'] for t in old),
                abs(a['refs']-center[grp]),a['cost'],i)
    if limit<len(pool):
        for service in sorted(set(v['service'] for v in d.values())):
            candidates=[i for i in d if d[i]['service']==service]
            k=min(candidates,key=lambda i:(d[i]['cost'],d[i]['refs'],i))
            if not any(d[i]['service']==service for i in taken):add(k,'该服务的短输入')
        if promote:
            for service,scenario,size in promote:
                candidates=[i for i,a in d.items() if (a['service'],a['scenario'],a['size'])==(service,scenario,size)]
                if candidates:add(min(candidates,key=score),'与候选采集用例同类型同规模')
        for group,rows in sorted(strata.items(),key=lambda pair:(len(pair[1]),pair[0])):
            if set(rows).isdisjoint(taken):add(min(rows,key=score),'输入类型覆盖')
        tail=min(d,key=lambda i:(-d[i]['refs'],d[i]['cost'],i))
        if d[tail]['refs']>0:add(tail,'多素材边界')
    while len(taken)<limit:add(min((i for i in ids if i not in taken),key=score),'补充分层' if limit<len(pool) else '全量')
    for name in taken:
        ids[name]['selected_for']=taken[name]
    return sorted([ids[k] for k in taken],key=lambda c:(c['service'],d[c['id']]['cost'],d[c['id']]['refs'],c['id']))

def representative(pool,goals):
    result=[]
    for group in sorted(set((x['service'],x.get('scenario','')) for x in pool)):
        cases=[x for x in pool if (x['service'],x.get('scenario',''))==group]
        if any(c.get('seconds') for c in cases):
            rows=[c for c in cases if c.get('seconds')]
            med=median(float(c['seconds']) for c in rows)
            result.append(min(rows,key=lambda c:abs(float(c['seconds'])-med)))
        else:
            rows=sorted(cases,key=lambda c:(features(c)['cost'],features(c)['refs']))
            result.append(rows[(len(rows)-1)//2])
    for c in pool:
        if any(c.get(k) for k in ('primary','boundary','outlier')) and c not in result:result.append(c)
    needed=set(goals)
    for c in result:needed.difference_update(c.get('paths',[]))
    while needed:
        best=max(pool,key=lambda c:(len(needed.intersection(c.get('paths',[]))),-features(c)['cost']))
        if not needed.intersection(best.get('paths',[])):break
        result.append(best);needed.difference_update(best['paths'])
    return [dict(c,benchmark_id=c['id'],selected_for='代表性输入或路径补充') for c in result],sorted(needed)

def fields(facts):
    return {k.rsplit('.',1)[-1]:v for group in facts.values() for k,v in group.items() if not k.startswith('vision_config.')}
def nested(d):
    if isinstance(d,dict):
        for k,v in d.items():
            yield k,v
            yield from nested(v)

def goals(identity,model,case,protocol):
    f=identity['launch'].get('flags',{})
    p=case['payload']
    know=model.get('knowledge',{});snap=know.get('snapshot',{})
    cfg=fields(snap.get('facts',{}))
    if not cfg:
        cfg=fields({str(i):v for i,v in enumerate(v for obs in model.get('observed',{}).values() for k,v in obs.items() if k in ('$','text_config'))})
    sparse=[v for k,v in nested(f) if k=='block_sparse' and isinstance(v,dict) and v.get('enabled',True)]
    cache=f.get('cache-backend') not in (None,False,'none','disabled')
    result=dict(essential=[],conditional=[],candidate_stages=know.get('pipeline',[]),static_only=True)
    core=result['essential'];cond=result['conditional']
    if protocol=='async_video':
        core+=['input','decode','output']
        if p.get('refs'):core.append('reference')
        result.update(depth=cfg.get('num_layers') or cfg.get('num_hidden_layers'),
                      configured_switch=sparse[0].get('start_step') if len(sparse)==1 else None,
                      steps=p.get('steps'),cache_enabled=cache)
        result['routes']=['dense','sparse'] if sparse else ['iteration']
        for route in result['routes']:
            core.append(route+'/full')
            if cache:cond.append(route+'/cache')
        if sparse:core.append('transition')
    else:
        core+=['schedule','prefill','first_token','decode']
        if f.get('enable-prefix-caching'):cond+=['prefix_hit','prefix_miss']
        if f.get('speculative-config'):cond+=['draft','verify','accept','reject']
        if cfg.get('n_routed_experts') or cfg.get('num_experts'):core+=['routing','experts']
        if f.get('enable-expert-parallel'):core+=['dispatch','combine']
        if re.search(r'"(image_url|video_url|input_audio)"',str(p).replace("'",'"')):core+=['media_encoder']
        for typ in snap.get('derived_counts',{}).get('layer_types',{}):core.append('layer/'+typ)
    if any(value(f.get(k)) and value(f[k])>1 for k in ('usp','tensor-parallel-size','pipeline-parallel-size','vae-patch-parallel-size')):core.append('collectives')
    return result

def recommend(sequence,required,preferred=None):
    """Return an interval on the ORIGINAL request. Never rewrite generation steps."""
    minimum=dict(required)
    require(minimum and all(type(v)==int and v>0 for v in minimum.values()),'bad minimum')
    def first(req):
        counts=Counter()
        for i,n in enumerate(sequence,1):
            counts[n]+=1
            if all(counts[k]>=v for k,v in req.items()):return i
    available=Counter(sequence)
    need={k:max(v,(preferred or {}).get(k,v)) for k,v in minimum.items()}
    return dict(min_prefix=first(minimum),recommended_prefix=first(need),seen=dict(available),
                missing={k:n-available[k] for k,n in minimum.items() if n>available[k]},
                uncertain=[i+1 for i,n in enumerate(sequence) if not n or '?' in n],window_only=True)

def verify(observations,requirements,universe):
    """Join on the same operation occurrence; multiple ranks never count as multiple samples."""
    out={}
    for name,rule in requirements.items():
        ranks=set(rule.get('ranks',universe));require(ranks and ranks<=set(universe),'invalid role ranks')
        target=int(rule.get('min',1));preferred=int(rule.get('prefer',target))
        require(0<target<=preferred,'invalid required sample count')
        conf=defaultdict(dict);partial=False;bad=False
        for q in observations:
            if q.get('path')!=name:continue
            if q.get('rank') not in ranks:continue
            key=q.get('instance')
            if key is None or not q.get('complete'):partial=True;continue
            if not q.get('source') or not q.get('confirmed',False):bad=True;continue
            if q.get('end_ns',1)<=q.get('start_ns',0):bad=True;continue
            if any(q.get('counts',{}).get(k)!=n for k,n in rule.get('counts',{}).items()):bad=True;continue
            if q['rank'] in conf[key]:bad=True
            conf[key][q['rank']]=q
        ids=[k for k,rows in conf.items() if set(rows)==ranks]
        count=len(ids);partial=partial or len(ids)!=len(conf)
        if bad or partial:state='uncertain'
        elif count>=preferred:state='covered'
        elif count>0:state='insufficient'
        elif rule.get('not_applicable_evidence'):state='not_applicable'
        else:state='missing'
        out[name]=dict(status=state,instances=ids,observed=count,minimum=target,preferred=preferred,
            expected_ranks=sorted(ranks),rank_gaps={str(k):sorted(ranks-set(v)) for k,v in conf.items() if set(v)!=ranks},
            required=rule.get('required',True),accepted=not (bad or partial) and
            (count>=target or (not rule.get('required',True) and (not count or state=='not_applicable'))))
    return dict(coverage=out,verified=bool(out) and all(v['accepted'] for v in out.values()),
                insufficient=[k for k,v in out.items() if v['status'] in ('uncertain','insufficient','missing')])

