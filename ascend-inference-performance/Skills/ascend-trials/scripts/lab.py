"""Tabular, timestamped, step and distributed observations. All variable names are runtime evidence."""
from sources import *
from schedule import union_ticks
def summary(args):
    rows,refs=openrows(args)
    for k,v in rows.items():
        if v:print(k,len(v),','.join(v[0].keys()) if isinstance(v[0],dict) else type(v[0]).__name__)
def series(rows,keys,metric,group,rank,world):
    values=defaultdict(lambda:defaultdict(dict))
    integrity=defaultdict(Counter)
    for r in rows:
        for key in ['check','sample_ok']:
            guard(str(r.get(key,True)).lower() not in ('false','0'),'invalid measurement, isolate failed group')
        key=tuple(str(r[x]) for x in keys)
        if world:key+=(str(r[world]),)
        integrity[key]['records']+=1
        for field in ('check','sample_ok'):
            if field in r:integrity[key][field]+=1
        sub=values[key][r[group]]
        guard(r[rank] not in sub,'duplicate participant')
        sub[r[rank]]=float(r[metric])
    data=[]
    for key,cases in sorted(values.items()):
        guard(all(set(v)==set(next(iter(cases.values()))) for v in cases.values()),'missing group member')
        if world:guard(all(len(v)==int(key[-1]) for v in cases.values()),'incomplete rank set')
        seq=[max(z.values()) for z in cases.values()]
        data.append(dict(identity=list(key),stats=agg(seq),samples=seq,groups=list(cases),declared_checks=dict(integrity[key]),per_group_rows=[len(d) for d in cases.values()]))
    return data
def steps(rows,args):
    families=defaultdict(lambda:defaultdict(list))
    for r in rows:
        families[r[args.index]][int(r[args.rank])].append((int(r[args.step]),tuple(str(r[x]) for x in args.by),float(r[args.value])))
    out=[]
    for k,group in sorted(families.items()):
        if args.expect:guard(len(group)==args.expect,'missing participants')
        base=sorted(group[args.leader]);patterns=[(s,p) for s,p,t in base]
        guard(len(set(s for s,p in patterns))==len(base) and all(s+1==t for (s,p),(t,q) in zip(patterns,patterns[1:])),'missing/duplicate step')
        guard(all([(s,p) for s,p,t in sorted(v)]==patterns for v in group.values()),'step signature divergence')
        times=defaultdict(list)
        for s,p,t in base:
            guard(all('|' not in a and a for a in p),'empty or ambiguous path value')
            times['|'.join(p)].append(t)
        out.append(dict(duration_field=args.value,step_bounds=[base[0][0],base[-1][0]],by_rank={str(i):depth.positional_calcs(t for s,p,t in sorted(row)) for i,row in group.items()},request=k,ranks=len(group),leader=args.leader,rank_ids=sorted(group),total=sum(t for s,p,t in base),paths={k:agg(v) for k,v in times.items()},order=['|'.join(p) for s,p in patterns]))
    return out
def event_view(rows,args):
    by=defaultdict(list);markers={}
    for doc in rows:
        for x in doc.get(args.nested,[]) if args.nested else [doc]:
            k=x[args.name];a=int(x[args.start]);b=int(x[args.stop])
            guard(b>=a,'reversed event');by[k].append((a,b,str(x.get(args.label,''))))
    if not by:return {}
    base=min(a for group in by.values() for a,b,_ in group)
    for k,seq in by.items():
        net=union_ticks((a,b) for a,b,_ in seq)
        markers[k]=dict(union_s=net/1e9,parallel_excess_s=(sum(b-a for a,b,_ in seq)-net)/1e9,n=len(seq),first=(min(t[0] for t in seq)-base)/1e9,last=(max(t[1] for t in seq)-base)/1e9,seconds=sum(b-a for a,b,_ in seq)/1e9,by_label={l:sum(b-a for a,b,m in seq if m==l)/1e9 for l in sorted(set(m for _,_,m in seq))},labels=sorted(set(l for a,b,l in seq)))
    return dict(base_ns=base,events=markers,rank=rows[0].get(args.rank) if args.nested and len(rows)==1 else None)
def request_view(rows,entry,warm,controls=None,correlation=None):
    bounds=sorted((x['start_ns'],x['end_ns']) for group in rows.values() for x in group if {'start_ns','end_ns','i'}<=x.keys())
    if not correlation:guard(all(a[1]<=b[0] for a,b in zip(bounds,bounds[1:])),'overlapping requests need --correlation requestKey eventKey')
    seen=set()
    events=[e for r in rows.values() for e in r if e.get('name')==entry and 'ns' in e]
    out=[]
    for k,rs in rows.items():
        for x in rs:
            if not {'start_ns','end_ns','i'}<=x.keys() or str(x['i']) in warm:continue
            a=x['start_ns'];b=x['end_ns']
            guard(b>a,'request time reversed')
            terms={t:x[t] for t in controls or []}
            guard(all(v not in [None,'',[],{}] for v in terms.values()),'empty control')
            fingerprint=hashlib.sha256(encode(terms).encode()).hexdigest() if terms else None
            if correlation:
                req,ev=correlation
                guard(x[req] not in (None,'') and x[req] not in seen,'ambiguous correlation key')
                seen.add(x[req])
            hits=[(int(y['ns']),y['kind']) for y in events if a<=int(y['ns'])<b and (not correlation or y.get(ev)==x[req])]
            starts=[t for t,kind in hits if kind=='start']
            guard(starts,'unmatched entry')
            out.append(dict(controls_id=fingerprint,idx=x['i'],wall=(b-a)/1e9,reported=x.get('http_s'),initial=(min(starts)-a)/1e9,count=len(starts),prior_end=any(t<min(starts) and z=='end' for t,z in hits)))
    return out
def tokens(rows,args):
    out=[]
    for r in rows:
        ts=list(map(float,r[args.token_times]));start=float(r[args.start]);end=float(r[args.stop])
        guard(ts and [start,*ts,end]==sorted([start,*ts,end]),'bad token sequence')
        vals=dict(tokens=len(ts),ttft=ts[0]-start,elapsed=end-start,tail=end-ts[-1],request=r[args.index])
        if len(ts)>1:vals.update(tpot=(ts[-1]-ts[0])/(len(ts)-1),itl=agg(b-a for a,b in zip(ts,ts[1:])))
        out.append(vals)
    return out
def tuples(rows):
    header=None;data=[]
    for r in rows:
        s=r['text']
        if not s.startswith('('):header=s;continue
        m=re.fullmatch(r'(\(.*\))\s+(\d+)\s+([\d.]+)',s)
        if m:
            guard(len(m[1])<16000,'tuple too long')
            parts=ast.literal_eval(m[1]);guard(type(parts)==tuple and all(isinstance(v,str) for v in parts),'expected strings')
            data.append(dict(scope=header,keys=[t.strip('"') for t in parts],n=int(m[2]),mean=float(m[3])))
    return data
def observe(args):
    rows,h=openrows(args)
    if args.field:
        mapping=dict(args.field)
        guard(len(mapping)==len(args.field) and all(any(v in row for records in rows.values() for row in records) for v in mapping.values()),'check field maps')
        for seq in rows.values():
            for rec in seq:
                for dest,source in mapping.items():
                    if source not in rec:continue
                    guard(dest not in rec or rec[dest]==rec[source],'column collision')
                    rec[dest]=rec[source]
    sub=lambda mode:mode==args.view
    if sub('matrix'):
        result=series([x for v in rows.values() for x in v],args.by,args.value,args.group,args.rank,args.world)
    elif sub('requests'):result=request_view(rows,args.entry,args.warm,args.by,args.correlation)
    else:
        result={}
        for k,v in rows.items():
            if sub('steps'):result[k]=steps(v,args)
            elif sub('events'):result[k]=event_view(v,args)
            elif sub('tokens'):result[k]=tokens(v,args)
            elif sub('tuples'):result[k]=tuples(v)
            else:result[k]=[{c:x[c] for c in args.by} if args.by else x for x in v]
    guard(result and (not isinstance(result,dict) or any(result.values())),'no observations')
    freeze(args.out,'trial',dict(rows=result,query={k:v for k,v in vars(args).items() if k not in ('out','input')}),h)
def parser(sp):
    for name in ('inspect','observe'):
        p=sp.add_parser(name);p.add_argument('input',type=Path);p.add_argument('--pick',action='append',required=True);p.add_argument('--skip',action='append',default=[])
        if name=='inspect':continue
        p.add_argument('out',type=Path);p.add_argument('--view',choices=['rows','steps','matrix','requests','events','tokens','tuples'],default='rows')
        p.add_argument('--field',nargs=2,action='append',default=[]);p.add_argument('--by',nargs='+');p.add_argument('--correlation',nargs=2);p.add_argument('--leader',type=int,default=0);p.add_argument('--expect',type=int);p.add_argument('--warm',action='append',default=[])
        for arg,default in [('step','step'),('rank','rank'),('group','group'),('world',None),('index','i'),('value',None),('entry',None),('name','name'),('label','label'),('start','start_ns'),('stop','end_ns'),('nested',None),('token-times','token_times')]:p.add_argument('--'+arg,default=default)
if __name__=='__main__':
    p=argparse.ArgumentParser();parser(p.add_subparsers(dest='act',required=True));a=p.parse_args()
    (summary if a.act=='inspect' else observe)(a)
