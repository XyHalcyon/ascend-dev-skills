"""Request arithmetic. Never align device windows by name or extrapolate short runs."""
from core import *
from statistics import median,mean
def positive(x):return type(x) in (int,float) and math.isfinite(x) and x>0
def model(r):
    t=r['seconds']*1000;guard(positive(t),'invalid service duration')
    o=r.get('observed') or {};wall=o.get('wall_s')
    z=dict(case=r['case'],scenario=r['scenario'],service_ms=t,client_s=wall,steps=o.get('steps_requested'),
           client_difference_ms=wall*1000-t if positive(wall) else None,phase_ms={},residual_ms=t,method='service_only')
    if o.get('intervals_ms'):
        # Half-open intervals measured relative to this request. Never double-count nested phases.
        events=defaultdict(Counter);counts=Counter()
        for e in o['intervals_ms']:
            guard(e['request_id']==r.get('request_id') and e['request_id'] and e['clock']=='service','unlinked clocks')
            a,b=e['start'],e['end'];phase=e['phase']
            guard(0<=a<b<=t and phase and phase!='[overlap]','outside request')
            events[a][phase]+=1;events[b][phase]-=1;counts[phase]+=1
        active=Counter();bins=Counter();prev=0
        for now,delta in sorted(events.items()):
            if active:bins[next(iter(active)) if len(active)==1 else '[overlap]']+=now-prev
            active.update(delta);active=+active;prev=now
        z.update(phase_ms=dict(bins),residual_ms=max(0,t-sum(bins.values())),method='same_request_union',counts=dict(counts))
    else:
        observed={k:v for k,v in (o.get('stage_durations_raw') or {}).items() if k.endswith('_ms') and positive(v)}
        z['recorded_ms']=observed
        # With no interval timestamps only a single measured component may be subtracted.
        if observed:
            k=max(observed,key=observed.get);value=observed[k]
            if value<=t:
                z.update(phase_ms={k:value},method='single_duration_conditional',residual_ms=t-value)
            else:z.update(method='incompatible_durations')
    guard(abs(sum(z['phase_ms'].values())+z['residual_ms']-t)<1e-5,'request equation')
    z['fractions']={k:v/t for k,v in z['phase_ms'].items()}
    z['points_per_second']=100000/t
    return z
def measure(d,add):
    grouped=defaultdict(list)
    for j,r in enumerate(d['formal_rows']):
        z=model(r);add('model'+str(j),**z)
        grouped[(r.get('version'),r['scenario'],r.get('service'),str(r.get('workload')),r.get('input_digest'),z['steps'])].append(z)
    for i,(k,rows) in enumerate(grouped.items()):
        t=[r['service_ms'] for r in rows]
        add('workload'+str(i),identity=list(k),observations=len(rows),median_ms=median(t),average_ms=mean(t),cases=[r['case'] for r in rows])
def paths(f):
    for k,r in list(f.items()):
        if 'sequence' not in r:continue
        pref=k.split('.')[0]
        stages=[(n,v) for n,v in f.items() if n.startswith(pref+'.') and 'label' in v]
        parts={n:v['mean_ms']*v['n'] for n,v in stages}
        guard(abs(sum(parts.values())-r['mean_ms'])<.001,'step accounting')
        bind(f,pref+'.budget',dict(total_ms=r['mean_ms'],phase_ms=parts,category_ms={q:sum(v[q]*v['n'] for n,v in stages) for q in ['compute_ms','exposed_ms','idle_ms']},
            delta_ms_per_ms_saved_each={n:v['n'] for n,v in stages},request_mapping=None))
