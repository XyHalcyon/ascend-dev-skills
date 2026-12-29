"""Reproducible hardware estimates. The analyst selects the operation semantics."""
from core import *
from performance import dtype,capacity_check,positive,unit

def evaluate(ops,traffic,ms,peak=None,bw=None,replay=None):
    guard(all(positive(x) for x in (ops,traffic,ms)) and all(x is None or positive(x) for x in (peak,bw,replay)),'invalid roofline input')
    rate=ops/ms/1e9;intensity=ops/traffic
    result=dict(work=ops,bytes=traffic,ms=ms,effective_T=rate,business=rate,intensity=intensity,
                cap=peak,bandwidth=bw,util=rate/peak if peak else None,logical_GBs=traffic/ms/1e6,
                logical_bandwidth_ratio=traffic/ms/1e6/bw if bw else None)
    if peak and bw:
        limit=min(peak,bw*intensity/1000)
        result.update(roof=limit,ridge=peak*1000/bw,ideal_ms=ops/limit/1e9,
                      roof_ratio=rate/limit,above_roof=rate>limit,branch='compute' if limit==peak else 'memory')
    if replay:
        rr=ops/replay/1e9
        result.update(replay=rr,replay_ms=replay,ratio=replay/ms,replay_util=rr/peak if peak else None)
    return result

def dimensions(s):
    return [tuple(int(i) for i in x.split(',')) for x in s.strip('"').split(';') if x]

def workload(row,mode):
    inputs=dimensions(row['shape'])
    guard(len(row['outputs'])==1,'mixed output signatures')
    out=row['outputs'][0]
    guard(out.get('n')==row['calls'],'output coverage')
    outputs=dimensions(out['shape'])
    types=[dtype(t) for t in row['dtype'].split(';') if t not in ('DT_UNDEFINED','')]
    ot=[dtype(t) for t in out['dtype'].split(';') if t not in ('DT_UNDEFINED','')]
    guard(len(inputs)==len(types) and len(outputs)==len(ot) and all(all(i>0 for i in sh) for sh in inputs+outputs),'tensor metadata')
    widths={'BF16':2,'FP16':2,'FP32':4,'INT8':1,'INT32':4}
    traffic=sum(math.prod(sh)*widths[t] for sh,t in zip(inputs+outputs,types+ot))
    if mode=='batched':
        guard(len(inputs)==2 and len(outputs)==1 and len(inputs[0])>2 and len(inputs[1])>2 and types[0]==types[1],'requires batched operands')
        a,b=inputs;m,k=a[-2:];n=outputs[0][-1]
        guard(a[:-2]==b[:-2] and b[-2:]==(k,n) and outputs[0]==a[:-2]+(m,n),'no broadcast or implicit transpose')
        return types[0],2*math.prod(a[:-2])*m*n*k,traffic
    if mode=='grouped_query':
        guard(len(inputs)==3 and all(len(x)==4 for x in inputs) and len(set(types))==1,'expected grouped full BHSD')
        (b,h,q,d),(b1,g,s,d1),(b2,g2,s2,d2)=inputs
        guard(h>g and h%g==0 and b==b1==b2 and d==d1 and g==g2 and s==s2 and outputs==[(b,h,q,d2)],'incompatible grouped heads')
        return types[0],2*b*h*q*s*(d+d2),traffic
    if mode=='gemm':
        guard(len(inputs)==2 and len(outputs)==1 and all(len(x)==2 for x in inputs+outputs) and types[0]==types[1],'requires two 2D operands of one precision')
        (m,k),(u,v)=inputs
        guard(outputs[0][0]==m,'output M')
        n=outputs[0][1]
        guard((u,v) in ((k,n),(n,k)),'output N or reduction mismatch')
        return types[0],2*m*n*k,traffic
    guard(mode=='dense' and len(inputs)==3 and all(len(x)==4 for x in inputs),'expected full BHSD Q,K,V')
    (b,h,q,d),(b1,h1,s,d1),(b2,h2,s2,d2)=inputs
    guard((b,h,d,s)==(b1,h1,d1,s2) and (b,h)==(b2,h2) and (b,h,q,d2) in outputs and types[0]==types[1],'dense attention mismatch')
    return types[0],2*b*h*q*s*(d+d2),traffic

def find_replay(row,op,trial):
    hits=[]
    for path,rows in trial.get('rows',{}).items():
        for j,r in enumerate(rows):
            if not isinstance(r,dict) or r.get('op')!=op:continue
            if tuple(str(r.get(x,'')).strip('"') for x in ('shape','dtype','layout'))!=tuple(row[x] for x in ('shape','dtype','layout')):continue
            if row['kernels']!=[r.get('kernel')]:continue
            if any(str(r.get(k,True)).lower() not in ('true','1') for k in ('check','sample_ok')):continue
            if int(r['n'])>0:hits.append((float(r['device_ms']),dict(file=path,row_index=j,n=int(r['n']))))
    return hits[0] if len(hits)==1 else (None,dict(matches=len(hits)))

def run(a):
    ledger,fp=load(a.book,'ledger');records=ledger['records']
    res=records[a.hardware]['resolution']
    guard(res.get('status')=='matched' and res.get('category')=='hardware','unresolved hardware')
    for link in ledger.get('relationships',{}).get('catalog_links',[]):
        if link['knowledge']==a.hardware:guard(link['verified'],'inventory or registry mismatch')
    for field in ('hardware','environment','deployment'):
        guard(ledger.get('context_check',{}).get(field,{}).get('state')!='different','separate conflicting '+field)
    record=res['record'];review=capacity_check(record,res.get('precision'))
    guard(a.top>0 and (a.gemm or a.dense or a.grouped_query or a.batched),'select measured operations and positive count')
    trial=records[a.replay] if a.replay else {}
    points=[];skipped=[];seen=set()
    for mode,selected in [('gemm',a.gemm),('dense',a.dense),('batched',a.batched),('grouped_query',a.grouped_query)]:
        for trace,op in selected:
            guard((trace,op) not in seen,'duplicate assignment');seen.add((trace,op))
            rows=records[trace]['shapes'][op]
            for index,row in sorted(enumerate(rows),key=lambda kv:-kv[1]['ms_per_card'])[:a.top]:
                info=dict(trace=trace,op=op,mode=mode,index=index,shape=row['shape'],calls=row['calls'])
                try:p,ops,traffic=workload(row,mode)
                except (ValueError,KeyError,IndexError,TypeError) as e:
                    skipped.append(dict(**info,reason=str(e)));continue
                refs=capacity_check(record,p)
                chosen=refs['metrics_by_type']
                def pick(k):
                    v=chosen.get(k)
                    if v and (v['verified'] or not a.rated_only):return v
                peak=pick(p);bw=pick('HBM')
                replay,source=find_replay(row,op,trial)
                effective=evaluate(ops,traffic,row['avg_ms'],peak and peak['value'],bw and bw['value'],replay)
                conditional=any(x and not x['verified'] for x in (peak,bw))
                points.append(dict(**info,**effective,precision=p,unit=unit(p),family=trace,reference_only=conditional,
                     basis=dict(compute=peak,memory=bw),replay_source=source,operand_types=row['dtype'],kernels=row['kernels']))
    report=dict(hardware=res['identity'],revision=record['revision'],release=res['release'],hardware_alias=a.hardware,
                replay_alias=a.replay,guide=review['guide'],conflicts=review['performance_conflicts'],sources=record['sources'],
                points=points,skipped=skipped,rated_only=a.rated_only)
    freeze(a.out,'observation',dict(roofline=report),dict(ledger=fp))
    render(report,Path(a.out),a.plot)

def render(report,out,plot):
    pct=lambda n:'—' if n is None else f'{n:.2%}'
    val=lambda n:'—' if n is None else f'{n:.3f}'
    lines=['# '+report['hardware']+' 算力利用率与 Roofline','',
           '按单次设备核耗时计算。算力利用率以同精度峰值为分母。逻辑读写量按输入、输出各一次估算，无法代替 HBM 计数器。独立回放只按同形状、类型、布局和核名匹配，未证明节点与数据内容相同。','']
    for c in report['conflicts']:lines.append(f"> {c['metric']} · {c['reason']}"+(f" {c['scope']} {c['value']} {c['unit']}" if 'scope' in c else ''))
    for p in sorted({r['precision'] for r in report['points']}):
        rows=[r for r in report['points'] if r['precision']==p];r=rows[0]
        level='工程参考，条件测算' if r['reference_only'] else '仅使用核定参数'
        lines+=['',f"## {p} · {level}",'',f"峰值 {val(r['cap'])} {unit(p)}，带宽 {val(r['bandwidth'])} GB/s，转折点 {val(r.get('ridge'))} {'OP' if unit(p)=='TOPS' else 'FLOP'}/Byte。缺项以 — 表示。",
            '','|来源与计算类型|输入形状|业务 ms|业务算力|业务/峰值|回放 ms|回放算力|回放/峰值|业务/回放|理想最短 ms|',
            '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
        for x in rows:
            lines.append('|'+x['trace']+' '+x['op']+'|'+x['shape']+'|'+'|'.join(f(x.get(k)) for f,k in [(val,'ms'),(val,'business'),(pct,'util'),(val,'replay_ms'),(val,'replay'),(pct,'replay_util'),(pct,'ratio'),(val,'ideal_ms')])+'|')
        if any(x.get('above_roof') for x in rows):lines+=['','存在超过参考屋顶的点，须复核运算量、流量、时间和参数适用性。']
        if plot and r.get('roof'):
            from figures import Figure
            families=list(dict.fromkeys(x['family'] for x in rows))
            for i in range(0,len(families),3):
                subset=[x for x in rows if x['family'] in families[i:i+3]]
                name='roof-'+re.sub('[^A-Za-z0-9_-]','_',p)+'-'+str(1+i//3)+'.png'
                (out/name).write_bytes(Figure().roof_groups(subset,r['cap'],r['bandwidth'],unit(p),report['guide'].get('watermark')).getvalue())
                lines+=['',f'![{p} {level}]({name})']
    if any(t['mode']=='dense' for t in report['points']):lines+=['','稠密注意力只计 QK 和 PV 的等效乘加，按完整矩形估算。混合输入按 Q、K 精度选取参考值，需核实实际计算精度。']
    if any(t.get('ratio',0)>1 for t in report['points']):lines+=['','业务算力超过回放算力不代表超过理论峰值。']
    for j in report['skipped']:lines.append(f"- 未计入 {j['trace']} {j['op']} #{j['index']}，{j['reason']}")
    (out/'report.md').write_text('\n'.join(lines)+'\n')

def parser(sp):
    p=sp.add_parser('roofline')
    p.add_argument('book');p.add_argument('out');p.add_argument('--hardware',required=True)
    p.add_argument('--replay');p.add_argument('--top',type=int,default=1)
    for flag in ('--dense','--gemm','--batched','--grouped_query'):p.add_argument(flag,nargs=2,metavar=('TRACE','OP'),action='append',default=[])
    p.add_argument('--plot',action='store_true');p.add_argument('--rated-only',action='store_true')
