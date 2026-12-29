"""CPU-only offline evidence from rank databases. Never import a model runtime."""
from core import *
import intervals as iv, trace,bisect
import profile_infer as infer
from contextlib import closing
from concurrent.futures import ProcessPoolExecutor

def extract(job):
    i,db,top,pattern,raw=job
    aux=[]
    if raw:
        guard(digest(raw[0])==digest(db),'annotation and original DB disagree')
        aux=raw[1:]
    elif db.with_name('communication.json').is_file():aux=[db.with_name('communication.json')]
    side=db.parent/'steps.json'
    refs={'database':digest(db)}
    if aux:refs['communication']=digest(aux[0])
    with closing(iv.connect(db)) as c:
        tables=trace.tables(c)
        ann=[]
        if 'PYTORCH_API' in tables:
            ann=[(s,int(u),int(v)) for s,u,v in c.execute('select s.value,a.startNs,a.endNs from PYTORCH_API a join STRING_IDS s on s.id=a.name') if int(v)>int(u)]
            ann.sort(key=lambda t:t[1])
        enum={v:k for k,v in c.execute('select * from ENUM_OVERLAP_ANALYSIS_TYPE')}
        ids=[enum[k] for k in ('COMPUTE','COMM_NOT_OVERLAP_COMP','FREE')]
        lo,hi=c.execute('select min(startNs),max(endNs) from OVERLAP_ANALYSIS where type in (?,?,?) and endNs>startNs',ids).fetchone()
        guard(lo and lo<hi,'empty rank')
        rows=[];discovered,candidates=infer.discover(ann,lo,hi)
        mode='window'
        if pattern:
            mode='explicit'
            hits=[(s,int(a),int(b)) for s,a,b in ann if re.fullmatch(pattern,s)]
            guard(hits and all(lo<=a<b<=hi for _,a,b in hits) and all(x[2]<=y[1] for x,y in zip(hits,hits[1:])),'absent or overlapping markers')
            edges=sorted({lo,hi,*[t for _,a,b in hits for t in (a,b)]})
            tags={(a,b):s for s,a,b in hits}
            labels=[tags.get(k,'unmarked') for k in zip(edges,edges[1:])]
        elif side.exists():
            mode='verified_capture'
            ph=side.with_name('intervals.json')
            refs.update(steps=digest(side),windows=digest(ph))
            phases=read(ph)['phases'];rows=read(side)
            guard(rows and len(phases)==len(rows)+2 and all(a[2]==b[1] for a,b in zip(phases,phases[1:])),'invalid phases')
            edges=[p[1] for p in phases]+[phases[-1][2]]
            labels=[phases[0][0]]+[r['path'] for r in rows]+[phases[-1][0]]
            marks=defaultdict(list)
            for s,a,b in ann:marks[int(a)].append((s,int(b)))
            guard(all(any(a<b<=h for _,b in marks[a]) for a,h in zip(edges[1:-2],edges[2:-1])) and any(y==edges[-2] for _,y in marks[edges[-3]]),'boundaries not backed by host events')
        elif discovered:
            mode='inferred'
            edges=sorted({lo,hi,*discovered});labels=['segment']*(len(edges)-1)
        else:
            edges=[lo,hi];labels=['window']
        guard(lo==edges[0] and hi==edges[-1] and all(a<b for a,b in zip(edges,edges[1:])),'rank extent mismatch')
        ops=trace.inventory(db,1e12)['ops']
        plan=dict(cuts=['edge_'+str(j) for j in range(len(edges))],events={},stages=labels,collectives='COMMUNICATION_OP' in tables)
        if 'TASK_PMU_INFO' in tables:
            names=[v for v, in c.execute("select value from STRING_IDS where value like 'ai%_ratio'") if v.endswith('_ratio')]
            if names:plan['counters']={k:names for k,*_ in ops[:top]}
        w=dict(first_ns=lo,last_ns=hi,edges=edges,cost_edges=edges,rank=i)
        info,_=iv.per_rank(c,[],w,plan)
        parts=info['steps']
        events,host=infer.counters(c,aux,parts,tables)
        inferred=infer.signatures(parts,discovered) if discovered and set(discovered)<=set(edges) else None
        if mode=='inferred':labels=inferred
        phases=dict(method=mode,independent=candidates,confirmed=bool(rows and discovered==edges[1:-1]),structural=inferred)
        wanted={k for k,*_ in ops[:top]}|{r['main'][0] for r in rows if r.get('main')}
        signatures=[Counter() for _ in parts]
        if 'inputShapes' in {q[1] for q in c.execute('pragma table_info(COMPUTE_TASK_INFO)')}:
            for name,shape,l,h in c.execute('select s.value,h.value,t.startNs,t.endNs from TASK t join COMPUTE_TASK_INFO f using(globalTaskId) join STRING_IDS s on s.id=f.opType join STRING_IDS h on h.id=f.inputShapes where t.endNs>t.startNs'):
                if name not in wanted:continue
                j=bisect.bisect_right(edges,l)-1
                if 0<=j<len(parts) and h<=edges[j+1]:signatures[j][name,shape.strip('" ')]+=1
        for j,r in enumerate(rows,1):
            x=parts[j]
            guard(r['rank']==i and r['step']==j and len(r['parts_ms'])==3 and max(abs(a-b) for a,b in zip(x['parts'],r['parts_ms']))<.002,'step mismatch')
            if r.get('main'):
                name,shape=r['main']
                n=signatures[j][name,shape.strip('" ')]
                guard(n==r['calls'],f'path signature mismatch {i}/{j}: {name} {n} vs {r["calls"]}')
                x['signature']=[name,shape,n]
        markers=[[] for x in parts]
        for s,u,v in ann:
            j=bisect.bisect_right(edges,u)-1
            if 0<=j<len(parts) and v<=edges[j+1]:markers[j].append((s,u,v))
        for j,(label,x) in enumerate(zip(labels,parts)):
            a,b=x['bounds'];x['label']=label
            x['dispatch']=(info['timing'].get('dispatch') or [{}]*len(parts))[j]
            x['markers']=[[s,(u-a)/1e6,(v-u)/1e6] for s,u,v in sorted(markers[j],key=lambda t:t[1]-t[2])[:12]]
            x['shapes']=[[k,l,n] for (k,l),n in signatures[j].most_common(24)]
            x['families']={k:{f:z[f] for f in ('n','wall','covered','payload','clipped_calls')} for k,z in x['families'].items()}
        return dict(rank=i,parts=parts,first=info['first'],last=info['timing'],checked=len(rows),refs=refs,host=[[s,(a-lo)/1e6,(b-a)/1e6] for s,a,b in sorted(ann,key=lambda t:t[1]-t[2])[:30]],_events=events,host_hash=host,phases=phases)

def gather(a):
    fs=trace.files(a.root)
    guard(not a.expect or a.expect==len(fs),'rank coverage')
    guard(a.jobs>0 and a.top>0,'positive jobs and top')
    raw=trace.files(a.raw) if a.raw else {}
    guard(not raw or set(raw)==set(fs),'rank sets differ')
    with ProcessPoolExecutor(max_workers=a.jobs) as p:
        data=list(p.map(extract,[(i,ls[0],a.top,a.marker,raw.get(i)) for i,ls in fs.items()]))
    peer=infer.peers(data,a.clock_basis)
    freeze(a.out,'observation',dict(series=data,marker=a.marker,peers=peer),{str(d['rank'])+'/'+k:v for d in data for k,v in d['refs'].items()})

def register(sp,cli):
    p=sp.add_parser('extract-depth')
    p.add_argument('root');p.add_argument('out')
    p.add_argument('--jobs',type=int,default=2);p.add_argument('--expect',type=int)
    p.add_argument('--top',type=int,default=6);p.add_argument('--marker')
    p.add_argument('--raw',help='original capture with per-rank communication.json, matched by raw DB digest')
    p.add_argument('--clock-basis',help='evidence for common host clock; also requires hardware trace HOST_INFO match')
    cli['extract-depth']=gather
    import profile_views
    if hasattr(profile_views,'register'):profile_views.register(sp,cli)
