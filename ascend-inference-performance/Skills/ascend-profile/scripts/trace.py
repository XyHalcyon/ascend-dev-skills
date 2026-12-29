"""Host event discovery and queries over arbitrary time boundaries."""
import re,sqlite3,bisect,os
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from core import *
from intervals import connect,collect,host
def files(src):
    root=Path(src);fs={}
    for f in sorted(root.rglob('*')):
        if not f.is_file() or f.suffix.lower() not in ('.db','.sqlite','.sqlite3'):continue
        with f.open('rb') as handle:
            if handle.read(16)!=b'SQLite format 3\x00':continue
        checkpath(f,root)
        with closing(connect(f)) as c:
            names=tables(c)
            if not 'OVERLAP_ANALYSIS' in names:continue
            m=re.search(r'(\d+)$',f.stem)
            ranks={row[0] for row in c.execute('select rankId from RANK_DEVICE_MAP')} if 'RANK_DEVICE_MAP' in names else set()
            if ranks=={-1} and 'PYTORCH_API' not in names:
                # Auxiliary profiler DBs can coexist with one runtime DB per rank.
                print('Excluded unassigned auxiliary database:',f.relative_to(root),file=sys.stderr)
                continue
            guard(len(ranks)<=1,'multi-rank database')
            guard(ranks or m,'rank unavailable: provide rank mapping or numbered database')
            i=next(iter(ranks),int(m[1]) if m else None)
            guard(type(i)==int and i>=0,'invalid rank')
            guard(i not in fs,'select one capture per query, duplicate rank')
            aux=f.with_name('communication.json')
            fs[i]=[f]+([checkpath(aux,root)] if aux.is_file() else [])
    guard(fs,'no supported db')
    return dict(sorted(fs.items()))
def tables(c):return {x[0] for x in c.execute("select name from sqlite_master where type='table'")}
def inventory(db,minimum=0,search=None):
    with closing(connect(db)) as c:
        names=tables(c);events=[];groups=[]
        if 'PYTORCH_API' in names:
            sql='select s.value,count(*),min(a.startNs),max(a.endNs-a.startNs) from PYTORCH_API a join STRING_IDS s on s.id=a.name'
            if search:sql+=' where instr(lower(s.value),lower(?))>0'
            sql+=' group by a.name having max(a.endNs-a.startNs)>=? order by 4 desc'
            events=list(c.execute(sql,([search] if search else [])+[minimum*1e6]))
        if 'COMMUNICATION_OP' in names:
            groups=list(c.execute('select t.value,g.value,c.rankSize,count(*),min(c.count),max(c.count) from COMMUNICATION_OP c join STRING_IDS t on t.id=c.opType join STRING_IDS g on c.groupName=g.id group by 1,2,3 order by 4 desc'))
        ranks=list(c.execute('select v.value,count(*),round(sum(endNs-startNs)/1e6,4) from COMPUTE_TASK_INFO f join TASK t using(globalTaskId) join STRING_IDS v on v.id=f.opType group by v.value order by 3 desc'))
        return dict(events=events,groups=groups,ops=ranks)
def scan(a):
    fs=files(a.src)
    print('ranks',list(fs))
    for i in a.rank or [next(iter(fs))]:
        d=inventory(fs[i][0],a.min_ms,a.find)
        print(i,'collectives',d['groups'][:a.limit],'operators',d['ops'][:a.limit])
        for k,n,start,t in d['events'][:a.limit]:print(n,round(t/1e6,3),k)
def choose(db,cli):
    c=connect(db);ts=tables(c)
    lo,hi=c.execute("select min(startNs),max(endNs) from OVERLAP_ANALYSIS").fetchone()
    match={}
    sel=dict(cli.event);lookup={}
    guard(len(sel)==len(cli.event),'duplicate alias')
    guard(not(cli.timeline and cli.cycle),'select one type of partition')
    if sel:
        guard("PYTORCH_API" in ts,"no host annotations")
        records=host(c,list(sel.values()),0,hi)
        for key,suffix in sel.items():
            found=[t for t in records if t.endswith(suffix)]
            if found:
                if len(found)>1 and key not in cli.earliest:raise ValueError(f'ambiguous {key}, choose a longer suffix')
                name=min(found,key=lambda t:records[t][0][0]);match[key]=records[name];lookup[key]=name
    origin=None
    if cli.origin:
        values=match.get(cli.origin,[])
        guard(len(values)==1,'nonunique origin');origin=values[0]
    edges=[lo,hi];labels=[];cuts=['start','end']
    if cli.cycle:
        k,q=cli.cycle
        end=hi if q=='end' else match[q][0][0]
        edges=[a for a,b in match[k]]+[end]
        guard(edges[0]>=lo and end<=hi and all(l<h for l,h in zip(edges,edges[1:])),'invalid repeated windows')
    if cli.timeline:
        guard(cli.local_paths or all(match.get(k) for k in cli.timeline),'requested event absent')
        hits=sorted((a,b,k) for k in cli.timeline for a,b in match.get(k,[]) if lo<=a<b<=hi)
        guard((hits or cli.local_paths) and all(x[1]<=y[0] for x,y in zip(hits,hits[1:])),'overlapping host intervals, use separate views')
        edges=sorted({lo,hi,*[v for a,b,k in hits for v in (a,b)]})
        lookup_span={(a,b):k for a,b,k in hits}
        labels=[lookup_span.get(pair,'unmarked') for pair in zip(edges,edges[1:])]
        cuts=['start',*[f'edge_{i}' for i in range(1,len(labels))],'end']
    if cli.cut:
        guard(not cli.timeline,'one partition per view')
        cuts=['start']
        for item in cli.cut:
            bits=item.split('/')
            if len(bits)==1:cuts.append(item)
            elif bits[1]=='gap':cuts.append(dict(alias=bits[0],gap_ms=float(bits[2]),gap_edge=bits[3]))
            else:cuts.append(dict(alias=bits[0],index=int(bits[1]),edge=bits[2]))
        cuts.append('end')
    steps=[]
    for a,b in zip(edges,edges[1:]):
        steps.append(dict(hits={k:sum(a<=x<b for x,y in match.get(k,[])) for k in sel},work=Counter(),count=Counter()))
    plan=dict(cuts=cuts,events=lookup,collectives='COMMUNICATION_OP' in ts,stages=labels or [str(i) for i in range(len(cuts)-1)])
    guard(cli.motif or cli.motif_divisor is None,'requires a verified communication motif')
    if cli.motif:
        u,g,v,h=cli.motif
        seq=collect(c,[]);ns=[sum(a<=r['start']<b and r['kind']==v and r['group']==h for r in seq) for a,b in zip(edges,edges[1:])]
        guard(min(ns)>0,'missing collective')
        divisor=cli.motif_divisor if cli.motif_divisor is not None else math.gcd(*ns)
        guard(divisor>0 and all(n%divisor==0 for n in ns),'invalid terminal group size')
        for n,r in zip(ns,steps):r["units"]=n//divisor
        plan['body']=dict(first=u,first_group=g,last=v,last_group=h)
    if cli.probe and 'TASK_PMU_INFO' in ts:
        names=[s for s, in c.execute("select value from STRING_IDS where value like 'ai%_ratio'") if s.endswith('_ratio')]
        if names:plan['counters']={k:names for k in cli.probe}
    for i,x,y,op in cli.barrier:plan.setdefault('sync',{})[i]=dict(stage=int(i),kind=x,group=y,op=op)
    cost=edges
    if cli.cost_edge:
        cost=[a for a,b in match[cli.cost_edge]]+[edges[-1]]
        guard(len(cost)==len(edges) and all(x<=v<y for x,v,y in zip(edges,cost,edges[1:])),'ambiguous nested markers')
    if cli.cost_stop:
        stop=match[cli.cost_stop][0][0]
        guard(cost[-2]<stop<=hi,'invalid end of weighting scope')
        cost=cost[:-1]+[stop]
    c.close()
    return dict(first_ns=lo,last_ns=hi,origin=origin,steps=steps,edges=edges,cost_edges=cost),plan
def runrank(task):
    i,group,cli=task
    meta,plan=choose(group[0],cli);meta['rank']=i
    import intervals,association
    with closing(connect(group[0])) as c:
        info,m=intervals.per_rank(c,group[1:],meta,plan)
        edges=meta['cost_edges'];steps=meta['steps'];totals=defaultdict(lambda:[0,0.])
        if {'timestampNs','freq'}<={z[1] for z in c.execute('pragma table_info(AICORE_FREQ)')}:
            records=list(c.execute('select freq,count(*) from AICORE_FREQ where timestampNs>=? and timestampNs<? and freq is not null group by freq order by freq',(meta['first_ns'],meta['last_ns'])))
            if records:info['clock_samples']=dict(lo=records[0][0],hi=records[-1][0],n=sum(t for f,t in records),levels=records)
        cols={z[1] for z in c.execute('pragma table_info(COMPUTE_TASK_INFO)')}
        names=['inputShapes','inputDataTypes','inputFormats','name','outputShapes','outputDataTypes','outputFormats']
        io=defaultdict(Counter)
        select=','.join('(select value from STRING_IDS where id=f.'+s+')' if s in cols else "''" for s in names)
        query='select v.value,t.startNs,t.endNs,'+select+' from COMPUTE_TASK_INFO f join TASK t using(globalTaskId) join STRING_IDS v on v.id=f.opType where t.endNs>t.startNs'
        inner=[z['bounds'][0] for z in info['steps']]
        signatures=[Counter() for _ in inner]
        probe=association.Coincidence(collect(c,[])) if cli.concurrent and inner and 'COMMUNICATION_OP' in tables(c) else None
        cost_calls=[Counter() for _ in steps]
        if 'HOST_INFO' in tables(c):
            host_rows=c.execute('select * from HOST_INFO').fetchall()
            if host_rows and any(str(col or '').strip() for row in host_rows for col in row):
                info['host_id_digest']=hashlib.sha256(repr(sorted(map(repr,host_rows))).encode()).hexdigest()
        for op,l,h,*rest in c.execute(query):
            a=max(l,meta['first_ns']);b=min(h,meta['last_ns'])
            if b<=a:continue
            key=(op,*[str(t or '').strip('"') for t in rest[:4]])
            io[key[:4]][tuple(str(t or '').strip('"') for t in rest[4:])]+=1
            val=totals[key];val[0]+=1;val[1]+=(b-a)/1e6
            jj=bisect.bisect_right(inner,a)-1
            if jj>=0 and a<info['steps'][jj]['bounds'][1]:
                signatures[jj][key[:2]]+=1
                if probe and l==a and h==b and b<=info['steps'][jj]['bounds'][1] and all(key[:4]):
                    probe.record(jj,key,a,b)
            j=bisect.bisect_right(edges,a)-1
            if 0<=j<len(steps):
                steps[j]['work'][op]+=(b-a)/1e6;steps[j]['count'][op]+=1
                cost_calls[j][key[:4]]+=1
        info['shapes']=[[*key,*val] for key,val in sorted(totals.items(),key=lambda v:-v[1][1])]
        info['outputs']=[[*k,*o,n] for k,seen in sorted(io.items()) for o,n in sorted(seen.items())]
        for t,row,counts in zip(info['steps'],signatures,cost_calls):
            t['by_shape']=[[k,l,n] for (k,l),n in sorted(row.items())]
            t['signature_counts']=[[*s,n] for s,n in sorted(counts.items())]
        if probe:
            for j,*record in probe.export():info['steps'][j].setdefault('concurrent',[]).append(record)
        info['edges']=edges
        for z,r in zip(info['steps'],steps):z.update(r)
        info['labels']=plan['stages']
        info['symbols']=plan['events']
    return info,m,{str(p.relative_to(cli.src)):digest(p) for p in group}
def measure(a):
    fs=files(a.src)
    if a.members:
        guard(len(set(a.members))==len(a.members) and set(a.members)<=fs.keys(),'check role membership')
        fs={i:v for i,v in fs.items() if i in a.members}
    if a.aligned:guard(a.clock_basis and a.clock_basis.strip(),'--aligned requires --clock-basis with synchronization evidence and limits')
    if a.expect:guard(len(fs)==a.expect,'incomplete capture')
    args=[(i,g,a) for i,g in fs.items()]
    if a.jobs>1:
        with ProcessPoolExecutor(a.jobs) as pool:res=list(pool.map(runrank,args))
    else:res=list(map(runrank,args))
    plan={'sync':{k:{} for k,*_ in a.barrier},'stages':res[0][0]['labels']}
    data=[r for r,m,h in res]
    if a.local_paths:
        guard(not a.aligned and not a.barrier,'use mesh to evaluate group timing')
        paths={str(r['rank']):dict(labels=r['labels'],steps=[dict(hits=x['hits'],duration_ms=sum(x['parts']),ops=x['calls']) for x in r['steps']],window_ms=(r['stages'][-1]['bounds'][1]-r['stages'][0]['bounds'][0])/1e6) for r in data}
        freeze(a.out,'observation',dict(local_paths=paths,individual=data,query={k:v for k,v in vars(a).items() if k not in ('src','out','jobs')}),{k:v for _,_,h in res for k,v in h.items()})
        return
    import association
    association.offsets(data,[m for r,m,h in res])
    if a.aligned:align(data,[m for r,m,h in res],plan)
    names=plan['stages']
    guard(all(t['labels']==names for t in data),'different stage ordering across ranks, query by rank group')
    guard(all(len(r['steps'])==len(data[0]['steps']) for r in data),'different event counts')
    src={k:v for _,_,h in res for k,v in h.items()}
    freeze(a.out,'device',dict(ranks=data,aligned=a.aligned,query={k:v for k,v in vars(a).items() if k not in ['src','out','jobs']}),src)
def align(data,maps,plan):
    from statistics import fmean
    require=guard
    require(all(z['pattern']==data[0]['pattern'] for z in data),'inconsistent repeat signature')
    groups=defaultdict(list);latest=defaultdict(Counter)
    for key in sorted(set.intersection(*(set(m) for m in maps))):
        rows=[m[key] for m in maps];i,k,_,_=rows[0]
        if key[-1]!=len(maps) or any(z[:2]!=(i,k) for z in rows):continue
        arrivals=[z[2] for z in rows]
        groups[i,k].append((max(arrivals)-min(arrivals))/1e6)
        if arrivals.count(max(arrivals))==1:latest[i,k][arrivals.index(max(arrivals))]+=1
    for (i,k),arr in groups.items():
        for j,d in enumerate(data):
            d['steps'][i]['families'][k].update(skew_ms=fmean(arr),matched=len(arr))
            d['steps'][i].setdefault('last_arrivals',{})[k]=latest[i,k][j]
    for name in plan.get('sync',{}):
        lists=[r['sync'][name] for r in data]
        require(lists[0] and all([z['key'] for z in a]==[z['key'] for z in lists[0]] for a in lists),'incomplete sync '+name)
        for ops in zip(*lists):
            require(ops[0]['key'][-1]==len(lists),'incomplete sync group')
            early=min(z['at'] for z in ops)
            for z in ops:z['arrival_ms']=(z['at']-early)/1e6
def parser(sp):
    p=sp.add_parser("nest");p.add_argument("src",type=Path);p.add_argument("out",type=Path);p.add_argument("--parent",required=True);p.add_argument("--find");p.add_argument("--limit",type=int,default=32)
    p=sp.add_parser('scan');p.add_argument('src',type=Path);p.add_argument('--rank',type=int,action='append');p.add_argument('--find');p.add_argument('--limit',type=int,default=32);p.add_argument('--min-ms',type=float,default=0)
    p=sp.add_parser('measure');p.add_argument('src',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--concurrent',action='store_true')
    p.add_argument('--motif-divisor',type=int)
    p.add_argument('--event',nargs=2,action='append',default=[]);p.add_argument('--earliest',action='append',default=[]);p.add_argument('--origin')
    p.add_argument('--cost-stop');p.add_argument('--cost-edge');p.add_argument('--timeline',nargs='+');p.add_argument('--cut',nargs='+');p.add_argument('--cycle',nargs=2)
    p.add_argument('--barrier',nargs=4,action='append',default=[]);p.add_argument('--motif',nargs=4);p.add_argument('--probe',nargs='+')
    p.add_argument('--members',nargs='+',type=int);p.add_argument('--local-paths',action='store_true');p.add_argument('--clock-basis')
    p.add_argument('--aligned',action='store_true');p.add_argument('--jobs',type=int,default=1);p.add_argument('--expect',type=int)
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();parser(p.add_subparsers(dest='act',required=True))
    a=p.parse_args();(measure if a.act=='measure' else scan)(a)

def nested_rank(db,suffix,restrict):
    """Count children in disjoint host regions, retaining evidence for every repetition."""
    with closing(connect(db)) as c:
        guard('PYTORCH_API' in tables(c),'no host records')
        names={r[1] for r in c.execute('pragma table_info(PYTORCH_API)')}
        tid='a.globalTid' if 'globalTid' in names else 'null'
        ends=""" from PYTORCH_API a join STRING_IDS s on s.id=a.name """
        fields='select s.value,cast(a.startNs as integer),cast(a.endNs as integer),'+tid
        spans=list(c.execute(fields+ends+'where a.name in (select id from STRING_IDS where substr(value,-length(?))=?) order by 2',(suffix,suffix)))
        guard(spans and len({x[0] for x in spans})==1,'need unique parent suffix on every rank: '+suffix)
        guard(all(b>a for k,a,b,t in spans) and all(x[2]<=y[1] for x,y in zip(spans,spans[1:])),'overlapping or invalid parent spans')
        start=[o[1] for o in spans]
        holds=lambda:([0]*len(spans),[0.]*len(spans))
        matches=defaultdict(holds)
        sql=fields+ends+'where cast(a.startNs as integer)>=? and cast(a.startNs as integer)<?'
        for name,l,h,thread in c.execute(sql,(start[0],spans[-1][2])):
            if not name or name==spans[0][0] or h<=l or (restrict and restrict not in name):continue
            j=bisect.bisect_right(start,l)-1
            if h>spans[j][2] or thread!=spans[j][3]:continue
            counts,times=matches[name];counts[j]+=1;times[j]+=(h-l)/1e6
        return dict(parent=spans[0][0],same_thread=tid!='null' and all(t is not None for k,a,b,t in spans),
                    rounds=len(spans),ms=[(b-a)/1e6 for k,a,b,t in spans]),dict(matches)
def nest(a):
    fs=files(a.src);roots=[];children=[];sources={}
    guard(a.limit>0 and a.parent,'need parent marker and positive limit')
    for dev,entry in fs.items():
        db=entry[0]
        root,candidates=nested_rank(db,a.parent,a.find)
        root['rank']=dev;roots.append(root);children.append(candidates)
        sources[str(db.relative_to(a.src))]=digest(db)
    guard(len({(s['parent'],s['rounds']) for s in roots})==1,'inconsistent host regions across ranks')
    n=roots[0]['rounds'];rows=[]
    for name in sorted(set.union(*(set(s) for s in children))):
        counts,times=zip(*(c.get(name,([0]*n,[0.]*n)) for c in children))
        totals=[sum(c) for c in zip(*counts)]
        rows.append(dict(symbol=name,counts=list(counts),per_round=totals,rank_totals=[sum(c) for c in counts],
                         stable=all(len(set(c))==1 for c in counts),asymmetric=any(len(set(c))>1 for c in zip(*counts)),
                         mean_ms=st.fmean(sum(t) for t in times)/n))
    rows.sort(key=lambda x:-x['mean_ms'])
    guard(rows,'no contained events')
    summary=dict(parent=roots[0]['parent'],rank_ids=list(fs),n=n,thread_bound=all(x['same_thread'] for x in roots),
                 regions=roots,candidates=rows[:a.limit],available=len(rows))
    freeze(a.out,'nest',summary,sources)
    print('parent',summary['parent'],'ranks',list(fs),'rounds',n,'thread_bound',summary['thread_bound'])
    for j,r in enumerate(rows[:a.limit]):
        print(j,round(r['mean_ms'],3),'mean inclusive ms per rank per round','counts for first round',[v[0] for v in r['counts']],'stable',r['stable'],r['symbol'])
