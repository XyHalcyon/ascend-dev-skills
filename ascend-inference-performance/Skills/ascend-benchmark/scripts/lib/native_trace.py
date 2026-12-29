"""Read-only unscripted PyTorch exports. No inference from the directory name or step position."""
from pathlib import Path
from collections import defaultdict,Counter
from statistics import mean
from contextlib import closing
import sqlite3,bisect,re
from profile_data import check,length
from trace_adapter import exposure

def select(host,rules,role,candidates,minimum):
    for rx in candidates if not rules.get(role) else []:
        hits=[k for k,v in host.items() if len(v)>=minimum and re.search(rx,k,re.I)]
        if hits:
            check(len(hits)==1,'主机标记不唯一 '+role)
            return hits[0]
    k=rules.get(role)
    if k:check(k in host and len(host[k])>=minimum,'指定标记缺失 '+role)
    return k

def host_marks(con,rules):
    terms=['%: new_forward','%: forward_kwargs','%: denoise_step','%: diffusion_step','%: decode','%: apply_cache',
           '%: reuse_cache','%: cache_hit','%: call_Mn_blocks','%forward','%_step_%']
    extra=list(rules.values())
    check(all(isinstance(t,str) and t for t in extra),'标记须为原始事件名')
    clause=' or '.join(['value like ?']*len(terms)+['value=?']*len(extra))
    sql='select value,startNs,endNs from PYTORCH_API join STRING_IDS on name=id where name in (select id from STRING_IDS where '+clause+') order by startNs'
    host=defaultdict(list)
    for k,a,b in con.execute(sql,terms+extra):
        if k in extra or re.search(r'(: (new_forward|forward_kwargs|denoise_step|diffusion_step|decode|apply_cache|reuse_cache|cache_hit|call_Mn_blocks)$|^[\w.]+_forward$|^verify_\w+_step_\d+$)',k,re.I):
            host[k].append((int(a),int(b)))
    seq=[(v[0][0],v[0][1],int(k.split('_')[-1])) for k,v in host.items() if re.fullmatch(r'verify_\w+_step_\d+',k) and len(v)==1]
    if seq and not rules.get('iteration'):
        seq.sort()
        check([x[2] for x in seq]==list(range(len(seq))),'显式步号不连续')
        step='record_function';edges=[a for a,b,i in seq]+[seq[-1][1]]
        tail='末步结束后'
    else:
        step=select(host,rules,'iteration',[r': (?:denoise_step|diffusion_step)$',r': forward_kwargs$',r': new_forward$'],2)
        end=select(host,rules,'end',[r'pipeline[^/]*: decode$',r': decode$'],1)
        check(step and end and len(host[end])==1,'未找到唯一可重复的主干入口和结束标记')
        edges=[a for a,b in host[step]]+[host[end][0][0]]
        check(all(a<=b<=r for (a,b),r in zip(host[step],edges[1:])),'主机步标记交叠')
        tail='解码及收尾' if end.endswith(': decode') else '迭代结束后'
    check(len(edges)>1 and edges==sorted(set(edges)),'无效时间边界')
    cache=select(host,rules,'cache',[r': (?:apply_cache|reuse_cache|cache_hit)$'],1)
    full=select(host,rules,'full',[r': call_Mn_blocks$'],1)
    def hits(k):return [sum(l<=a<r for a,b in host.get(k,[])) for l,r in zip(edges,edges[1:])]
    a,b=hits(cache),hits(full)
    origin=select(host,rules,'origin',[r'^diffusion_forward$',r'^pipeline_forward$'],1)
    origin=host[origin][0] if origin and len(host[origin])==1 else None
    return dict(edges=edges,iteration=step,end_marker=end if step!='record_function' else 'record_function.end',
                cache_marker=cache,full_marker=full,cache_hits=a,full_hits=b,origin=origin,tail=tail)

def window(db,rank,rules):
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as con:
        con.execute('pragma trusted_schema=off')
        tables={k for k, in con.execute("select name from sqlite_master where type='table'")}
        check({'PYTORCH_API','STRING_IDS','OVERLAP_ANALYSIS'}<=tables,'数据库缺少主机标记或设备区间')
        if 'RANK_DEVICE_MAP' in tables:
            cols=[q[1] for q in con.execute('pragma table_info(RANK_DEVICE_MAP)')]
            idx=next((i for i,k in enumerate(cols) if k.lower()=='rankid'),None)
            if idx is not None:check({int(x[idx]) for x in con.execute('select * from RANK_DEVICE_MAP')}=={rank},'数据库卡号冲突')
        if 'ENUM_OVERLAP_ANALYSIS_TYPE' in tables:
            keys={str(v):int(k) for k,v in con.execute('select * from ENUM_OVERLAP_ANALYSIS_TYPE')}
            types=[keys[n] for n in ('COMPUTE','COMM_NOT_OVERLAP_COMP','FREE')]
        else:raise ValueError('缺少区间类型映射')
        meta=host_marks(con,rules)
        parts=[[],[],[]]
        for a,b,k in con.execute('select startNs,endNs,type from OVERLAP_ANALYSIS order by startNs'):
            if int(k) in types and int(b)>int(a):parts[types.index(int(k))].append((int(a),int(b)))
        comm=[]
        if 'COMMUNICATION_OP' in tables:
            comm=[(name,int(a),int(b)) for name,a,b in con.execute('select value,startNs,endNs from COMMUNICATION_OP join STRING_IDS on opName=id order by startNs') if int(b)>int(a)]
        e=meta['edges']
        if parts[2]:
            meta['dispatch_ms']=correlate(con,tables,parts[2],[(min(v[0][0] for v in parts if v),e[0]),(e[0],e[-1]),(e[-1],max(v[-1][1] for v in parts if v))])
        meta['device_family']=[v[-1] for v in con.execute('select * from NPU_INFO')] if 'NPU_INFO' in tables else []
    edges=meta['edges']
    ordered=sorted(v for part in parts for v in part)
    check(ordered and all(x[1]==y[0] for x,y in zip(ordered,ordered[1:])),'设备区间重叠或缺失')
    lo,hi=ordered[0][0],ordered[-1][1]
    check(lo<edges[0]<edges[-1]<hi,'主机标记未落在设备时间窗内')
    hist=exposure(parts[1],comm,edges)
    from profile_data import union
    # Duration per communication family includes overlaps. It is not additive.
    all_types=defaultdict(list)
    for name,a,b in comm:
        key=re.sub(r'^(?:hcom|hccl)_','',name.lower()).split('_')[0]
        all_types[key].append((a,b))
    grouped={k:union(v) for k,v in all_types.items()}
    meta['pre_ms']=(lo-meta['origin'][0])/1e6 if meta['origin'] else None
    meta['start_offset']={k:(min(a for a,b in spans)-lo)/1e6 for k,spans in grouped.items()}
    meta['phase_ops']=[Counter(),Counter(),Counter()]
    meta['phase_calls']=[Counter(),Counter(),Counter()]
    meta['idle_runs']=[]
    for l,r in zip([lo,edges[0],edges[-1]],[edges[0],edges[-1],hi]):
        gaps=[(min(b,r)-max(a,l))/1e6 for a,b in parts[2] if l<b and a<r]
        meta['idle_runs'].append(dict(n=len(gaps),largest_ms=max(gaps,default=0),total_ms=sum(gaps)))
    meta.update(first_ns=lo,last_ns=hi,rank=rank,steps=[],exposed=dict(sum(hist.values(),Counter())))
    for i,(l,r) in enumerate(zip(edges,edges[1:])):
        triple=[length(v,l,r)/1e6 for v in parts]
        check(abs(sum(triple)-(r-l)/1e6)<.001 and abs(sum(hist[i].values())-triple[1])<.001,'单步构成不闭合')
        family={k:length(spans,l,r)/1e6 for k,spans in grouped.items()}
        meta['steps'].append(dict(step=i+1,comm_union_ms=family,parts_ms=triple,comm_ms=dict(hist[i]),kernels=Counter(),ops=Counter(),
                                  cache_hits=meta['cache_hits'][i],full_hits=meta['full_hits'][i]))
    return dict(phases=[('首步前',lo,edges[0]),('迭代计算',edges[0],edges[-1]),(meta['tail'],edges[-1],hi)],parts=parts,native=meta)

def kernel(meta,a,end,op,shape,collective):
    if collective:return
    e=meta['edges']
    for j,(l,r) in enumerate(((meta['first_ns'],e[0]),(e[0],e[-1]),(e[-1],meta['last_ns']))):
        if a<r and end>l:
            meta['phase_ops'][j][op]+=(min(end,r)-max(a,l))/1e6
            if l<=a<r:meta['phase_calls'][j][op]+=1
    i=max(0,bisect.bisect_right(e,a)-1)
    while i<len(e)-1 and e[i]<end:
        overlap=min(end,e[i+1])-max(a,e[i])
        if overlap>0:
            row=meta['steps'][i];row['ops'][op]+=overlap/1e6
            if (op in meta.get('signature_types',[]) or re.search(r'attention|attn',op,re.I)) and e[i]<=a<end<=e[i+1] and shape:
                row['kernels'][op,shape]+=1
        i+=1

def classify(rows,signatures=None):
    # Repeated shapes present on every non-hit of one branch. Auxiliary shapes must not decide the path.
    cached=[bool(r['cache_hits']) for r in rows]
    check(not any(c>1 for r in rows for c in [r['cache_hits'],r['full_hits']]),'步内多次缓存决策')
    if any(r['full_hits'] for r in rows):
        check(all(r['full_hits']+r['cache_hits']==1 for r in rows),'缓存事件与完整主干记录冲突')
    check(not all(cached),'没有完整步证据')
    if signatures:
        for i,row in enumerate(rows):
            hits=[]
            for tag,rule in signatures.items():
                count=rule.get('cache_calls' if cached[i] else 'calls')
                check(type(count)==int and count>0,'缺少路径调用数定义')
                hits.extend((tag,op,shape,n) for (op,shape),n in row['kernels'].items() if op==rule['type'] and
                            n==count and rule.get('shape',shape)==shape)
            check(len(hits)==1,'自定义路径证据缺失或不唯一')
            tag,op,shape,n=hits[0]
            row.update(path=tag+('缓存步' if cached[i] else '完整步'),op=op,shape=shape,calls=n)
        return [(r['path'],r['op'],r['calls']) for r in rows]
    sparse=[any('sparse' in k[0].lower() for k in r['kernels']) for r in rows]
    # Static absence of a sparse name is not sufficient evidence for dense-only models.
    check(sparse==sorted(sparse),'非单调切换，需独立标记')
    check(any(r['full_hits'] for r in rows),'缺少主干完整执行的独立依据，需指定路径签名')
    keys=[];counts=[]
    for sp in sorted(set(sparse)):
        indices=[i for i,x in enumerate(sparse) if x==sp]
        complete=[i for i in indices if not cached[i]]
        check(complete,'某分支未观测到完整步')
        candidates=[]
        for k in rows[complete[0]]['kernels']:
            if ('sparse' in k[0].lower())!=sp:continue
            if not sp and any(r['kernels'][k] for r,x in zip(rows,sparse) if x):continue
            freq={rows[i]['kernels'][k] for i in complete}
            if len(freq)!=1 or min(freq)<=0:continue
            n=next(iter(freq))
            if all(0<rows[i]['kernels'][k]<n for i in indices if cached[i]):candidates.append((k,n))
        check(len(candidates)==1,'主干算子形状无法唯一确认')
        key,n=candidates[0];keys.append(key);counts.append(n)
    check(len(set(counts))==1,'主干调用数不一致')
    for i,r in enumerate(rows):
        k=keys[int(sparse[i]) if len(keys)>1 else 0]
        r.update(path=('稀疏' if sparse[i] else '稠密' if any(sparse) else '主干')+('缓存步' if cached[i] else '完整步'),op=k[0],shape=k[1],calls=r['kernels'][k])
    return [(r['path'],r['op'],r['calls']) for r in rows]

def summarize(p,metas,rules=None):
    check(metas and all(len(m['steps'])==len(metas[0]['steps']) for m in metas),'逐卡步数不一致')
    n=len(metas[0]['steps'])
    p['timing']='设备 OVERLAP_ANALYSIS 互斥区间，主机迭代入口至下次入口，末步截至'+metas[0]['end_marker']
    p['stage_roles']={'input':['首步前'],'output':[metas[0]['tail']]}
    evidence=dict(ranks=metas,step_count=n,verified=False)
    if all(m.get('dispatch_ms') for m in metas):
        p['dispatch_by_phase']={}
        for i,(phase,t) in enumerate(p['phases_ms'].items()):
            row={k:mean(m['dispatch_ms'][i][k] for m in metas) for k in metas[0]['dispatch_ms'][i]}
            check(abs(sum(row.values())-t[2])<.001,'设备空闲关联不闭合')
            p['dispatch_by_phase'][phase]=row
    p['trace_evidence']=evidence
    try:
        signatures=[classify(m['steps'],rules) for m in metas]
        check(all([r['shape'] for r in m['steps']]==[r['shape'] for r in metas[0]['steps']] for m in metas),'逐卡主干输入形状不同')
        check(all(sig==signatures[0] for sig in signatures),'逐卡调用特征或缓存命中不同')
    except ValueError as err:
        evidence['unresolved']=str(err)
        for m in metas:
            for r in m['steps']:
                for k in ('path','op','shape','calls'):r.pop(k,None)
    else:
        evidence['verified']=True
    finally:
        for r,m in zip(p['ranks'],metas):
            r['exposed_ms']=m['exposed']
            check(abs(sum(m['exposed'].values())-sum(a[1] for a in r['phases_ms'].values()))<.001,'全窗口通信暴露归因不闭合')
            for step in m['steps']:
                step['main_candidates']=[dict(op=k[0],shape=k[1],calls=v) for k,v in step.pop('kernels').items()]
    if not evidence['verified']:return
    keys=[r['path'] for r in metas[0]['steps']]
    p['observed']=dict(keys=keys,counts=dict(Counter(keys)),basis='host markers + cache hits + repeated kernel shape and call counts')
    p['steps_ms']={}
    for tag in dict.fromkeys(keys):
        groups=[[m['steps'][i] for m in metas] for i,k in enumerate(keys) if k==tag]
        flat=sum(groups,[])
        parts=list(map(mean,zip(*(v['parts_ms'] for v in flat))))
        def aggregate(field):
            cnt=Counter()
            for v in flat:cnt.update(v[field])
            return {k:z/len(flat) for k,z in cnt.most_common()}
        spans=[mean(sum(q['parts_ms']) for q in group) for group in groups]
        p['steps_ms'][tag]=dict(compute=parts[0],exposed=parts[1],idle=parts[2],span=sum(parts),operators=aggregate('ops'),
            communication=aggregate('comm_ms'),family_union_ms=aggregate('comm_union_ms'),instances=len(groups),step_ms=spans,step_ids=[i+1 for i,k in enumerate(keys) if k==tag])
    check(abs(sum(z['span']*z['instances'] for z in p['steps_ms'].values())-sum(p['phases_ms']['迭代计算']))<.001,'路径与阶段合计不符')

def resolve(entry,root):
    files=[next(iter((root/v).parent.glob('ascend*.db')),None) for _,v in sorted(entry['files'].items())]
    if any(files) and not all(files):raise ValueError('部分卡缺少原始数据库')
    if not all(files):return
    for _,v in sorted(entry['files'].items()):check(len(list((root/v).parent.glob('ascend*.db')))==1,'同一卡有多份数据库')
    rules=entry.get('host_markers',{})
    windows=[]
    for rank,db in enumerate(files):
        w=window(db,rank,rules)
        w['native']['signature_types']=sorted({q['type'] for q in entry.get('route_signatures',{}).values()})
        if windows:
            for k in ('iteration','end_marker','tail'):
                check(w['native'][k]==windows[0]['native'][k],'逐卡阶段含义不一致')
        windows.append(w)
    return windows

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

def cross_check(p,root):
    """Reconcile raw exports against independently summarized rank views if provided."""
    import csv
    checks=[]
    for rank in p['ranks']:
        folder=(root/rank['source']).parent
        file=folder/'step_trace_time.csv'
        errors={};diffs={}
        if file.is_file():
            with file.open(encoding='utf-8-sig') as stream:rows=list(csv.DictReader(stream))
            columns=['Computing','Communication(Not Overlapped)','Free','Stage']
            if len(rows)==1 and set(columns)<=rows[0].keys() and not rows[0].get('Step','').strip():
                raw=[sum(v[i] for v in rank['phases_ms'].values()) for i in range(3)]+[rank['span_ms']]
                errors={k:abs(v-float(rows[0][k])/1000) for k,v in zip(columns,raw)}
                check(max(errors.values())<.001,'设备构成与整窗汇总不一致')
        file=folder/'op_statistic.csv'
        if file.is_file():
            with file.open(encoding='utf-8-sig') as stream:
                rows=csv.DictReader(stream);by_op=Counter()
                if {'OP Type','Total Time(us)'}<=set(rows.fieldnames or []):
                    for r in rows:by_op[r['OP Type']]+=float(r['Total Time(us)'])/1000
                    for op in p['ranking'][:3]:
                        name=op['op']
                        if name in by_op and name in rank['operators_ms']:
                            diffs[name]=abs(by_op[name]-rank['operators_ms'][name])
                    check(all(v<.01 for v in diffs.values()),'主要算子明细与汇总不一致')
        checks.append(dict(rank=rank['rank'],timeline_errors_ms=errors,operator_errors_ms=diffs))
    p['independent_checks']=checks
