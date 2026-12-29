"""Evidence transformations. Group selectors and interpretations are supplied by the investigator."""
from core import *
import csv, itertools, design, evidence as views, depth, accounting
def observations(path):
    x,fp=load(path,'trial')
    return x['rows'],fp
def paired(a):
    import openpyxl
    sets=[];sources={};labels=[];checks=[];targets=[];invariants=[]
    for f in a.files:
        if f.suffix.lower()=='.csv':
            it=iter(list(csv.reader(f.open(encoding='utf-8-sig'))))
        else:
            w=openpyxl.load_workbook(f,read_only=True,data_only=True)
            it=iter(w[a.sheet].values if a.sheet else w.active.values)
        head=list(next(it));data={};thresholds={};attrs={}
        guard(all(head.count(f)==1 for f in a.inspect),'check audit columns')
        guard(all(head.count(col)==1 and metric in a.metric for metric,col in a.target),'ambiguous or absent target')
        guard(len(set(head))==len(head) or all(head.count(f)==1 for f in [a.key,*a.group,*a.metric]),'ambiguous column')
        guard(set(a.metric)<=set(dict(a.unit)),'declare all metric units')
        scanned=skipped=missing=0
        for r in it:
            row=dict(zip(head,r))
            scanned+=1
            if a.filter and str(row[a.filter[0]])!=a.filter[1]:
                skipped+=1
                continue
            if row[a.key] is None or not str(row[a.key]).strip():
                missing+=1
                continue
            k=str(row[a.key]).split(a.trim)[0] if a.trim else str(row[a.key])
            guard(k.strip(),'empty normalized key')
            identity=(k,*(str(row[g]) for g in a.group))
            guard(identity not in data,'duplicate observation')
            data[identity]=[float(row[t]) for t in a.metric]
            guard(all(math.isfinite(u) for u in data[identity]),'invalid service observation')
            attrs[identity]={f:None if row[f] is None else str(row[f]) for f in a.inspect}
            thresholds[identity]={}
            for _,col in a.target:
                try:v=float(row[col])
                except (TypeError,ValueError):v=None
                thresholds[identity][col]=v if v is not None and math.isfinite(v) and v>0 else None
        targets.append(thresholds);invariants.append(attrs)
        guard(data and (not sets or set(data)==set(sets[0])),'unpaired inputs')
        checks.append(dict(scanned=scanned,excluded=skipped,empty_key=missing,unique=len(data),
                     repeated=scanned-skipped-missing-len(data),key_digest=hashlib.sha256(encode(sorted(data)).encode()).hexdigest()))
        sources[str(len(sets))+'-'+f.name]=digest(f)
        labels.append(f.name);sets.append(data)
    def compare(span):
        result={}
        for j,v in enumerate(a.metric):
            groups=[[z[k][j] for k in span] for z in sets]
            result[v]=dict(values=[agg(g) for g in groups])
            for metric,col in a.target:
                if metric!=v:continue
                levels=[[t[i][col] for i in span] for t in targets]
                eligible=[[x<=y for x,y in zip(g,lim) if y is not None] for g,lim in zip(groups,levels)]
                bind(result[v].setdefault('targets',{}),col,dict(passed=list(map(sum,eligible)),eligible=list(map(len,eligible)),
                   identical=all(L==levels[0] for L in levels),excluded=[len(span)-len(s) for s in eligible]))
            if len(groups)==2:
                x,y=groups;g=sum(x)
                result[v].update(delta=agg(b-a for a,b in zip(x,y)),lower=sum(a>b for a,b in zip(x,y)),reduction=1-sum(y)/g if g else None)
        return result
    ids=sorted(sets[0])
    groups={k:{v:compare([i for i in ids if i[j+1]==v]) for v in sorted(set(i[j+1] for i in ids))} for j,k in enumerate(a.group)}
    identity=dict(fields=[a.key]+a.group,trim=a.trim,matched=len(ids),checks=checks,unpaired=len(set.union(*(set(f) for f in sets)))-len(ids))
    identity['inspection']={}
    for f in a.inspect:
        vals=[[s[i][f] for s in invariants] for i in ids]
        identity['inspection'][f]=dict(equal=sum(None not in seq and len(set(seq))==1 for seq in vals),
            missing=sum(None in seq for seq in vals),distinct=[len(set(v)) for v in zip(*vals)],
            disagreements=[i for i,seq in enumerate(vals) if len(set(seq))>1])
    freeze(a.out,'service',dict(labels=labels,identity=identity,metrics=a.metric,units=dict(a.unit),groups=groups,overall=compare(ids),target_values=[[z[i] for z in targets] for i in ids] if a.target else [],samples=[[list(t),*[s[t] for s in sets]] for t in ids]),sources)
def clip(v):
    return {k:x for k,x in v.items() if k in ('first','last','seconds','n','labels','by_label')}
def runs(a):
    sources={};by={}
    for var,d in a.use:
        obj,fp=observations(d);bind(sources,var,fp)
        for k,rows in obj.items():
            group=str(Path(k).parent)
            by.setdefault(group,{}).setdefault(var,[]).append((k,rows))
    cases=[]
    for g,records in sorted(by.items()):
        single=lambda v:records[v][0][1]
        guard(len(records['paths'])==len(records['requests'])==1,'ambiguous request set')
        for path in single('paths'):
            idx=str(path['request'])
            req,=[r for r in single('requests') if str(r[a.index])==idx]
            if a.count:guard(int(req[a.count])==len(path['order']),'incomplete path')
            events=[(n,d) for n,d in records['spans'] if Path(n).name.startswith(idx+'.')]
            guard(len(events)==path['ranks'],'rank count mismatch')
            lead,=[d for n,d in events if n.endswith(a.leader)]
            row=dict(source=g,request=req,path=path,events=lead['events'],metrics={},switches={})
            for key,lhs,rhs in a.bridge:
                u,v=lead['events'][lhs],lead['events'][rhs]
                guard(v['last']>=u['first'],'reversed event window')
                bind(row.setdefault('bridges',{}),key,dict(start_to_end_s=v['last']-u['first'],gap_s=v['first']-u['last'],
                     from_first_s=u['first'],to_end_s=v['last'],labels=[lhs,rhs]))
            for key,ev,label in a.readout:
                val=[d['events'][ev]['by_label'][label] if label!='*' else d['events'][ev]['seconds'] for n,d in events]
                row['metrics'][key]=agg(val)
            for key,ev in a.switch:
                vals=[tuple(d['events'][ev]['labels']) if ev in d['events'] else () for n,d in events]
                row['switches'][key]=[list(v) for v in sorted(set(vals))]
            for key,ev in a.presence:
                bind(row['switches'],key,[[str(level)] for level in sorted(set(ev in d['events'] for n,d in events))])
            for n,d in records.get('extra',[]):
                if Path(n).name.startswith(idx+'.') and d:
                    guard('extra_offset' not in row,'ambiguous output records for one request; select a single output stream')
                    row['extra_offset']=(d['base_ns']-lead['base_ns'])/1e9
                    row['extra_span']=max(r['last'] for r in d['events'].values())
                    row['output_end_s']=row['extra_offset']+row['extra_span']
            row['uid']=design.identify(row)
            row['path_unit_field']=path.get('duration_field')
            row['controls']=design.controls(req,a.control,a.outcome)
            guard(len({n for n,_ in events})==path['ranks'],'duplicate span')
            if not all(d.get('rank') is None for n,d in events):
                guard(sorted(d['rank'] for n,d in events)==path['rank_ids'] and lead['rank']==path['leader'],'rank set or leader mismatch')
            cases.append(row)
    guard(cases and len({c['uid'] for c in cases})==len(cases),'empty/duplicate cases')
    freeze(a.out,'runs',dict(cases=cases,screen=design.screen(cases),selectors=dict(bridge=a.bridge,presence=a.presence,control=a.control,outcome=a.outcome,readout=a.readout,switch=a.switch,leader=a.leader)),sources)
def contrast(x,y,field,quality,factor):
    guard(design.eligible(x,y)==factor,'factor mismatch')
    guard(quality in x['request'] and quality in y['request'],'missing output check field')
    dx=x['metrics'][field]['median'];dy=y['metrics'][field]['median']
    signature=x['request'].get(quality)
    ok=bool(signature and signature==y['request'].get(quality))
    levels=[u['switches'][factor] for u in (x,y)]
    local={m:{k:x['metrics'][m][k]-y['metrics'][m][k] for k in ('lo','median','hi','avg') if k in x['metrics'][m] and k in y['metrics'][m]} for m in sorted(x['metrics'].keys()&y['metrics'].keys())}
    scalar={m:x['request'][m]-y['request'][m] for m in sorted(x['request'].keys()&y['request'].keys()) if m not in x['controls'] and all(type(c['request'][m]) in (float,int) for c in (x,y))}
    return dict(pair=[x['uid'],y['uid']],controls=x['controls'],scope='observed factors only',base=dx,variant=dy,delta=dx-dy,relative=1-dy/dx if dx else None,factor=factor,identity=ok,quality='byte_equal' if ok else 'unverified',grade='local',replicates=1,levels=levels,local_difference=local,response_difference=scalar)
def mean(lst):return st.fmean(lst)
def merged(rows):
    return {k:mean(d.get(k,0.) for d in rows) for k in set().union(*rows)}
def sumops(rows):
    z=Counter()
    for r in rows:z.update(r)
    return z
def rank(ops):
    s=sum(ops.values())
    return [dict(op=k,ms=v,share=v/s) for k,v in sorted(ops.items(),key=lambda p:(-p[1],p[0])) if v>1e-7]
def slice_stats(xs):
    comp,comm,idle=map(mean,zip(*(t['parts'] for t in xs)))
    result=dict(compute=comp,exposed=comm,idle=idle,ms=comp+comm+idle,op=merged([r['op_ms'] for r in xs]),participants=len(xs))
    if 'families' in xs[0]:
        variants=defaultdict(list)
        for sample in xs:
            for op,shape,n in sample.get('by_shape',[]):variants[op,shape].append(n)
        result['by_shape']={}
        for (op,shape),seq in sorted(variants.items(),key=lambda x:(-sum(x[1]),x[0])):
            result['by_shape'].setdefault(op,[]).append(dict(shape=shape,counts=agg(seq+[0]*(len(xs)-len(seq)))))
        result['comm']=merged([r['comm'] for r in xs])
        guard(abs(sum(result['comm'].values())-comm)<1e-5,'communication mismatch')
        subs={}
        for k in set.intersection(*(set(t['families']) for t in xs)):
            sets=[t['families'][k] for t in xs]
            subs[k]={z:mean(r[z] for r in sets) for z in set.intersection(*(set(r) for r in sets)) if all(isinstance(r[z],(int,float)) for r in sets)}
            # A rate for a time budget is a ratio of sums, not a mean of rates.
            if all('wall' in t and 'exposed' in t for t in sets):
                durations=[]
                for t in sets:
                    wall,exp=t['wall'],t['exposed']
                    guard(wall>=0 and -1e-8<=exp<=wall+1e-8,'invalid exposed interval')
                    if wall>0:
                        durations.append(1-exp/wall)
                z=subs[k]
                z['covered_unweighted']=mean(durations) if durations else None
                z['covered']=1-z['exposed']/z['wall'] if z['wall'] else None
                z['covered_samples']=len(durations)
            if all('payload' in v for v in sets):
                subs[k]['payloads']=sorted(set(v['payload'] for v in sets))
                subs[k]['messages']=sorted(set(encode({u:z for u,z in v.items() if u.startswith('MB_')}) for v in sets))
        result['family']=subs
        if all('shared_sets' in t for t in xs):
            bins=merged([{tuple(b['families']):b['ms'] for b in t['shared_sets']} for t in xs])
            shared=result['comm'].get('并发',0.)
            guard(abs(math.fsum(bins.values())-shared)<1e-6,'shared membership does not close')
            result['shared_sets']=[dict(families=list(k),ms=bins[k]) for k in sorted(bins)]
            for name,t in subs.items():
                if 'exposed' in t:
                    z=math.fsum(v for k,v in bins.items() if name in k)
                    guard(abs(z+result['comm'].get(name,0.)-t['exposed'])<1e-5,'family partition does not close')
                    t['shared_ms']=z
        if all('max_start_shift_ms' in t for t in xs):
            result['origin_sensitivity_ms']=agg(t['max_start_shift_ms'] for t in xs)
            result['shortest_span_ms']=result['ms']-result['origin_sensitivity_ms']['avg']
        result['body_calls']=merged([r['calls'] for r in xs])
        result['call']=merged([r['count'] for r in xs])
        pmu={}
        for op in set.intersection(*(set(t.get('pmu',{})) for t in xs)):
            maps=[t['pmu'][op] for t in xs]
            pmu[op]={k:sum(z[k]['total'] for z in maps)/sum(z[k]['samples'] for z in maps) for k in set.intersection(*(set(t) for t in maps))}
        result['pmu']=pmu
    return result
def device(data):
    ranks=data['ranks'];r=ranks[0];m=len(ranks)
    spans=[slice_stats(list(group)) for group in zip(*(v['stages'] for v in ranks))]
    parts=[slice_stats(list(group)) for group in zip(*(v['steps'] for v in ranks))]
    total=sum(s['ms'] for s in spans)
    sums=[sumops(u['op_ms'] for u in t['stages']) for t in ranks]
    evidence=dict(query=data.get("query"),aligned=data["aligned"],stages=spans,labels=r['labels'],window=total,iterations=parts,count=m,ranked=rank(merged(sums)),groups={},barriers={},ranks=ranks)
    guard(abs(total-mean((x['stages'][-1]['bounds'][1]-x['stages'][0]['bounds'][0])/1e6 for x in ranks))<1e-4,'stage closure')
    sampled=[r['clock_samples'] for r in ranks if r.get('clock_samples')]
    if sampled:evidence['frequencies']=dict(minimum=min(t['lo'] for t in sampled),maximum=max(t['hi'] for t in sampled),
            participants=len(sampled),observations=sum(t['n'] for t in sampled))
    if data.get('query',{}).get('concurrent'):
        import association
        evidence['coactivity']=association.summarize(ranks)
    for j,stage in enumerate(spans):
        dispatch=[x['timing'].get('dispatch') for x in ranks]
        if all(dispatch):
            delay=merged([z[j] for z in dispatch]);stage['dispatch']=delay
            if stage['idle']:stage['submitted']=delay['returned']/stage['idle']
        vals=[t['sync'].get(str(j),[]) for t in ranks]
        if all(vals) and data['aligned']:
            n=len(vals[0]);groups=defaultdict(list)
            for i,seq in enumerate(vals):groups[sum(x['calls'] for x in seq)].append(i)
            split=[]
            for calls,ids in sorted(groups.items(),reverse=True):
                split.append(dict(ids=ids,calls=calls,ms=mean(sum(v['work_ms'] for v in vals[i]) for i in ids),start=[mean(vals[i][k]['arrival_ms'] for i in ids) for k in range(n)],wait=mean(sum(v['duration'] for v in vals[i]) for i in ids)))
            ideal=sum(max(t[k]['arrival_ms'] for t in vals)-mean(t[k]['arrival_ms'] for t in vals) for k in range(n))
            shift=depth.regroup(split,vals)
            for g in split:
                g['ids']=[ranks[i]['rank'] for i in g['ids']]
                g['ms_per_call']=g['ms']/g['calls'] if g['calls'] else None
                g['ms_per_sync']=g['wait']/n
            evidence['barriers'][str(j)]=dict(groups=split,ideal_ms=ideal,n=n,**shift)
    if data['aligned']:evidence['opening']=depth.opening(ranks)
    evidence['accounting']=accounting.partition(spans)
    evidence['host_keys']=sorted({r['host_id_digest'] for r in ranks if r.get('host_id_digest')})
    evidence['host_keys_complete']=all('host_id_digest' in r for r in ranks)
    return views.profile(evidence)
def reweight(dev,paths,labels,prefix=None):
    rs=dev['ranks'];target=paths['order']
    guard(sorted(r['rank'] for r in rs)==paths.get('rank_ids'),'different participants')
    guard(len(labels)==len(dev['iterations']) and set(target)<=set(labels) and len(rs)==paths['ranks'],'incompatible path mix')
    valid=[j for j in range(min(len(labels),len(target))+1)
           if labels[:j]==target[:j] and set(target[j:])<=set(labels[j:])]
    fixed=max(valid) if prefix is None else prefix
    guard(fixed in valid,'insufficient samples outside prefix')
    support={}
    for label,n in Counter(target[fixed:]).items():
        measured=[i for i,t in enumerate(labels) if i>=fixed and label==t]
        unit_ms=[mean(sum(r['steps'][i]['work'].values()) for r in rs) for i in measured]
        support[label]=dict(events=n,observed=len(measured),ms=agg(unit_ms),
                            spread_on_total_ms=n*(max(unit_ms)-min(unit_ms)),singleton=len(measured)==1)
    dev['mix_support']=dict(prefix=fixed,valid_prefixes=valid,branches=support,conditional=True)
    breakdown=[];batch=[]
    for r in rs:
        ops=sumops(t['op_ms'] for t in r['stages'])
        steps=[t['work'] for t in r['steps']]
        ops.subtract(sumops(steps[fixed:]))
        pieces={'fixed':dict(ops)}
        guard(min(ops.values())>=-1e-5,'overlap outside recorded interval')
        for name,n in Counter(target[fixed:]).items():
            group=[e for l,e in zip(labels[fixed:],steps[fixed:]) if l==name]
            guard(group,'no steady observation')
            pieces['path:'+name]=merged(group)
            ops.update({k:v*n for k,v in pieces['path:'+name].items()})
        breakdown.append(pieces)
        batch.append(ops)
    terms={k:merged([row[k] for row in breakdown]) for k in breakdown[0]}
    dev['weight_terms']=dict(fixed_steps=fixed,counts=dict(Counter(target[fixed:])),terms=terms)
    if all('signature_counts' in step for r in rs for step in r['steps']):
        dev['shape_projection']=accounting.recount(rs,labels,target,fixed)
        candidates=accounting.sensitivity(rs,labels,target,fixed,dev['shape_projection'])
        adjusted=Counter(merged(batch))
        for u in candidates:adjusted[u['signature'][0]]+=u['change_ms']
        dev['edge_test']=dict(exceptions=candidates,conditional=True,
            signed_ms=sum(x['change_ms'] for x in candidates),absolute_ms=sum(abs(x['change_ms']) for x in candidates),
            alternate=rank(adjusted) if candidates and min(adjusted.values(),default=0)>=-1e-7 else [])
    dev['scope_test']=accounting.scope_rows(dev,paths,labels)
    return rank(merged(batch))
def store(a):
    import contract
    entries={};refs={};index={}
    for name,path in a.use:
        obj,fp=contract.packet(path);bind(refs,name,fp)
        k=obj['kind'];blob=obj['data']
        index[name]=dict(kind=k,**obj.get('meta',dict(ids={},producer='unspecified')))
        guard(k!='ledger','nested ledger bypasses coverage; pool original observation directories')
        bind(entries,name,device(blob) if k=='device' else blob)
    for obj,tag,ix in a.period:
        d=entries[obj];ids=[int(z)-1 for z in ix.split(',')]
        guard(min(ids)>=0 and max(ids)<len(d['iterations']) and len(ids)==len(set(ids)),'invalid group')
        bind(d['groups'],tag,slice_stats([r['steps'][i] for i in ids for r in d['ranks']]))
    for key,objs in a.repeat:
        ids=objs.split(',')
        guard(len(set(refs[t] for t in ids))==len(ids),'duplicate repeat')
        bind(entries,key,depth.repeat([(t,entries[t]) for t in ids]))
    for name,before,after in a.delta:
        from review import find
        bind(entries,name,dict(relation='within' if before.split('/')[0]==after.split('/')[0] else 'between',before=before,after=after,**views.delta(find(entries,before),find(entries,after))))
    prefixes=dict(a.prefix)
    guard(len(prefixes)==len(a.prefix) and set(prefixes)<={v[0] for v in a.mix},'unused/duplicated prefix')
    for obj,run,case,order in a.mix:
        d=entries[obj];r=design.get(entries[run]['cases'],case)
        seq=route(d,order);bind(d,'weighted',reweight(d,r['path'],seq,int(prefixes[obj]) if obj in prefixes else None))
        d['weighting']=dict(cases=run,uid=case,labels=seq,counts=dict(Counter(r['path']['order'])))
    for name,run,i,j,metric,quality,factor in a.contrast:
        cases=entries[run]['cases']
        bind(entries,name,contrast(design.get(cases,i),design.get(cases,j),metric,quality,factor))
    for out,alias,world,separator,base in a.sweep:
        bind(entries,out,depth.sweep(entries[alias],int(world),separator,base))
    for key,s in a.match:bind(entries,key,compare_shapes(entries,entries[s]))
    from schedule import link
    for alias,sched,stream in a.link:
        bind(entries,alias,link(entries[sched],entries[stream]))
    guard(not a.item or a.catalog,'missing knowledge directory')
    if a.catalog:
        root=a.catalog;manifest=read(root/'manifest.json')
        refs['catalog']=digest(root/'manifest.json')
        for alias,token in a.item:
            import catalogue
            item=catalogue.resolve(root,token)
            guard(item['status']=='matched','absent or conflicting catalog entry')
            bind(entries,alias,item['record'])
    import checks
    checks.phase_pairs(entries)
    freeze(a.out,'ledger',dict(records=entries,inputs=index,relationships=contract.relationships(entries,index,refs),context_check=contract.compare_ids(index,getattr(a,'require_same',[])),queries={k:v for k,v in vars(a).items() if k in ('delta','period','mix','contrast','item','match','repeat','sweep','link','prefix')}),refs)
def parser(sp):
    views.parser(sp)
    p=sp.add_parser('focus');p.add_argument('book');p.add_argument('alias',nargs='*')
    p=sp.add_parser('pair');p.add_argument('out');p.add_argument('files',nargs='+',type=Path);p.add_argument('--sheet');p.add_argument('--key',required=True);p.add_argument('--metric',nargs='+',required=True)
    p.add_argument('--group',nargs='+',default=[]);p.add_argument('--unit',nargs=2,action='append',required=True);p.add_argument('--filter',nargs=2);p.add_argument('--trim');p.add_argument('--inspect',action='append',default=[]);p.add_argument('--target',nargs=2,action='append',default=[])
    p=sp.add_parser('runs');p.add_argument('out');p.add_argument('--use',nargs=2,action='append',required=True);p.add_argument('--bridge',nargs=3,action='append',default=[]);p.add_argument('--readout',nargs=3,action='append',default=[]);p.add_argument('--leader',required=True);p.add_argument('--switch',nargs=2,action='append',default=[]);p.add_argument('--index',default='i');p.add_argument('--count');p.add_argument('--presence',nargs=2,action='append',default=[]);p.add_argument('--control',nargs='+',required=True);p.add_argument('--outcome',nargs='+',default=[])
    import contract
    p=sp.add_parser('pool');p.add_argument('--require-same',action='append',choices=contract.FIELDS,default=[]);p.add_argument('out');p.add_argument('--use',nargs=2,action='append',required=True)
    for flag,n in [('delta',3),('period',3),('mix',4),('contrast',7),('item',2),('match',2),('repeat',2),('sweep',5),('link',3),('prefix',2)]:
        p.add_argument('--'+flag,nargs=n,action='append',default=[])
    p.add_argument('--catalog',type=Path)

def compare_shapes(sources,trial):
    by=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    output=defaultdict(dict)
    for alias,s in sources.items():
        if 'ranks' in s:
            for typ,shapes in s.get('shapes',{}).items():
                for v in shapes:
                    output[typ,v['shape'],v['dtype'],v['layout']][alias]=v.get('outputs',[])
            for r in s['ranks']:
                for typ,shape,dtype,layout,k,n,ms in r['shapes']:
                    by[typ,shape,dtype,layout][alias][r['rank']].append((n,ms))
        elif s.get('query',{}).get('view')=='tuples':
            for row in s['rows'].values():
                for r in row:
                    if len(r['keys'])==4:by[tuple(r['keys'])][alias][r['scope']].append((r['n'],r['n']*r['mean']))
    out=[]
    for path,rows in sorted(trial['rows'].items()):
        for r in rows:
            key=tuple(r[x].strip('"') for x in ('op','shape','dtype','layout'))
            dims=[list(map(int,t.split(','))) for t in key[1].split(';') if re.fullmatch('[0-9]+(,[0-9]+)*',t)]
            item=dict(signature=key,op=key[0],shape=dims,key=r.get('key'),source=path,replay=float(r['device_ms']),n=int(r['n']),samples={})
            for k,groups in by.get(key,{}).items():
                counts=[sum(n for n,v in vals) for vals in groups.values()]
                ms=sum(v for vals in groups.values() for n,v in vals)/sum(counts)
                projection=sources[k].get('shape_projection',{}).get(key[0],[])
                item['samples'][k]=dict(avg=ms,calls=counts,ranks=len(groups),ratio=item['replay']/ms,outputs=output[key].get(k,[]),
                    projection=next((v for v in projection if tuple(v['signature'])==key),None))
            out.append(item)
    return out
def route(dev,fields):
    # Each axis must have exactly one observed outcome per rank and step.
    paths=[]
    for axis in fields.split(';'):
        for cond in axis.split(','):
            name,src,token,mode=cond.split(':')
            guard(all(any(t[src].get(token) for t in r['steps']) for r in dev['ranks']),'missing routing evidence '+token)
    for group in zip(*(r['steps'] for r in dev['ranks'])):
        signatures=set()
        for row in group:
            pieces=[]
            for axis in fields.split(';'):
                names=[]
                for cond in axis.split(','):
                    name,src,token,mode=cond.split(':')
                    guard(src in ('hits','count') and mode in ('yes','no'),'invalid feature')
                    if bool(row[src].get(token,0))==(mode=='yes'):names.append(name)
                guard(len(names)==1,'ambiguous event class')
                pieces.append(names[0])
            signatures.add('|'.join(pieces))
        guard(len(signatures)==1,'rank disagreement on class');paths.append(signatures.pop())
    return paths
