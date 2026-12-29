"""Rank-local activity, scoped collective alignment and dependency counterfactuals."""
from sources import *
from intervals import union
from graphlib import TopologicalSorter

def occupancy(seq):
    edges=union(seq)
    return sum(y-x for x,y in edges)

def activities(rows,scale,error=None,scenario=None):
    # Absolute stamps stay integers until after subtraction.
    ids={};groups=defaultdict(list);by=defaultdict(list);each=defaultdict(list)
    for r in rows:
        x,y=map(stamp,(r['start'],r['stop']))
        key=str(r['event']);rank=str(r['rank']);op=str(r['op'])
        guard(y>x and key not in ids,'event must be unique with positive duration')
        cost=float(r['work']) if r.get('work') not in (None,'') else None
        guard(cost is None or math.isfinite(cost) and cost>=0,'work')
        role=str(r.get('role',''));phase=str(r.get('phase',''))
        z=dict(op=op,rank=rank,start=x,stop=y,work=cost,role=role,phase=phase,
               parents=[q.strip() for q in str(r.get('parents') or '').split(',') if q.strip()])
        for k in ('batch','request','shape','unit'):
            if k in r:z[k]=r[k]
        ids[key]=z;each[rank].append(z)
        by[role,phase,op,z.get('unit','')].append(z)
        if r.get('group') not in (None,''):
            guard(r.get('sequence') not in (None,''),'missing collective occurrence')
            groups[str(r['group']),str(r['sequence']),op].append((z,r.get('members')))
    ranks={}
    for rank,seq in sorted(each.items()):
        seq.sort(key=lambda z:z['start']);times=[(z['start'],z['stop']) for z in seq]
        busy=occupancy(times)
        ranks[rank]=dict(path=[x['op'] for x in seq],busy_s=busy*scale,n=len(seq),
                         overlap_s=(sum(t-s for s,t in times)-busy)*scale)
    loads=[]
    for (role,phase,op,u),seq in by.items():
        samples=[]
        for rank in sorted({z['rank'] for z in seq}):
            cells=[z for z in seq if z['rank']==rank]
            busy=occupancy([(z['start'],z['stop']) for z in cells])*scale
            mass=sum(z['work'] for z in cells) if all(z['work'] is not None for z in cells) else None
            samples.append(dict(rank=rank,calls=len(cells),busy_s=busy,work=mass,
                                seconds_per_unit=busy/mass if mass else None))
        def spread(k):
            vs=[r[k] for r in samples]
            if None not in vs:return max(vs)-min(vs)
        loads.append(dict(role=role,phase=phase,op=op,unit=u,participants=len(samples),per_rank=samples,
                          call_range=spread('calls'),work_range=spread('work'),time_range_s=spread('busy_s'),
                          unit_time_range=spread('seconds_per_unit')))
    collectives=[]
    for (gid,seq,op),rows in sorted(groups.items()):
        members=[r['rank'] for r,m in rows]
        expected=[sorted(x.strip() for x in str(m).split(',')) for r,m in rows if m]
        complete=len(expected)==len(rows)==len(set(members)) and all(g==sorted(members) for g in expected)
        starts=[r['start'] for r,m in rows];ends=[r['stop'] for r,m in rows]
        v=dict(group=gid,sequence=seq,op=op,ranks=sorted(members),complete=complete)
        if complete and error is not None:
            d=(max(starts)-min(starts))*scale
            v.update(arrival_s=d,lower_s=max(0,d-2*error),upper_s=d+2*error,
                     finish_span_s=(max(ends)-min(ends))*scale)
        collectives.append(v)
    graph={k:v['parents'] for k,v in ids.items()}
    guard(all(set(s)<=ids.keys() for s in graph.values()),'unknown predecessor')
    order=list(TopologicalSorter(graph).static_order())
    graph_ok=True;slacks={}
    for k in order:
        r=ids[k];before=[ids[p] for p in graph[k]]
        if before:
            graph_ok &= all(p['rank']==r['rank'] or error is not None for p in before)
            before_end=max(p['stop'] for p in before)
            guard(not graph_ok or before_end<=r['start'],'predecessor unfinished')
            slacks[k]=(r['start']-before_end)*scale
    report=dict(event_graph=dict(nodes=ids,order=order,clock_error_s=error,comparable=graph_ok,
                                  edge_count=sum(map(len,graph.values()))),local_paths=ranks,
                loads=sorted(loads,key=lambda a:-a['time_range_s']),collectives=collectives)
    if scenario:
        edits={}
        for target,amount in (scenario if isinstance(scenario[0],(list,tuple)) else [scenario]):
            value=float(amount)
            guard(graph_ok and value>0 and target in ids and value<=(ids[target]['stop']-ids[target]['start'])*scale,'unusable edit')
            bind(edits,target,value)
        delta=sum(edits.values())
        guard(len(ranks)==1 or error is not None,'no shared clock')
        # Hold all observed release gaps unchanged. A join follows its latest predecessor.
        shifts={}
        for k in order:
            parents=graph[k]
            propagated=0.
            if parents:
                base=max(ids[p]['stop'] for p in parents)
                propagated=min((base-ids[p]['stop'])*scale+shifts[p] for p in parents)
            shifts[k]=propagated+edits.get(k,0.)
        end=max(z['stop'] for z in ids.values())
        net=max(0,min((end-z['stop'])*scale+shifts[k] for k,z in ids.items()))
        report['scenario']=dict(event=target if len(edits)==1 else None,edits=edits,local_s=delta,net_s=net,pass_through=net/delta,
           window_s=(end-min(z['start'] for z in ids.values()))*scale,by_node_s=shifts,
           assumption='observed edges only; fixed gaps, centered clocks, no changed contention')
    return report

def activity(a):
    rows,h=mapped(a,['event','rank','op','start','stop'],['parents','batch','request','group','members','sequence','role','work','unit','phase','shape'])
    if a.batch is not None:
        rows=[r for r in rows if str(r.get('batch'))==a.batch]
        guard(rows,'batch missing')
    guard(a.clock_error is None or a.clock_error>=0,'clock bound')
    emit(a,activities(rows,UNITS[a.unit],a.clock_error,a.reduce),h)

def mesh(a):
    from trace import files,tables
    from intervals import collect,connect
    from contextlib import closing
    fs=files(a.input);hashes={};streams=defaultdict(list);ranks={}
    for rank,paths in fs.items():
        for f in paths:hashes[str(f.relative_to(a.input))]=digest(f)
        with closing(connect(paths[0])) as c:
            events=collect(c,paths[1:]) if 'COMMUNICATION_OP' in tables(c) else []
            ranks[str(rank)]=len(events)
            for e in events:
                streams[e['group'],e['name'],e['kind'],e['ranks']].append((rank,e))
    groups=defaultdict(list)
    for (group,name,kind,world),rows in streams.items():
        who=sorted({i for i,r in rows});ok=len(who)==len(rows)==world
        groups[group,kind,world,tuple(who),ok].append(rows)
    grid=[]
    for (group,kind,size,who,ok),units in sorted(groups.items()):
        row=dict(group=group,op=kind,size=size,observed=list(who),valid=ok,instances=len(units))
        if ok and a.clock_error is not None:
            guard(a.clock_error>=0,'clock error per rank in seconds')
            diffs=[(max(r['start'] for i,r in it)-min(r['start'] for i,r in it))/1e9 for it in units]
            row.update(arrival_s=quantiles(diffs),above_error=sum(x>2*a.clock_error for x in diffs))
        grid.append(row)
    freeze(a.out,'observation',dict(mesh=grid,per_rank=ranks,clock_error_s=a.clock_error),hashes)
def parser(sp):
    p=sp.add_parser('activity');fields(p);p.add_argument('--batch');p.add_argument('--reduce',nargs=2,action='append');p.add_argument('--clock-error',type=float)
    p=sp.add_parser('mesh');p.add_argument('input',type=Path);p.add_argument('out',type=Path);p.add_argument('--clock-error',type=float)
