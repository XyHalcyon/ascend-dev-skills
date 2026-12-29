"""Local contrasts and evidence-driven questions. No corpus or operator dictionary."""
from core import *

def phase_load(rows, stage, aligned):
    """Rank imbalance is a signal. Only compute arrival proxies for exact full groups."""
    members=[r['stages'][stage] for r in rows]
    result={'imbalances':[], 'sync_candidates':[], 'same_calls':[]}
    for key in sorted(set().union(*(m['op_ms'] for m in members))):
        calls=[m['calls'].get(key,0) for m in members]
        time=[m['op_ms'].get(key,0.) for m in members]
        if max(calls)==min(calls):
            if max(time)>min(time) and calls[0]>0:
                result['same_calls'].append(dict(op=key,calls=calls[0],range_ms=max(time)-min(time),
                  by_rank_ms={str(r['rank']):t for r,t in zip(rows,time)},mean_ms=st.fmean(time),
                  per_call_ms=[t/calls[0] for t in time]))
            continue
        parts=[]
        for n in sorted(set(calls),reverse=True):
            ids=[i for i,c in enumerate(calls) if c==n]
            t=st.fmean(time[i] for i in ids)
            parts.append(dict(ids=[rows[i]['rank'] for i in ids],calls=n,ms=t,per_call=t/n if n else None,
                              compute=st.fmean(members[i]['parts'][0] for i in ids),
                              exposed=st.fmean(members[i]['parts'][1] for i in ids)))
        result['imbalances'].append(dict(op=key,groups=parts,by_rank=time,range_ms=max(time)-min(time),avg_ms=st.fmean(time)))
    result['same_calls'].sort(key=lambda v:(-v['range_ms'],v['op']))
    result['imbalances'].sort(key=lambda v:(-v['range_ms'],v['op']))
    if not aligned or len(rows)<2:return result
    series=[{(g['kind'],g['group']):g['ops'] for g in x.get('anchors',[])} for x in members]
    for kind,group in sorted(set.intersection(*(set(t) for t in series))):
        ops=[t[kind,group] for t in series]
        signature=lambda seq:[v['key'] for v in seq]
        if not all(signature(seq)==signature(ops[0]) for seq in ops):continue
        if any(v['key'][-1]!=len(rows) for v in ops[0]):continue
        starts=[];ends=[];cold=[];packed=[]
        for match in zip(*ops):
            low=min(m['at'] for m in match)
            a=[(m['at']-low)/1e6 for m in match]
            b=[(m['until']-low)/1e6 for m in match]
            starts.append(a);ends.append(b)
            cold.append(max(a)-st.fmean(a))
            packed.append(max(a)-min(a))
        item=dict(kind=kind,group=group,n=len(ops[0]),arrival_proxy_ms=sum(cold),
                  start_span_ms=st.fmean(packed),end_span_ms=st.fmean(max(v)-min(v) for v in ends),
                  mean_duration_ms=[sum(m['until']-m['at'] for m in seq)/len(seq)/1e6 for seq in ops],
                  first_start_ms=starts[0],first_end_ms=ends[0])
        result['sync_candidates'].append(item)
    return result

def traffic(a,b):
    found={}
    for k in sorted(a.get('family',{}).keys() & b.get('family',{}).keys()):
        x,y=a['family'][k],b['family'][k]
        diff={z:y[z]-x[z] for z in x.keys() & y.keys() if all(type(w[z]) in (float,int) for w in (x,y))}
        links={z for z in x.keys()|y.keys() if z.startswith('MB_')}
        complete=all(t.get('clipped_calls')==0 and t.get('n',0)>0 for t in (x,y))
        volume=bool(links) and all(z in diff and math.isclose(x[z],y[z],rel_tol=1e-8) for z in links)
        # Per-rank distributions, not merely equal aggregate averages.
        same=all(q in x and x[q]==y.get(q) and x[q] for q in ('payloads','messages'))
        ok=bool(complete and volume and same and diff.get('n')==0)
        row=dict(delta=diff,equal_volume=volume,matched=ok,complete=complete,links=sorted(links),
                 arrivals_complete=all(v.get('matched')==v.get('n') for v in (x,y)))
        if ok and 'wait' in diff and abs(diff['duration'])>1e-6:
            row.update(wait_fraction=diff['wait']/diff['duration'],nonwait_delta=diff['duration']-diff['wait'])
        found[k]=row
    return found

def repeat(series):
    """A replicate is one independent trace of clients with the same request structure."""
    guard(len(series)>1,'need independent repeats')
    keys=set()
    for alias,r in series:
        guard(r['query']['view']=='requests','expected request view')
        rows=r['rows']
        idx=[str(x['idx']) for x in rows]
        guard(idx and len(idx)==len(set(idx)) and (not keys or keys==set(idx)),'unpaired request ordinals')
        keys=set(idx)
    units=[]
    for i in sorted(keys):
        pair=[next(x for x in r['rows'] if str(x['idx'])==i) for _,r in series]
        guard(len({r['controls_id'] for r in pair})==1 and pair[0]['controls_id'],'request controls differ or missing')
        guard(all(r['count']==pair[0]['count'] and r['count']>0 for r in pair),'entry count mismatch')
        item=dict(index=i,prior_end=sum(r['prior_end'] for r in pair),entries=pair[0]['count'],
                  wall=agg(r['wall'] for r in pair),initial=agg(r['initial'] for r in pair),
                  after_entry=agg(r['wall']-r['initial'] for r in pair),controls_id=pair[0]['controls_id'])
        if all(r.get('reported') is not None for r in pair):item['reported']=agg(float(r['reported']) for r in pair)
        units.append(item)
    return dict(cohorts={v['index']:v for v in units},sources=[k for k,r in series],
                same_controls=len({v['controls_id'] for v in units})==1)

def questions(book):
    """Address every materially different signal, allowing explicit exclusions with reasons."""
    out={}
    def add(name,source,path,info):
        out[name]={'source':source,'path':source+'/'+path,'signal':info}
    for k,v in sorted(book.items()):
        if not isinstance(v,dict):continue
        import checks
        checks.extra(add,k,v)
        if 'spread' in v and 'window' in v:
            add(k+'.scope',k,'stages',dict(ranks=v['count'],stages=len(v['stages']),paths=v['signatures']))
            prefix=[r for r in v.get('ranks',[]) if r.get('timing',{}).get('prefix_tasks')]
            if prefix:
                top=max(prefix,key=lambda r:r['pre_ms'])
                add(k+'.prefix',k,'ranks/'+str(v['ranks'].index(top))+'/timing/prefix_tasks',dict(rank=top['rank'],pre_ms=top['pre_ms'],events=[r['symbol'] for r in top['timing']['prefix_tasks'][:4]]))
            if v.get('weighted'):add(k+'.mix',k,'weighted',dict(head=[r['op'] for r in v['weighted'][:3]],mix=v['weighting']['counts']))
            edge=v.get('edge_test',{})
            if edge.get('exceptions'):
                add(k+'.edge',k,'edge_test',dict(n=len(edge['exceptions']),signed_ms=edge['signed_ms'],examples=edge['exceptions'][:2]))
            if v.get('scope_test'):
                add(k+'.scale',k,'scope_test',dict(groups=v['scope_test']))
            for j,row in enumerate(v['spread']):
                if row.get('join_views'):
                    add(k+'.joins'+str(j),k,'spread/'+str(j)+'/join_views',[
                        [i,t['op'],t['group'],t['kind'],t['n'],round(t['duration_delta_ms'],4)] for i,t in enumerate(row['join_views'][:8])])
                if row.get('imbalances') and row['imbalances'][0]['range_ms']>0:
                    top=row['imbalances'][0]
                    add(k+'.load'+str(j),k,'spread/'+str(j)+'/imbalances/0',dict(op=top['op'],range_ms=round(top['range_ms'],4),
                       calls=[x['calls'] for x in top['groups']],sync=[(x['kind'],x['group'],x['n']) for x in row['sync_candidates']]))
        if 'candidates' in v and 'regions' in v:
            add(k+'.units',k,'candidates',dict(parent=v['parent'],thread=v['thread_bound'],rounds=v['n'],
                differing=[(j,z['symbol']) for j,z in enumerate(v['candidates']) if z['asymmetric']][:4]))
        if 'rows_by_work' in v:add(k+'.variants',k,'rows_by_work',dict(world=v['world'],best_counts=v['best_counts']))
        if 'traffic' in v:
            add(k+'.change',k,'delta',dict(relation=v.get('relation'),delta=v['delta'],traffic={f:[q['matched'],q.get('wait_fraction')] for f,q in v['traffic'].items()}))
        if 'overall' in v:add(k+'.groups',k,'overall',dict(axes=list(v['groups']),identity=v.get('identity')))
        if 'cohorts' in v:add(k+'.state',k,'cohorts',[(i,r['prior_end'],r['wall']['avg']) for i,r in v['cohorts'].items()])
        if 'cases' in v:add(k+'.path',k,'cases',dict(requests=len(v['cases']),eligible=len(v['screen']['eligible'])))
    return out

def focus(a):
    data,fp=load(a.book,'ledger')
    print(fp)
    print("transmission",encode(priorities(data["records"])))
    for key,v in questions(data['records']).items():
        if not a.alias or v['source'] in a.alias:print(key,v['path'],encode(v['signal'])[:800])

def defend(book,notes,active):
    """Require a scoped human disposition for each generated subject in joint analysis."""
    need=questions(book)
    missing=sorted(set(need)-set(notes['dispositions']))
    guard(not missing,'unaddressed focus: '+', '.join(missing))
    if not active:return
    validate_routes(notes,book)
    guard(notes['performance_model'] or notes['unavailable'].get('budget'),'joint review requires closed request models')
    for group in ('impact','hardware'):
        guard(notes[group] or notes['unavailable'].get(group),'missing '+group+' or justified unknown')
    if notes['impact']:
        guard('opportunity' in {x['axis'] for x in notes['hypotheses'].values()},'missing opportunity judgment')

def impact(name,base,per,count,factor,cost,mode):
    guard(mode in ('transfer','ceiling','slope'),'unknown impact type')
    guard(0<base and 0<per and count>0 and 0<=factor<=1 and cost>=0,'invalid scale')
    local=per*count
    guard(local<=base+1e-7,'local opportunity exceeds request, check units/overlap')
    guard(mode!='slope' or local*100<=base+1e-7,'slope must measure 1% of non-overlapping local cost')
    gross=local*factor
    return dict(mode=mode,base=base,seconds_per_unit=per,occurrences=count,pass_through=factor,
        extra_seconds=cost,local=local,net=gross-cost,share=(gross-cost)/base,
        break_even=cost/local,name=name)

def positional_calcs(rows):
    data=[float(x) for x in rows]
    guard(data and min(data)>=0,'invalid step durations')
    return dict(first=data[0],last=data[-1],stats=agg(data))

def regroup(groups,vals):
    """Two non-additive delay references. Input IDs still use row offsets here."""
    n=len(vals[0])
    equal=sum(sum(t['start'][i]*len(t['ids']) for t in groups)/len(vals) for i in range(n))
    latest=sum(max(t['start'][i] for t in groups) for i in range(n))
    per_group=[st.fmean(t['start']) for t in groups]
    high=groups[0];low=groups[-1]
    work_gap=sum(x-y for x,y in zip(high['start'],low['start']))
    return dict(group_proxy_ms=latest-equal,group_means_ms=per_group,
                heavy_minus_light_ms=work_gap/n,heavy_size=len(high['ids']),
                light_size=len(low['ids']),rounds=n,
                sign_agreement=sum(x>y for x,y in zip(high['start'],low['start'])),
                all_equal=len(groups)==1)

def opening(ranks):
    out={}
    for key in sorted(set.intersection(*(set(r.get('first',{})) for r in ranks))):
        arr=[r['first'][key] for r in ranks]
        if not all(z.get('key')==arr[0].get('key') and z.get('key') and z['key'][-1]==len(arr) for z in arr):continue
        starts=[r['origin']+round(v['offset_ms']*1e6) for v,r in zip(arr,ranks)]
        ends=[a+round(z['duration']*1e6) for a,z in zip(starts,arr)]
        last=starts.index(max(starts))
        if len(starts)<=1:continue
        out[key]=dict(late_rank=ranks[last]['rank'],late_duration_ms=arr[last]['duration'],
           peers_duration_ms=agg(z['duration'] for i,z in enumerate(arr) if i!=last),
           start_span_ms=(max(starts)-min(starts))/1e6,end_span_ms=(max(ends)-min(ends))/1e6)
    return out

def restore(x,y,traffic):
    """Per-family counterfactual units. These are mutually distinct observations."""
    for k,row in traffic.items():
        a=x['family'][k];b=y['family'][k]
        if a.get('covered') is not None and b.get('covered') is not None:
            row['increment_from_wall_ms']=(b['wall']-a['wall'])*(1-a['covered'])
            row['increment_from_overlap_ms']=b['wall']*(a['covered']-b['covered'])
            guard(math.isclose(row['increment_from_wall_ms']+row['increment_from_overlap_ms'],b['exposed']-a['exposed'],abs_tol=1e-6),'exposure decomposition: '+k+'; check wall-weighted coverage, units and time boundaries')
        row['before_coverage']=a.get('covered')
        row['after_coverage']=b.get('covered')
        if not row['matched']:continue
        row['exclusive_ms']=y['comm'].get(k,0)-x['comm'].get(k,0)
        row['exposure_ms']=b['exposed']-a['exposed']
        row['exposure_fraction']=row['exposure_ms']/y['ms'] if y['ms'] else None
        if 'wait' in row['delta']:
            row['wait_over_body']=row['delta']['wait']/y['ms'] if y['ms'] else None
        if a.get('covered') is not None and b.get('covered') is not None:
            row['coverage_only_ms']=b['wall']*(a['covered']-b['covered'])
    return traffic

def priorities(book):
    import accounting
    devices=[d for d in book.values() if isinstance(d,dict) and 'window' in d]
    routes={}
    import methodlib
    if not methodlib.plan(book)['joint']:return routes
    if any('weighted' in d for d in devices):routes['kernel']='weighted'
    for key,info in accounting.scope_grid(book).items():
        routes[key]=info
    if any(isinstance(d,dict) and d.get('grade')=='local' and d.get('delta',0)>0 for d in book.values()):routes['local']='contrast'
    if any(g.get('group_proxy_ms',0)>0 and g.get('heavy_minus_light_ms',0)>0 and g['sign_agreement']==g['rounds'] for d in devices for g in d.get('barriers',{}).values()):routes['balance']='barriers'
    for name,d in sorted(book.items()):
        if not isinstance(d,dict) or d.get('relation')!='between':continue
        for kind,t in sorted(d.get('traffic',{}).items()):
            if t.get('exposure_ms',0)>0:
                routes['link']='traffic'
                if t.get('matched') and d.get('before') and d.get('after'):
                    routes.setdefault('link.'+kind,[]).append(name+'/traffic/'+kind)
    return routes

def validate_routes(notes,book):
    needed=priorities(book)
    missing=sorted(set(needed)-set(notes['transmission']))
    guard(not missing,'missing transmission: '+', '.join(missing)+'; use a supported impact or mark as limited')
    for key,t in notes['transmission'].items():
        guard(key in needed,'unexpected transmission '+key)
        if key.startswith('fit'):
            supplied=needed[key]['matches']
            def touched(seq):
                return any(t==path or t.startswith(path+'/') for path in supplied for t in seq)
            guard(touched(t['refs']),'check a matched measurement: '+str(supplied))
            if t['names']:
                guard(all(n in notes['impact'] and touched(notes['impact'][n]['refs']) for n in t['names']),'impact must bind a corresponding shape for '+key)
            continue
        if key.startswith('link.'):
            def related(paths):
                return any(p.startswith(prefix+'/') or p==prefix for prefix in needed[key] for p in paths)
            guard(related(t['refs']),'probe must examine '+str(needed[key]))
        for name in t['names']:
            guard(name in notes['impact'],'unknown impact '+name)
            fn=notes['impact'][name]
            if key.startswith('link.'):
                guard(related(fn['refs']),'scope the estimate to the correct communication family '+key)
            if key in ('balance','link'):
                guard(any('/'+needed[key] in p or ('/comm/' in p and key=='link') for p in fn['refs']),
                    key+' calculation must use direct ledger field '+needed[key])

def sweep(trial,world,sep,base):
    """Compare all measured alternatives within an observed workload, without selecting a winner policy."""
    guard(trial['query']['view']=='matrix' and trial['query'].get('world') and sep and base,'matrix with participant field required')
    by=defaultdict(dict)
    for t in trial['rows']:
        guard(len(t['identity'])==2,'sweep expects one composite key and rank count')
        key,n=t['identity']
        if int(n)!=world:continue
        family,_,option=key.rpartition(sep)
        guard(option and family,'missing variant suffix')
        bind(by[family],option,t)
    guard(by,'no matching world')
    out=[]
    for family,variants in sorted(by.items()):
        guard(base in variants and len(variants)>1,'baseline or variants missing for '+family)
        base_row=variants[base]
        guard(all(set(t['groups'])==set(base_row['groups']) and t['stats']['lo']>0 for t in variants.values()),'different test group sets')
        vals={k:z['stats']['median'] for k,z in variants.items()}
        speeds={k:vals[base]-v for k,v in vals.items()}
        best=min(vals,key=vals.get)
        out.append(dict(workload=family,values=vals,best=best,groups=len(base_row['groups']),savings=speeds,
                        best_delta=speeds[best],direction={k:sum(base_row['samples'][i]>dict(zip(z['groups'],z['samples']))[g] for i,g in enumerate(base_row['groups'])) for k,z in variants.items()}))
    return dict(world=world,baseline=base,rows_by_work=out,value=trial['query']['value'],best_counts=dict(Counter(z['best'] for z in out)))

def variant_table(s):
    fields=sorted(set.union(*(set(z['values']) for z in s['rows_by_work'])))
    fields.remove(s['baseline']);fields.insert(0,s['baseline'])
    guard(len(fields)<=6,'too many variants; isolate a smaller family')
    def cell(row,method):
        if method not in row['values']:return '—'
        v=format(row['values'][method],'.4f')
        if method!=s['baseline']:v+=f" ({row['direction'][method]}/{row['groups']})"
        return v
    return dict(head=['形状或负载',*fields,'最短项','较基准节省'],
                rows=[[r['workload'],*[cell(r,t) for t in fields],r['best'],format(r['best_delta'],'.4f')] for r in s['rows_by_work']],
                width=[2,1]+[1.55]*(len(fields)-1)+[1.1,1.15])

def network_table(book,alias,kind,left,right):
    from review import find
    d=book[alias]
    x,y=[find(book,d[tag])['family'][kind] for tag in ('before','after')]
    z=d['traffic'][kind]
    rows=[]
    for k,label in [('n','平均次数'),*((k,k[3:]+' 流量原值') for k in z['links']),
                    ('duration','调用累计 ms'),('transit','传输累计 ms'),('wait','等待累计 ms'),('skew_ms','平均到达差 ms'),
                    ('wall','区间并集 ms'),('covered','计算覆盖率'),('exposed','该族暴露 ms')]:
        if k not in z['delta']:continue
        f='.2%' if k=='covered' else ',.2f'
        diff=z['delta'][k]
        def clean(value):
            return 0.0 if abs(value)<(.00005 if k=='covered' else .005) else value
        diff=clean(diff)
        delta=format(diff,'+'+f) if k!='covered' else format(diff*100,'+.2f')+' 个百分点'
        rows.append([label,format(clean(x[k]),f),format(clean(y[k]),f),delta])
    return dict(head=[kind,left,right,'后减前'],rows=rows,width=[1.8,1.5,1.5,1.6])

def join_views(rows,stage,loads):
    """Compare local durations across work groups. Absolute times explicitly excluded.
    Results are conditional on operation identity, same topology and a common release."""
    if len(rows)<2 or not loads:return []
    timeline=[{(t['kind'],t['group']):t['ops'] for t in r['stages'][stage].get('anchors',[])} for r in rows]
    ids=[r['rank'] for r in rows];out=[];seen=set()
    if len(ids)!=len(set(ids)):return []
    for load in loads:
        groups=load['groups']
        if len(groups)!=2:continue
        h,l=groups
        p=tuple(sorted(h['ids']))
        if p in seen or set(h['ids'])&set(l['ids']) or set(h['ids']+l['ids'])!=set(ids):continue
        seen.add(p)
        for kind,domain in sorted(set.intersection(*(set(t) for t in timeline))):
            seq=[t[kind,domain] for t in timeline]
            keys=[tuple(v['key']) for v in seq[0]]
            if not keys or len(keys)!=len(set(keys)) or any(k[-1]!=len(rows) or k[0]!=domain for k in keys):continue
            if not all([tuple(v['key']) for v in a]==keys for a in seq):continue
            if any(any(a['until']>b['at'] for a,b in zip(group,group[1:])) for group in seq):continue
            values=[]
            for step in zip(*seq):
                d={k:(v['until']-v['at'])/1e6 for k,v in zip(ids,step)}
                if min(d.values())<0:break
                high=st.fmean(d[k] for k in h['ids']);low=st.fmean(d[k] for k in l['ids'])
                values.append(dict(high_ms=high,low_ms=low,excess_ms=low-high,by_rank=d))
            if len(values)!=len(keys):continue
            net=sum(r['excess_ms'] for r in values)
            out.append(dict(kind=kind,group=domain,op=load['op'],high_ids=h['ids'],low_ids=l['ids'],
                high_calls=h['calls'],low_calls=l['calls'],rounds=values,n=len(values),duration_delta_ms=net,
                fraction_low=len(l['ids'])/len(ids),positive=sum(t['excess_ms']>0 for t in values),
                conditional_ms=net*len(l['ids'])/len(ids),same_finish_assumed=True))
    return sorted(out,key=lambda z:-abs(z['duration_delta_ms']))
