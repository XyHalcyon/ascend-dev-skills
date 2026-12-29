"""Trace observations. Classify only when marker, runtime and shape evidence agree."""
from pathlib import Path
import re, json, csv, sqlite3, bisect, contextlib, statistics, itertools, os, shutil
from collections import Counter,defaultdict
from integrity import require
from intake import read,write
from profile_data import ns
from scope import sha

def exposure(parts,collectives,edges):
    """Partition exposed intervals exactly, never double count concurrent collectives."""
    points=defaultdict(Counter)
    for kind,a,b in collectives:
        key=re.sub(r'^(?:hcom|hccl)_','',kind.lower()).split('_')[0]
        points[int(a)][key]+=1;points[int(b)][key]-=1
    for a,b in parts:
        points[a]['*']+=1;points[b]['*']-=1
    for a in edges:points[a]
    active=Counter();out=defaultdict(Counter);last=None
    for t in sorted(points):
        if last is not None and active['*']:
            k=bisect.bisect_right(edges,last)-1
            ops=[v for v in active if v!='*' and active[v]]
            out[k][ops[0] if len(ops)==1 else '并发' if ops else '未匹配']+=(t-last)/1e6
        active.update(points[t]);last=t
    return out

def classify(counts,cache,depth,cut,short=None):
    # Find the unique MAIN shape per branch. Auxiliary attention may persist in cache or sparse steps.
    require(depth and cache is not None and 0<=cut<=len(counts),'missing execution evidence')
    require(all(0<=i<len(counts) for i in cache),'cache index mismatch')
    result=[]
    for sparse,indices in [(False,range(cut)),(True,range(cut,len(counts)))]:
        if not indices:continue
        matches=[]
        for key in set().union(*(set(c) for c in counts)):
            if bool(re.search('sparse',key[0],re.I))!=sparse:continue
            if all(counts[i].get(key,0)==(short if i in cache else depth) for i in indices):
                matches.append(key)
        require(len(matches)==1,'ambiguous attention signature, check shapes, mask, cutoff and layer count')
        for i in indices:result.append((('稀疏' if sparse else '稠密')+('缓存步' if i in cache else '完整步'),matches[0]))
    return result

def labels(markers):
    """Explicitly instrumented phase paths also work for non-iterative and heterogeneous workers."""
    return [re.sub(r'[:/#_]\d+$','',s).split('perf/guard/')[-1] for s in markers]

def rank_info(db,rank,policy):
    with contextlib.closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as con:
        marks=[(k,int(a),int(b)) for k,a,b in con.execute('SELECT value,startNs,endNs FROM PYTORCH_API JOIN STRING_IDS ON name=id WHERE endNs>startNs ORDER BY startNs') if re.fullmatch(policy.get('marker',r'(?:verify_\w+_step_\d+|perf/guard/.+)'),k)]
        require(marks and all(b<=c for (_,a,b),(_,c,d) in zip(marks,marks[1:])),'missing or overlapping step markers')
        parts=[[],[],[]]
        for f,a,b in con.execute('SELECT type,startNs,endNs FROM OVERLAP_ANALYSIS WHERE type in (0,2,3) AND endNs>startNs ORDER BY startNs'):
            parts[[0,2,3].index(f)].append((int(a),int(b)))
        comm=con.execute('SELECT value,startNs,endNs FROM COMMUNICATION_OP JOIN STRING_IDS ON opName=id WHERE endNs>startNs ORDER BY startNs').fetchall()
    edges=[a for _,a,b in marks]+[marks[-1][2]]
    lo=min(v[0][0] for v in parts if v);hi=max(v[-1][1] for v in parts if v)
    require(lo<edges[0]<edges[-1]<hi,'partial capture at input/output boundary')
    totals=defaultdict(lambda:[0,0,0])
    for j,intervals in enumerate(parts):
        for a,b in intervals:
            while a<b:
                i=bisect.bisect_right(edges,a)
                end=min(b,edges[i]) if i<len(edges) else b
                totals[i-1][j]+=end-a;a=end
    full=[lo]+edges+[hi]
    for i,(a,b) in enumerate(zip(full,full[1:])):
        require(abs(sum(totals[i-1])-b+a)<2000,'incomplete or overlapping device intervals')
    hist=exposure(parts[1],comm,edges)
    named={v['type'] for v in policy.get('signatures',{}).values()}
    details=[Counter() for _ in marks];types=[Counter() for _ in marks]
    times=defaultdict(Counter);shapes=Counter();ops=Counter()
    with db.with_name('kernel_details.csv').open(encoding='utf-8-sig') as f:
        rows=csv.DictReader(f)
        unit=next(u for u in ['us','ns','ms'] if f'Start Time({u})' in rows.fieldnames)
        scale={'us':1000,'ns':1,'ms':1000000}[unit]
        for r in rows:
            t=r['Type'];a=ns(r[f'Start Time({unit})'],scale);n=ns(r[f'Duration({unit})'],scale)
            i=bisect.bisect_right(edges,a)-1
            shape=r.get('Input Shapes','')
            if not re.match('hcom|hccl',t,re.I) and 'HCCL' not in r.get('Task Type',''):
                times[i][t]+=n/1e6;shapes[t,shape,r.get('Input Data Types','')]+=n/1e6
                ops[t]+=n/1e6
            if 0<=i<len(marks) and a+n<=edges[i+1]:
                types[i][t]+=1
                if (t in named if named else re.search(policy.get('attention','attention|attn'),t,re.I)):details[i][t,shape]+=1
    if policy.get('auto'):
        from path_evidence import infer_steps
        require([int(q[0].split('_')[-1]) for q in marks]==list(range(len(marks))),'invalid step IDs')
        paths=infer_steps(details,policy)
    elif policy.get('depth') and policy.get('cut') is not None:
        paths=classify(details,policy['cache'],policy['depth'],policy['cut'],policy.get('short'))
    else:paths=[(s,None) for s in labels([v[0] for v in marks])]
    events=[];facts=[];windows=defaultdict(list);phases=[[policy['input'],lo,edges[0]]]
    for i,(tag,key) in enumerate(paths):
        name=f'第{i+1}步';a,b=edges[i:i+2];windows[tag].append(name);phases.append([name,a,b])
        n=details[i][key] if key else None
        collect={k:v for k,v in types[i].items() if re.search('^hcom|^hccl',k,re.I)}
        ev=dict(rank=rank,path=tag,instance=i+1,complete=True,start_ns=a,end_ns=b)
        events.append(ev)
        require(abs(sum(hist[i].values())-totals[i][1]/1e6)<.002,'communication split mismatch')
        facts.append(dict(rank=rank,step=i+1,path=tag,main=key,calls=n,collectives=collect,comm_ms=hist[i],parts_ms=[u/1e6 for u in totals[i]],ops=times[i]))
    phases.append([policy['output'],edges[-1],hi])
    return dict(phases=phases,paths=windows,parts=parts),facts,events,ops,shapes,times[-1]+times[len(marks)]

def capture(files,dest,policy,scenario,version):
    dest.mkdir();events=[];facts=[];ops=Counter();shapes=Counter();fixed=Counter()
    with (dest/'windows.json').open('w') as stream:
        stream.write('[')
        for j,(rank,db) in enumerate(sorted(files.items())):
            w,f,e,o,h,x=rank_info(db,rank,policy)
            if j:require(w['paths']==paths,'rank paths differ');stream.write(',')
            paths=w['paths']
            json.dump(w,stream,ensure_ascii=False,separators=(',',':'))
            events.extend(e);facts.extend(f);ops.update(o);shapes.update(h);fixed.update(x)
            folder=dest/('rank_'+str(rank));folder.mkdir()
            for k in ['kernel_details.csv','communication.json','step_trace_time.csv',db.name]:
                p=db.parent/k
                if p.exists():
                    try:os.link(p,folder/k)
                    except OSError:shutil.copyfile(p,folder/k)
            print(scenario,rank,len(f),'steps',flush=True)
        stream.write(']')
    n=len(files);steps=len(f)
    require(steps==policy.get('steps',steps),'truncated capture')
    require(set(policy.get('required',[]))<=set(paths),'incomplete execution branch coverage')
    rules={}
    for k in paths:
        a=[q for q in facts if q['path']==k]
        require(len({q['calls'] for q in a})==1,'main count mismatch')
        counts={t:v for t,v in a[0]['collectives'].items() if all(q['collectives'].get(t)==v for q in a)}
        rules[k]=dict(counts=counts)
    for t in set.intersection(*(set(q['collectives']) for q in facts)):
        if 'alltoall' in t.lower() and all(q['calls'] for q in facts):
            require(len({q['collectives'][t]/q['calls'] for q in facts})==1,'exchange and layer counts diverge; verify process groups')
    write(dest/'capture.json',dict(cards=n,scenario=scenario,scope=policy.get('scope',scenario)+f' {steps} 步',version=version,steps=steps,requested_paths=list(paths),events=events))
    write(dest/'step-evidence.json',facts)
    return dict(rules=rules,steps=steps,counts={k:len(v) for k,v in paths.items()},fixed=dict(fixed),hot=[dict(op=t,shape=s,dtype=d,ms=v/n) for (t,s,d),v in shapes.most_common(15)],facts=facts)
