"""Execution accounting on explicit scheduler slices, expert assignments and client clocks."""
from sources import *

def integer(t):
    guard(not isinstance(t,bool) and re.fullmatch(r'\d+',str(t)),'nonnegative integer count required')
    return int(t)

def union_ticks(intervals):
    total=0;last=None
    for x,y in sorted(intervals):
        total+=y-x if last is None else max(0,y-max(last,x))
        last=y if last is None else max(last,y)
    return total

def schedule(a):
    cols=['tokens','delivered','kv','hit','proposed','accepted']
    rows,h=mapped(a,['tick','request','phase','start','stop'],cols+['lane','role'])
    scale=UNITS[a.unit];ticks={};per=defaultdict(list);strata=defaultdict(list)
    for r in rows:
        q=str(r['request']);k=encode([str(r.get('lane','')),str(r['tick'])])
        x,y=stamp(r['start']),stamp(r['stop'])
        guard(y>x,'bad slice')
        b=ticks.setdefault(k,dict(start=x,stop=y,members={}))
        guard((x,y)==(b['start'],b['stop']),'inconsistent batch interval')
        v={f:integer(r[f]) for f in cols if r.get(f) not in (None,'')}
        if 'accepted' in v:guard(v.get('proposed',-1)>=v['accepted'],'invalid acceptance')
        if 'hit' in v:guard(v.get('tokens',-1)>=v['hit'],'hit exceeds requested tokens')
        bind(b['members'],q,dict(phase=str(r['phase']),role=str(r.get('role','')),**v))
        per[q].append(k)
    for k,b in ticks.items():
        ms=list(b['members'].values());b['width']=len(ms)
        b['phases']=sorted({v['phase'] for v in ms})
        b['duration_s']=(b['stop']-b['start'])*scale
        for f in cols:
            if f!='kv' and all(f in v for v in ms):b[f]=sum(v[f] for v in ms)
        strata[encode([b['phases'],len(ms)])].append(b)
    def stats(sl):
        u=union_ticks((b['start'],b['stop']) for b in sl)*scale
        z=dict(batches=len(sl),duration_s=quantiles(b['duration_s'] for b in sl),union_s=u,
               concurrency_s=max(0,sum(b['duration_s'] for b in sl)-u),
               shared_s=union_ticks((b['start'],b['stop']) for b in sl if b['width']>1)*scale)
        for f in cols:
            if f!='kv' and all(f in b for b in sl):z[f]=sum(b[f] for b in sl)
        if z.get('tokens'):z['busy_s_per_token']=u/z['tokens']
        return z
    requests={}
    for q,ks in per.items():
        ks.sort(key=lambda k:ticks[k]['start'])
        vs=[ticks[k]['members'][q] for k in ks]
        d=stats([ticks[k] for k in ks])
        m=dict(ticks=ks,phases=[v['phase'] for v in vs],roles=[v['role'] for v in vs],
               busy_s=d['union_s'],shared_s=d['shared_s'],parallel_excess_s=d['concurrency_s'])
        for f in cols:
            if all(f in v for v in vs):
                if f=='kv':m['kv_trace']=[v[f] for v in vs]
                else:m[f]=sum(v[f] for v in vs)
        if m.get('tokens') and 'hit' in m:m['hit_share']=m['hit']/m['tokens']
        if m.get('proposed') and 'accepted' in m:m['acceptance']=m['accepted']/m['proposed']
        requests[q]=m
    emit(a,dict(schedule=stats(list(ticks.values())),ticks=ticks,paths=requests,
         combinations={k:stats(z) for k,z in strata.items()},clock=a.clock),h)

def link(table,stream):
    guard(table.get('clock') and table['clock']==stream.get('clock'),'need explicit identical clocks')
    guard(table['query']['unit']==stream['query']['unit'],'time units differ')
    paths=table['paths'];clients=stream['clients']
    guard(paths.keys()==clients.keys(),'incomplete request coverage')
    rows={};scale=UNITS[table['query']['unit']]
    for q,v in paths.items():
        c=clients[q];a,b=c['start'],c['stop']
        guard(v.get('delivered')==c['tokens'],'output coverage differs or unknown')
        spans=[(table['ticks'][k]['start'],table['ticks'][k]['stop']) for k in v['ticks']]
        guard(all(a<=x<y<=b for x,y in spans),'slice outside service boundary')
        lead=(min(x for x,y in spans)-a)*scale;trail=(b-max(y for x,y in spans))*scale
        gap=c['elapsed_s']-lead-trail-v['busy_s']
        guard(gap>=-1e-8,'negative gap')
        rows[q]=dict(elapsed_s=c['elapsed_s'],before_s=lead,after_s=trail,internal_gap_s=max(0,gap),
                  active_s=v['busy_s'],shared_s=v['shared_s'],exclusive_s=max(0,v['busy_s']-v['shared_s']),
                  occupied_fraction=v['busy_s']/c['elapsed_s'],outputs=c['tokens'])
    return dict(binding=rows,matched=len(rows),clock=table['clock'],shared_in_active=True)

def routing(a):
    rows,h=mapped(a,['tick','layer','rank','expert','tokens'],['start','stop','remote','members','group'])
    g=defaultdict(list);scale=UNITS[a.unit]
    for r in rows:
        g[str(r['tick']),str(r['layer']),str(r.get('group',''))].append(r)
    tab=[]
    for (tick,layer,group),obs in g.items():
        times=defaultdict(list);n=Counter();seen=set();experts=Counter();remote=[];expected=[]
        for r in obs:
            p=str(r['rank']);e=str(r['expert'])
            guard((p,e) not in seen,'duplicate assignment; disambiguate tick/layer/group')
            seen.add((p,e));mass=integer(r['tokens']);n[p]+=mass;experts[e]+=mass
            if r.get('members'):expected.append(sorted(t.strip() for t in str(r['members']).split(',')))
            if r.get('remote') not in (None,''):
                v=integer(r['remote']);guard(v<=mass,'remote exceeds routed');remote.append(v)
            if any(x in r for x in ('start','stop')):
                x,y=stamp(r['start']),stamp(r['stop']);guard(x<=y and (not mass or x<y),'bad duration')
                times[p].append((x,y))
        total=sum(n.values())
        complete=len(expected)==len(obs) and all(m==sorted(n) for m in expected)
        z=dict(tick=tick,layer=layer,group=group,rank_counts=dict(n),expert_counts=dict(experts),
               assigned=total,membership_verified=complete,observed_peak_over_mean=max(n.values())*len(n)/total if total else None)
        if len(remote)==len(obs) and total:z['remote_fraction']=sum(remote)/total
        if sum(map(len,times.values()))==len(obs):
            z['busy_s']={p:union_ticks(v)*scale for p,v in times.items()}
            vs=z['busy_s'].values();z['observed_spread_s']=max(vs)-min(vs)
            z['s_per_assignment']={p:t/n[p] for p,t in z['busy_s'].items() if n[p]}
        tab.append(z)
    emit(a,dict(routing=tab,complete=sum(z['membership_verified'] for z in tab),groups=len(tab)),h)

def parser(sp):
    p=sp.add_parser('schedule');fields(p);p.add_argument('--clock')
    p=sp.add_parser('routing');fields(p)

