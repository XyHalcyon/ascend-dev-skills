"""Ascend kernel_details adapter. All internal times in integer ns, durations in ms at output."""
import csv, re, math, statistics as st
from collections import defaultdict, Counter
from decimal import Decimal
from pathlib import Path

def check(ok,msg):
    if not ok: raise ValueError(msg)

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

def partition(compute,comm,bounds):
    c,h=union(compute),union(comm)
    both=union(c+h)
    rows={}
    for label,a,b in bounds:
        check(b>a and label not in rows,'empty or duplicate phase')
        busy=length(both,a,b)
        calc=length(c,a,b)
        rows[label]=[calc,busy-calc,b-a-busy]
    return rows

def ns(x,scale):
    return int((Decimal(x.strip())*scale).to_integral_value())

def signatures(root,expected,pattern=None):
    files={}
    for f in sorted(root.rglob('kernel_details.csv')):
        match=re.search(pattern or r'(?i)(?:^|[/_.-])rank[_-]?([0-9]+)(?=[/_.-]|$)',f.relative_to(root).as_posix())
        info=list(f.parent.parent.glob('profiler_info_*.json')) if f.parent.name=='ASCEND_PROFILER_OUTPUT' else []
        actual=None
        if len(info)==1:
            import json
            actual=int(json.loads(info[0].read_text()).get('rank_id',info[0].stem.rsplit('_',1)[1]))
        if not match and actual is None and expected!=1: raise ValueError(f'need rank_regex for {f}')
        key=int(match[1]) if match else (actual if actual is not None else 0)
        check(actual is None or key==actual,'rank metadata mismatch')
        check(key not in files,f'duplicate rank {key}, select a single capture')
        files[key]=f
    check(expected>0 and set(files)==set(range(expected)),f'expected {expected} ranks, found {list(files)}')
    return dict(sorted(files.items()))

def profile(cfg,base,windows=None):
    """windows[rank] can contain phase bounds, weight spans, authoritative timeline partitions."""
    root=base/cfg['root']
    files=signatures(root,cfg['ranks'],cfg.get('rank_regex'))
    scale={'ns':1,'us':1000,'ms':1000000}[cfg.get('unit','us')]
    aliases={'start':'Start Time(us)','duration':'Duration(us)','type':'Type','core':'Accelerator Core',
             'shape':'Input Shapes','dtype':'Input Data Types','kernel':'Name','layout':'Input Formats'}
    aliases.update(cfg.get('columns',{}))
    flows=re.compile(cfg.get('communication_regex',r'hcom_|hccl|all_?gather|all_?to_?all|all_?reduce|reduce_?scatter|^broadcast(?:_|$)|moe.*(?:dispatch|combine)|^(?:send|recv)(?:_|$)'),re.I)
    mirror=re.compile(cfg['exclude_verified_regex']) if cfg.get('exclude_verified_regex') else None
    total,weighted,count,comm=Counter(),Counter(),Counter(),Counter()
    shapes=defaultdict(lambda:[0,0])
    ranks=[]
    excluded=0
    meters=defaultdict(lambda:defaultdict(lambda:[0.,0]))
    meter_keys=cfg.get('counters',['aic_mac_ratio','aic_scalar_ratio','aic_mte1_ratio','aic_mte2_ratio','aic_fixpipe_ratio','aiv_vec_ratio','aiv_mte2_ratio','aiv_mte3_ratio'])
    stage=defaultdict(Counter)
    truncated=0
    for rank,file in files.items():
        win=windows[rank] if windows is not None else {}
        bounds=win.get('phases',[])
        rank_ops=Counter()
        weights=sorted(win.get('weights',[]))
        for i,(a,b,w) in enumerate(weights):
            check(a<b and w>=0 and math.isfinite(w) and (i==0 or weights[i-1][1]<=a),'invalid weighting span')
        calc=[]; hcom=[]; by_comm=defaultdict(list)
        with file.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.reader(f)
            header=next(reader)
            ix={k:header.index(v) for k,v in aliases.items() if v in header}
            check({'start','duration','type'}<=ix.keys(),f'check columns {file}')
            idx=[(m,header.index(m)) for m in meter_keys if m in header]
            for line,row in enumerate(reader,2):
                if not row: continue
                check(len(row)==len(header),f'{file} line {line} wrong column count')
                op=row[ix['type']].strip()
                core=row[ix['core']].upper() if 'core' in ix else ''
                if mirror and mirror.search(op): excluded+=1; continue
                a=ns(row[ix['start']],scale)
                t=ns(row[ix['duration']],scale)
                check(t>=0,f'negative duration {file}:{line}')
                if not t:continue
                full=t
                end=a+t
                if bounds:
                    a=max(a,bounds[0][1]);end=min(end,bounds[-1][2])
                    t=end-a
                    if t<=0:continue
                is_comm='COMMUNICATION' in core or bool(flows.search(op))
                if 'native' in win:
                    from native_trace import kernel
                    kernel(win['native'],a,end,op,row[ix['shape']].strip(' "\t') if 'shape' in ix else '',is_comm)
                if is_comm:
                    hcom.append((a,a+t)); by_comm[op].append((a,a+t)); comm[op]+=t
                    continue
                calc.append((a,a+t))
                count[op]+=1;total[op]+=t
                rank_ops[op]+=t
                for phase,left,right in bounds:
                    if left<end and a<right:stage[phase][op]+=min(end,right)-max(a,left)
                if weights:
                    if cfg.get('weight_by_start'):
                        weighted[op]+=t*next((w for lo,hi,w in weights if lo<=a<hi),1)
                    else:weighted[op]+=t+sum((min(end,hi)-max(a,lo))*(w-1) for lo,hi,w in weights if lo<end and a<hi)
                if full!=t:truncated+=1
                else:
                    for meter,j in idx:
                        try:v=float(row[j])
                        except ValueError:continue
                        if not math.isfinite(v) or v<0:continue
                        c=meters[op][meter]
                        c[0]+=v*t;c[1]+=t
                    key=(op,)+tuple(row[ix[k]].strip(' "\t') if k in ix else '' for k in ['shape','dtype','kernel','layout'])
                    s=shapes[key];s[0]+=t;s[1]+=1
        check(calc or hcom,f'empty capture {file}')
        events=calc+hcom
        phases=win.get('phases') or [('首核至末核',min(a for a,b in events),max(b for a,b in events))]
        if not bounds:stage[phases[0][0]].update(rank_ops)
        check(all(p[2]==q[1] for p,q in zip(phases,phases[1:])),'phase gap or overlap')
        raw_calc=union(calc);raw_comm=union(hcom)
        busy=length(union(raw_calc+raw_comm),phases[0][1],phases[-1][2])
        comp_ns=length(raw_calc,phases[0][1],phases[-1][2]);comm_ns=length(raw_comm,phases[0][1],phases[-1][2])
        overlap=comp_ns+comm_ns-busy
        four=[comp_ns-overlap,overlap,comm_ns-overlap,phases[-1][2]-phases[0][1]-busy]
        check(min(four)>=0,'invalid overlap')
        if 'parts' in win:
            parts=win['parts']
            check(len(parts)==3,'need compute, exposed communication, idle')
            series=[union(v) for v in parts]
            check(sum(length(v,phases[0][1],phases[-1][2]) for v in series)==length(union(sum(series,[])),phases[0][1],phases[-1][2]),'overlapping exclusive partitions')
            slices={k:[length(v,l,r) for v in series] for k,l,r in phases}
        else: slices=partition(calc,hcom,phases)
        check(len(slices)==len(phases) and all(r>=l and abs(sum(slices[k])-(r-l))<=1000 for k,l,r in phases),f'unclosed stage totals {rank} {[(k,r-l,sum(slices[k])-(r-l)) for k,l,r in phases]}')
        # Split the exposed union only. Concurrent collectives share a separate bin.
        exposed=defaultdict(int)
        edges=[]
        for tag,seq in [('compute',union(calc)),*by_comm.items()]:
            for a,b in seq:edges.extend(((a,tag,1),(b,tag,-1)))
        if 'parts' not in win and by_comm:
            active=Counter();prev=phases[0][1]
            for at,tag,delta in sorted(edges):
                if at>prev and active and not active['compute']:
                    exposed[next(iter(active)) if len(active)==1 else '并发通信']+=at-prev
                active[tag]+=delta
                if active[tag]==0:del active[tag]
                prev=at
            check(sum(exposed.values())==sum(v[1] for v in slices.values()),'unclosed communication')
        ranks.append({'kernel_intervals_ms':dict(zip(['compute_only','both','comm_only','idle'],[t/1e6 for t in four])),'rank':rank,'exposed_ms':{k:t/1e6 for k,t in exposed.items()},'operators_ms':{k:v/1e6 for k,v in rank_ops.items()},'source':str(file.relative_to(root)),'phases_ms':{k:[v/1e6 for v in vs] for k,vs in slices.items()},
                      'span_ms':(phases[-1][2]-phases[0][1])/1e6,'weighted':bool(weights),'bounds_ns':phases,'weights':weights})
    check(all(r['span_ms']>0 for r in ranks),'empty device time window')
    names=list(ranks[0]['phases_ms'])
    check(all(list(r['phases_ms'])==names and r['weighted']==ranks[0]['weighted'] for r in ranks),'rank scopes differ')
    average={k:[st.mean(r['phases_ms'][k][i] for r in ranks) for i in range(3)] for k in names}
    def ranking(times):
        denom=sum(times.values())
        return [{'op':op,'ms':v/len(files)/1e6,'share':v/denom} for op,v in times.most_common()] if denom else []
    return dict(label=cfg['label'],scope=cfg['scope'],ranks=ranks,phases_ms=average,window_ms=st.mean(r['span_ms'] for r in ranks),
        slow_rank=max(ranks,key=lambda r:r['span_ms'])['rank'],timing=cfg.get('timing','每卡 CSV 时间区间并集'),excluded=excluded,
        phase_ranking={k:ranking(v) for k,v in stage.items()},partial_calls=truncated,ranking=ranking(total),calls=dict(count),comm_kernel_ms={k:v/len(files)/1e6 for k,v in comm.items()},
        counters={op:{m:dict(value=s/t,coverage=t/total[op]) for m,(s,t) in agg.items() if t} for op,agg in meters.items()},
        weighted=ranking(weighted),weight_note=cfg.get('weight_note',''),
        shapes=[dict(zip(['op','shape','dtype','kernel','layout'],key),n=n,ms=v/n/1e6) for key,(v,n) in shapes.items()])
