"""Inference from observed markers and collective traces. No semantic defaults."""
from core import *
import bisect
import intervals as iv

def discover(ann,lo,hi):
    families=defaultdict(list)
    for k,a,b in ann:
        m=re.fullmatch(r'(.+?)(\d+)([^\d]*)',k)
        if m and lo<=a<b<=hi:
            families[m[1]+'#'+m[3]].append((a,b,int(m[2])))
    valid=[]
    for key,h in families.items():
        if len(h)<2 or not all(x[1]<=y[0] and y[2]==x[2]+1 for x,y in zip(h,h[1:])):continue
        valid.append(dict(marker=key,coverage=sum(b-a for a,b,_ in h)/(hi-lo),count=len(h),edges=[u for u,v,j in h]+[h[-1][1]]))
    valid.sort(key=lambda z:(-z['coverage'],z['marker']))
    if not valid or valid[0]['coverage']<.25 or any(x['edges']!=valid[0]['edges'] and x['coverage']>=.9*valid[0]['coverage'] for x in valid[1:]):
        return None,valid[:4]
    return valid[0]['edges'],valid[:4]

def signatures(parts,edges):
    # Keep execution roles neutral. Group recurring operations by discretized workload, not elapsed time.
    tags={};keys=[]
    for p in parts:
        lo,hi=p['bounds']
        if lo<edges[0] or hi>edges[-1]:
            keys.append('prefix' if hi<=edges[0] else 'suffix');continue
        calls=p['calls']
        top=sorted(p['op_ms'],key=lambda k:(-p['op_ms'][k],k))[:3]
        key=tuple(sorted((k,int(math.log2(max(calls.get(k,0),1)))) for k in top))
        keys.append(tags.setdefault(key,'pattern-'+str(len(tags)+1)))
    return keys

def counters(c,aux,parts,tables):
    if 'COMMUNICATION_OP' not in tables:return [],None
    cols=list(c.execute('select * from HOST_INFO')) if 'HOST_INFO' in tables else []
    host=hashlib.sha256(repr(cols).encode()).hexdigest() if len(cols)==1 and any(str(x or '').strip() not in ('','0','unknown') for x in cols[0]) else None
    seq=iv.collect(c,aux)
    edges=[p['bounds'][0] for p in parts]+[parts[-1]['bounds'][1]]
    matches=[]
    for p in parts:p['timers']={}
    for r in seq:
        a,b=r['start'],r['end'];i=bisect.bisect_right(edges,a)-1
        if not 0<=i<len(parts) or b>edges[i+1]:continue
        k=r['kind'];dest=parts[i]['timers'].setdefault(k,Counter())
        dest['complete']+=1
        duration=(b-a)/1e6
        if r.get('wait') is not None and all(math.isfinite(r[x]) and r[x]>=0 for x in ('wait','transit')) and r['wait']+r['transit']<=duration+.001:
            dest['timed']+=1;dest['elapsed']+=duration
            dest['wait']+=r['wait'];dest['transit']+=r['transit']
            dest['residual']+=duration-r['wait']-r['transit']
            if r['traffic']:
                dest['traffic_samples']+=1;dest['traffic_mb']+=sum(r['traffic'].values())
            if r['sync_ms'] is not None:dest['sync_samples']+=1;dest['sync']+=r['sync_ms']
        matches.append((i,k,r['group'],r['name'],r['count'],r['dtype'],r['ranks'],a,b,r.get('wait')))
    return matches,host

def peers(series,clock):
    shared=bool(clock) and len(series)>1 and len({r['host_hash'] for r in series})==1 and series[0]['host_hash'] is not None
    maps=defaultdict(list)
    for r in series:
        rows=r.pop('_events')
        if not shared:continue
        for i,k,g,name,size,dtype,n,a,b,w in rows:
            if n==len(series):maps[(i,k,g,name,size,dtype,n)].append((r['rank'],a,b,w))
    accepted=0;conflict=0
    byrank={r['rank']:r for r in series}
    for (i,k,*_),rows in maps.items():
        if len(rows)!=len(series) or len(set(x[0] for x in rows))!=len(series):continue
        if len({r['parts'][i]['label'] for r in series})!=1:continue
        last=max(u for rank,u,v,w in rows)
        if last>=min(v for rank,u,v,w in rows):conflict+=1;continue
        spread=(last-min(u for rank,u,v,w in rows))/1e6
        accepted+=1
        for rank,u,v,w in rows:
            z=byrank[rank]['parts'][i]['timers'][k]
            z['aligned']+=1;z['start_range']+=spread
            z['lead']+=(last-u)/1e6
            if w is not None:
                z['aligned_samples']+=1
                z['aligned_wait']+=w
                z['lead_timed']+=(last-u)/1e6
                z['lead_wait_min']+=min(w,(last-u)/1e6)
    return dict(clock_basis=clock,eligible=shared,matched=accepted,nonoverlap=conflict)

def timers(rows,k,denom):
    total=Counter()
    for r in rows:total.update(r.get('timers',{}).get(k,{}))
    n=sum(r['families'].get(k,{}).get('n',0) for r in rows)
    out={key:v/denom for key,v in sorted(total.items())}
    out['matched_ratio']=total['timed']/n if n else 0
    out['peer_ratio']=total['aligned']/n if n else 0
    if total['timed']:
        guard(abs(total['elapsed']-total['wait']-total['transit']-total['residual'])<.001,'timer accounting')
        out['wait_fraction']=total['wait']/total['elapsed']
    return out

def stages(d,seq,records):
    """Report temporal blocks separately from per-path grouping."""
    meta=[r.get('phases',{}) for r in records]
    n=len(d['sequence'])
    confirmed=all(v.get('confirmed') for v in meta)
    ann=all(r.get('checked')==n-2 and n>2 for r in records)
    result=dict(methods=sorted({r.get('method','unverified') for r in meta}),independent_agreement=confirmed,
                marker_candidates=meta[0].get('independent',[]),roles=[m.get('structural') for m in meta])
    if ann:
        result.update(core=list(range(1,n-1)),prefix=[0],suffix=[n-1])
    elif all(m.get('method')=='inferred' for m in meta):
        result.update(core=[i for i,k in enumerate(d['sequence']) if k.startswith('pattern-')],prefix=[i for i,k in enumerate(d['sequence']) if k=='prefix'],suffix=[i for i,k in enumerate(d['sequence']) if k=='suffix'])
    else:
        result.update(core=list(range(n)),prefix=[],suffix=[])
    spans=[]
    for i,lab in enumerate(d['sequence']):
        # Path prefixes only from explicit, validated capture labels.
        tag=lab.partition('/')[0] if ann else lab
        if i and i in result['core'] and i-1 in result['core'] and tag==spans[-1]['tag']:spans[-1]['indices'].append(i)
        else:spans.append(dict(tag=tag,indices=[i]))
    result['runs']=spans
    return result

def splits(d,seq,view):
    out=[]
    for j,phase in enumerate(d['steps']):
        samples=[s[j] for s in seq]
        choices={}
        for op in sorted(phase['op_ms']):
            counts=[x['calls'].get(op,0) for x in samples]
            if not 1<len(set(counts))<len(samples):continue
            ts=[x['op_ms'].get(op,0) for x in samples]
            key=tuple(tuple(i for i,v in enumerate(counts) if v==q) for q in sorted(set(counts)))
            if key not in choices or choices[key][0]<max(ts)-min(ts):
                choices[key]=(max(ts)-min(ts),op)
        if not choices:continue
        key=max(choices,key=lambda x:choices[x][0]);score,op=choices[key]
        rows=[]
        for group in key:
            z=view([[samples[i]] for i in group])
            rows.append(dict(ranks=[d['ranks'][i] for i in group],calls=z['calls'].get(op,0),op_ms=z['op_ms'].get(op,0),
                             compute=z['compute'],exposed=z['exposed'],idle=z['idle'],ms=z['ms'],comm=z['comm'],timers=z['timers']))
        out.append(dict(index=j,label=phase['label'],op=op,spread_ms=score,groups=rows))
    return sorted(out,key=lambda x:-x['spread_ms'])

def diagnose(a):
    data,fp=load(a.book,'observation')
    for key,d in data['cases'].items():
        print(key,'stage evidence:',d['phase_map']['methods'],'independent agreement:',d['phase_map']['independent_agreement'])
        print('Clock:',d['peers'])
        print('Segments:',[(k,v['indices'],round(v['ms'],2)) for k,v in d['segments'].items()])
        print('Load candidates:',[(x['index'],x['op'],round(x['spread_ms'],2),[g['ranks'] for g in x['groups']]) for x in d['role_candidates'][:4]])
        for i,p in enumerate(d['paths']):
            print(i,p['label'],'indices',p['indices'],'share',round(p['share'],4),'comm %',round(100*p['exposed_ratio'],2))
            for k,t in sorted(p['timers'].items(),key=lambda x:-p['comm'].get(x[0],0))[:a.top]:
                print(' ',k,'exposed',round(p['comm'].get(k,0),2),{f:round(t[f],3) for f in ('matched_ratio','wait','transit','peer_ratio','lead','traffic_mb') if f in t})

def matched_views(seq,d,view):
    """Compare paths at the same observed collective request sequence; no correction to measured durations."""
    result={}
    for fam in d['whole']['families']:
        variants=defaultdict(lambda:defaultdict(list))
        for j in d['phase_map']['core']:
            rows=[rank[j]['families'].get(fam) for rank in seq]
            if not all(r and not r['clipped_calls'] for r in rows):continue
            sig=tuple(r['payload'] for r in rows)
            variants[sig][d['sequence'][j]].append(j)
        groups=[]
        for labels in variants.values():
            if len(labels)<2:continue
            subset=[]
            for lab,js in labels.items():
                z=view([[rank[j]] for rank in seq for j in js])
                t=z['timers'][fam];f=z['families'][fam]
                subset.append(dict(path=lab,indices=js,samples=len(js),calls=f['calls'],wall=f['wall'],covered=f['covered'],
                                   exposure=z['comm'].get(fam,0),timers=t,step_ms=z['ms']))
            groups.append(subset)
        if groups:result[fam]=groups
    return result

def check_text(draw):
    for kind,x,*_ in draw:
        s=encode(x) if kind!='plot' else x['caption']
        guard(not re.search(r'\{[^{}"]+/[^{}"]*\}',s),'unresolved evidence placeholder in '+kind)
        guard(not re.search(r'第\s*0\s*步',s),'present step ordinals starting at one')
        if kind=='finding':
            guard(not re.search(r'优先优化|应优先|建议优化|优化优先级|第一优先级',s),'report evidence and impact, not optimization priority')
