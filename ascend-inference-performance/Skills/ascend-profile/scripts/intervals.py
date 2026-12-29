"""Device interval arithmetic on raw Ascend exports."""
import sqlite3,bisect,re
from statistics import fmean
from contextlib import closing
from core import guard as require,guard as check,defaultdict,Counter,read
def union(seq):
    out=[]
    for a,b in sorted(seq):
        check(b>=a,'inverted interval')
        if b==a: continue
        if not out or a>out[-1][1]: out.append([a,b])
        else: out[-1][1]=max(b,out[-1][1])
    return out

def length(seq,a,b):
    return sum(max(0,min(b,v)-max(a,u)) for u,v in seq if v>a and u<b)

def exposure(parts,collectives,edges,incidence=None):
    """Partition exposed intervals exactly, never double count concurrent collectives."""
    points=defaultdict(Counter)
    for kind,a,b in collectives:
        key=clean(kind)
        points[int(a)][key]+=1;points[int(b)][key]-=1
    for a,b in parts:
        points[a]['*']+=1;points[b]['*']-=1
    for a in edges:points[a]
    active=Counter();out=defaultdict(Counter);last=None
    for t in sorted(points):
        if last is not None and active['*']:
            k=bisect.bisect_right(edges,last)-1
            ops=[v for v in active if v!='*' and active[v]]
            if incidence is not None and len(ops)>1:
                # Ordered sets of concurrent families are disjoint bins, including higher-order overlaps.
                incidence.setdefault(k,Counter())[tuple(sorted(ops))]+=t-last
            out[k][ops[0] if len(ops)==1 else '并发' if ops else '未匹配']+=(t-last)/1e6
        active.update(points[t]);last=t
    return out
def correlate(con,tables,idles,bounds):
    """Join on exact device start and unique connection. Never infer queue cause from a clock offset."""
    if not {'TASK','CANN_API'}<=tables:return
    for t,keys in [('TASK',{'startNs','endNs','connectionId'}),('CANN_API',{'connectionId','startNs','endNs'})]:
        if not keys<={x[1] for x in con.execute('pragma table_info('+t+')')}:return
    endset={r for l,r in idles}
    candidates=defaultdict(set)
    for a,cid in con.execute('SELECT startNs,connectionId FROM TASK WHERE endNs>startNs AND connectionId>=0'):
        if a in endset:candidates[a].add(cid)
    wanted={next(iter(v)) for v in candidates.values() if len(v)==1}
    calls={}
    for cid,a,b in con.execute('SELECT connectionId,startNs,endNs FROM CANN_API WHERE endNs>=startNs'):
        if cid in wanted:calls[cid]=None if cid in calls else (a,b)
    rows=[]
    for start,stop in bounds:
        result=dict(returned=0,before_call=0,in_call=0,unknown=0)
        for a,b in idles:
            l=max(a,start);r=min(b,stop)
            if r<=l:continue
            ids=candidates.get(b,())
            pair=calls.get(next(iter(ids))) if len(ids)==1 else None
            if not pair or pair[0]>b:
                result['unknown']+=r-l
                continue
            begin,end=pair
            result['returned']+=max(0,r-max(l,end))
            result['before_call']+=max(0,min(r,begin)-l)
            result['in_call']+=max(0,min(r,end)-max(l,begin))
        check(sum(result.values())==length(idles,start,stop),'主机调用核对不闭合')
        rows.append({k:v/1e6 for k,v in result.items()})
    return rows
def connect(db):
    c=sqlite3.connect(db.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    c.execute('pragma trusted_schema=off')
    c.execute('pragma query_only=on')
    return c

def prefix_tasks(c,start,stop,limit=24):
    if stop<=start:return []
    # Preserve all operation families of appreciable size, including wrappers.
    sql="""select s.value,cast(a.startNs as integer),cast(a.endNs as integer)
             from PYTORCH_API a join STRING_IDS s on a.name=s.id
             where a.startNs>=? and a.endNs<=? and a.endNs>a.startNs
             order by a.endNs-a.startNs desc limit ?"""
    return [dict(symbol=k,start_ms=(a-start)/1e6,ms=(b-a)/1e6,end_ms=(b-start)/1e6)
            for k,a,b in c.execute(sql,(start,stop,limit)) if k]

def host(c,terms,lo,hi):
    clause=' or '.join('instr(lower(value),lower(?))>0' for t in terms)
    sql='select value,startNs,endNs from PYTORCH_API join STRING_IDS on name=id where name in (select id from STRING_IDS where '+clause+') order by startNs'
    res=defaultdict(list)
    for k,a,b in c.execute(sql,terms):
        a=int(a);b=int(b)
        if a<hi and b>lo:res[k].append([a,b])
    return res

def order(x):return x['start']
def clean(name):return re.sub('^(?:hcom|hccl)_','',name.lower()).split('_')[0]
def collect(c,aux):
    times={}
    if aux:
        for step in read(aux[0]).values():
            if not isinstance(step,dict):continue
            for group in step.values():
                if not isinstance(group,dict):continue
                for key,z in group.items():
                    if not isinstance(z,dict) or 'Communication Time Info' not in z:continue
                    name=key.split('@')[0]
                    times[name]=None if name in times else z
    rows=[]
    for op,group,a,b,count,dt,n in c.execute('select s.value,g.value,c.startNs,c.endNs,c.count,c.dataType,c.rankSize from COMMUNICATION_OP c join STRING_IDS s on c.opName=s.id join STRING_IDS g on c.groupName=g.id order by c.startNs'):
        if b<=a:continue
        row=dict(name=op,group=group,start=a,end=b,kind=clean(op),count=count,dtype=dt,ranks=n)
        z=times.get(op)
        if z:
            t=z['Communication Time Info']
            if abs(t['Start Timestamp(us)']-a/1000)<1 and abs(t['Elapse Time(ms)']-(b-a)/1e6)<.001:
                row['wait']=t['Wait Time(ms)'];row['transit']=t['Transit Time(ms)']
                row['sync_ms']=t.get('Synchronization Time(ms)')
                row['traffic']={name:v['Transit Size(MB)'] for name,v in z.get('Communication Bandwidth Info',{}).items() if v.get('Transit Size(MB)')}
        rows.append(row)
    return rows
def part(spans,l,h):
    vals=[length(s,l,h)/1e6 for s in spans]
    require(h>=l and abs(sum(vals)-(h-l)/1e6)<.00001,'partition mismatch')
    return vals
def mark(events,rule,lo,hi,spans):
    if rule=='start':return lo
    if rule=='end':return hi
    if rule=='last_busy':return max(q[1] for s in spans[:2] for q in s)
    seq=events.get(rule['alias'],[])
    require(seq,'no matching host event '+rule['alias'])
    t=seq[rule.get('index',0)][int(rule.get('edge','start')=='end')]
    if 'gap_ms' in rule:
        gaps=[(a,b) for a,b in spans[2] if abs(b-t)<=1e6*rule['gap_ms']]
        require(gaps,'no nearby device gap')
        t=max(gaps,key=lambda x:x[1]-x[0])[int(rule['gap_edge']=='end')]
    return t
def boundaries(w,rows,rule):
    # Infer the length of the repeating payload motif from observed counts,
    # keeping communication outside the motif out of the comparison body.
    starts=[];ends=[]
    for l,h in zip(w['edges'],w['edges'][1:]):
        starts.append([r for r in rows if l<=r['start']<h and r['group']==rule['first_group'] and r['kind']==rule['first']])
        ends.append([r for r in rows if l<=r['start']<h and r['group']==rule['last_group'] and r['kind']==rule['last']])
    calls=[s['units'] for s in w['steps']]
    require(all(starts) and all(ends),'missing boundary operation')
    large=calls.index(max(calls));small=calls.index(min(calls))
    require(max(calls)>min(calls)>0,'cannot derive repeat length')
    stride,rem=divmod(len(starts[large])-len(starts[small]),max(calls)-min(calls))
    require(not rem and stride>0,'ambiguous communication counts')
    ref=[(r['count'],r['dtype']) for r in starts[large]]
    hits=[]
    for j in range(len(ref)-stride*max(calls)+1):
        sig=ref[j:j+stride]
        if sig*max(calls)==ref[j:j+stride*max(calls)]:hits.append(j)
    require(hits and hits==list(range(min(hits),max(hits)+1)),'no contiguous repeating signature')
    # All cyclic phases of a motif are candidates until the repeated shape
    # sequence AND the assignment to complete bodies agree on every cycle.
    def fits(j):
        pattern=ref[j:j+stride]
        return all([(r['count'],r['dtype']) for r in xs[j:j+stride*n]]==pattern*n
                   and xs[j]['start']<ys[0]['start'] and xs[j+stride*n-1]['start']<ys[-1]['end']
                   for xs,ys,n in zip(starts,ends,calls))
    feasible=[j for j in hits if fits(j)]
    require(feasible,'no phase valid across all steps')
    offset=feasible[0];sig=ref[offset:offset+stride]
    out=[];variations=[]
    for src,last,n,l,h in zip(starts,ends,calls,w['edges'],w['edges'][1:]):
        require([(r['count'],r['dtype']) for r in src[offset:offset+stride*n]]==sig*n,'changed repeat signature')
        require(len(last)*max(calls)==len(ends[large])*n and len(last)%n==0,'exchange group mismatch')
        a=src[offset]['start'];b=last[-1]['end']
        require(l<=a<last[0]['start'] and src[offset+stride*n-1]['start']<b<=h,'iteration time mismatch')
        candidates=feasible
        variations.append((src[max(candidates)]['start']-a)/1e6)
        out.append((a,b))
    w['start_shift']=variations
    return out,dict(prefix=offset,period=stride,positions=len(feasible),last_per_group=len(ends[large])//max(calls),signature=sig)
def groupstats(rows,spans,l,h):
    total=sum(r['end']-r['start'] for r in rows)/1e6
    interval=union([(r['start'],r['end']) for r in rows])
    seq=spans[1]
    exp=0.
    for a,b in interval:
        i=max(0,bisect.bisect_right(seq,(a,10**25))-1)
        while i<len(seq) and seq[i][0]<b:
            exp+=max(0,min(b,h,seq[i][1])-max(a,l,seq[i][0]))/1e6
            i+=1
    wall=length(interval,l,h)/1e6
    import hashlib
    payload=[(r['count'],r['dtype'],r['ranks']) for r in rows]
    out=dict(payload=hashlib.sha256(repr(payload).encode()).hexdigest(),clipped_calls=sum(r['start']<l or r['end']>h for r in rows),n=len(rows),duration=total,wall=wall,exposed=exp,covered=1-exp/wall if wall else None)
    if all('wait' in r for r in rows):
        out.update(wait=sum(r['wait'] for r in rows),transit=sum(r['transit'] for r in rows))
        for k in set.intersection(*(set(r['traffic']) for r in rows)):
            out['MB_'+k]=sum(r['traffic'][k] for r in rows)
    return out

def per_rank(c,aux,w,plan):
    lo=w['first_ns'];hi=w['last_ns'];origin=w['origin'][0] if w.get('origin') else lo
    types={s:i for i,s in c.execute('select * from ENUM_OVERLAP_ANALYSIS_TYPE')}
    spans=[[(a,b) for a,b in c.execute('select startNs,endNs from OVERLAP_ANALYSIS where type=? order by startNs',(types[t],)) if b>a] for t in ['COMPUTE','COMM_NOT_OVERLAP_COMP','FREE']]
    markers=plan['events'];ev=host(c,list(markers.values()),min(lo,origin),hi) if markers else {}
    events={}
    for alias,term in markers.items():
        hits=[k for k in ev if k.endswith(term)]
        require(len(hits)<=1,'ambiguous event '+term)
        if hits:events[alias]=ev[hits[0]]
    comm=collect(c,aux) if plan.get('collectives',True) else []
    body,pattern=boundaries(w,comm,plan['body']) if 'body' in plan else (list(zip(w['edges'],w['edges'][1:])),{})
    special=dict(body_start=body[0][0],body_end=body[-1][1],iteration_start=w['edges'][0],iteration_end=w['edges'][-1])
    special.update({f'cost_{j}':t for j,t in enumerate(w.get('cost_edges',()))})
    special.update({f'edge_{j}':t for j,t in enumerate(w['edges'])})
    bounds=[special[q] if isinstance(q,str) and q in special else mark(events,q,lo,hi,spans) for q in plan['cuts']]
    require(bounds[0]==lo and bounds[-1]==hi and bounds==sorted(bounds),'invalid stage order '+str(bounds))
    def metrics(l,h):return dict(bounds=[l,h],parts=part(spans,l,h),calls=Counter(),op_ms=Counter())
    stages=[metrics(a,b) for a,b in zip(bounds,bounds[1:])]
    steps=[metrics(a,b) for a,b in body];controls={}
    for k,v in events.items():
        controls[k]=[dict(start=(a-origin)/1e6,duration=(b-a)/1e6,after_busy=max(0,min(hi,b)-max(a,max(q[1] for s in spans[:2] for q in s)))/1e6) for a,b in v]
    first={}
    for r in comm:
        first.setdefault(r['kind'],dict(key=[r['group'],r['name'],r['count'],r['dtype'],r['ranks']],offset_ms=(r['start']-origin)/1e6,duration=(r['end']-r['start'])/1e6,exposed=length(spans[1],r['start'],r['end'])/1e6))
    def sync_key(r):return (r['group'],r['name'],r['count'],r['dtype'],r['ranks'])
    for stage in stages:
        a,b=stage['bounds']
        grouped=defaultdict(list)
        for r in comm:
            if a<=r['start']<b:
                grouped[r['kind'],r['group']].append(r)
        stage['anchors']=[]
        # Cap detail on high-frequency streams; those are separately accounted in step families.
        for (kind,group),seq in sorted(grouped.items()):
            if len(seq)<=128 and seq[-1]['end']<=b:
                stage['anchors'].append(dict(kind=kind,group=group,ops=[dict(at=v['start'],until=v['end'],key=sync_key(v)) for v in seq]))
    selected={}
    for idx,(l,h) in enumerate(body):
        relevant=[r for r in comm if r['start']<h and r['end']>l]
        shared={}
        exp=exposure([(max(l,a),min(h,b)) for a,b in spans[1] if b>l and a<h],[(r['name'],r['start'],r['end']) for r in relevant],[l,h],shared)[0]
        bins=[dict(families=list(names),ms=ns/1e6) for names,ns in sorted(shared.get(0,{}).items())]
        require(abs(sum(x['ms'] for x in bins)-exp['并发'])<1e-6,'unresolved concurrent membership')
        steps[idx]['shared_sets']=bins
        require(abs(sum(exp.values())-steps[idx]['parts'][1])<1e-5,'missing exposed times')
        grouped=defaultdict(list)
        for r in relevant:
            grouped[r['kind']].append(r)
            if l<=r['start'] and r['end']<=h:
                k=sync_key(r);require(k not in selected,'duplicate collective')
                selected[k]=(idx,r['kind'],r['start'],r['end'])
        steps[idx].update(comm=dict(exp),families={k:groupstats(v,spans,l,h) for k,v in grouped.items()})
        if 'start_shift' in w:steps[idx]['max_start_shift_ms']=w['start_shift'][idx]
    anchors={}
    for name,rule in plan.get('sync',{}).items():
        i=rule['stage'];l,h=stages[i]['bounds']
        ops=[r for r in comm if l<=r['start']<h and r['kind']==rule['kind'] and r['group']==rule['group']]
        anchors[name]=[dict(at=r['start'],key=sync_key(r),duration=(r['end']-r['start'])/1e6,calls=0,work_ms=0.) for r in ops]
    # One streaming kernel pass. A partially covered kernel contributes its intersection only.
    starts=[a for a,b in body]
    watch=plan.get('counters',{})
    require(all(isinstance(names,list) and names and all(name.endswith('_ratio') for name in names) for names in watch.values()),'expected list of ratio counters')
    seen={};tail=None
    for tid,k,a,b in c.execute('select f.globalTaskId,v.value,t.startNs,t.endNs from COMPUTE_TASK_INFO f join TASK t using(globalTaskId) join STRING_IDS v on v.id=f.opType'):
        if a>=hi or b<=lo or b<=a:continue
        if not tail or b>tail[0]:tail=(b,k,tid)
        if k in watch:
            i=bisect.bisect_right(starts,a)-1
            if i>=0 and steps[i]['bounds'][0]<=a and b<=steps[i]['bounds'][1]:
                require(tid not in seen,'nonunique task identifier')
                seen[tid]=(i,k,a,b)
        for ids,dst in ((bounds,stages),(starts,steps)):
            j=max(bisect.bisect_right(ids,a)-1,0)
            while j<len(dst) and ids[j]<b:
                l,h=dst[j]['bounds']
                if a<h:
                    dst[j]['op_ms'][k]+=(min(h,b)-max(a,l))/1e6
                    if a>=l:dst[j]['calls'][k]+=1
                j+=1
        for name,rule in plan.get('sync',{}).items():
            if k!=rule['op'] or a<bounds[rule['stage']]:continue
            for z in anchors[name]:
                if a<z['at']:
                    z['calls']+=1;z['work_ms']+=(min(b,z['at'])-a)/1e6;break
    extra={'idle_tail':(hi-max(q[1] for s in spans[:2] for q in s))/1e6}
    if w.get('origin'):
        extra['prefix_tasks']=prefix_tasks(c,origin,lo)
        if tail:
            extra['tail_tasks']=prefix_tasks(c,tail[0],hi)
            extra['after_kernel_ms']=(hi-tail[0])/1e6
        extra.update(origin_duration=(w['origin'][1]-origin)/1e6,through_capture=(hi-origin)/1e6)
    if tail:
        b,k,tid=tail
        extra['last_task']=k
        if w.get('origin'):extra['through_kernel']=(b-origin)/1e6
        if 'outputShapes' in {z[1] for z in c.execute('pragma table_info(COMPUTE_TASK_INFO)')}:
            shape=c.execute('select s.value from COMPUTE_TASK_INFO f join STRING_IDS s on s.id=f.outputShapes where f.globalTaskId=?',(tid,)).fetchall()
            if len(shape)==1 and shape[0][0]:extra['last_shape']=shape[0][0].strip('"')
    if watch:
        require(c.execute("select 1 from sqlite_master where name='TASK_PMU_INFO'").fetchone(),'missing PMU counters')
        # Attribute a counter using its unique task. The counter timestamp denotes sampling,
        # not the task boundary. Some exports round that timestamp just past completion.
        unique={tid for tid,n in c.execute('select globalTaskId,count(*) from TASK group by globalTaskId') if n==1}
        require(set(seen)<=unique,'ambiguous PMU link')
        pairs=set()
        names=sorted(set().union(*watch.values()))
        query='select globalTaskId,timestampNs,s.value,p.value from TASK_PMU_INFO p join STRING_IDS s on p.name=s.id where p.name in (select id from STRING_IDS where value in ('+','.join('?' for t in names)+'))'
        for tid,ts,metric,val in c.execute(query,names):
            if tid not in seen:continue
            i,k,a,b=seen[tid]
            if metric not in watch[k] or not isinstance(val,(int,float)) or not 0<=val<=1:continue
            require((tid,metric) not in pairs,'duplicate PMU samples for same task')
            pairs.add((tid,metric))
            out=steps[i].setdefault('pmu',{}).setdefault(k,{}).setdefault(metric,dict(samples=0,total=0.,active_ms=0.,time_ms=0.))
            if ts is not None:out['max_outside_ns']=max(out.get('max_outside_ns',0),ts-b,a-ts)
            out['samples']+=1;out['total']+=val
            out['active_ms']+=val*(b-a)/1e6;out['time_ms']+=(b-a)/1e6
    require(len(stages)==len(plan['stages']),'stage labels')
    if 'body' in plan:
        for idx,(a,b) in enumerate(body):
            for k in [plan['body']['first'],plan['body']['last']]:
                z=steps[idx]['families'][k]
                m=pattern['period'] if k==plan['body']['first'] else pattern['last_per_group']
                require(z['n']==m*w['steps'][idx]['units'],'non-repeat collective inside body')
    if 'cost_edges' in w:
        extra['dispatch']=correlate(c,{r[0] for r in c.execute("select name from sqlite_master where type='table'")},spans[2],list(zip(bounds,bounds[1:])))
    return dict(rank=w['rank'],timing=extra,host=controls,first=first,origin=origin,pre_ms=(lo-origin)/1e6,stages=stages,steps=steps,pattern=pattern,sync=anchors),selected
