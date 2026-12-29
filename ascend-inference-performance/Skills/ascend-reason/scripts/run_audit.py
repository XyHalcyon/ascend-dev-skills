"""Cross-check a live multi-skill ledger. No model, platform or task defaults."""
from core import *
def paths(record,folder,refs):
    root=Path(folder)
    ranks=record['ranks']
    guard(len(ranks)==len(read(root/'windows.json')),'window count')
    groups=defaultdict(list);seq=None;fixed=[[],[]]
    for r in ranks:
        i=r['rank'];f=root/('rank_'+str(i))/'steps.json'
        refs[str(f)]=digest(f)
        rows=read(f);ph=f.with_name('intervals.json');refs[str(ph)]=digest(ph)
        stages=read(ph)['phases']
        guard(len(stages)==len(rows)+2 and rows,'phase length')
        guard(stages[0][1]==r['stages'][0]['bounds'][0] and stages[-1][2]==r['stages'][-1]['bounds'][1],'wrong capture window')
        guard(all(a<b and (not j or stages[j-1][2]==a) for j,(_,a,b) in enumerate(stages)),'stage boundaries')
        ids=[x['path'] for x in rows]
        if seq is None:seq=ids
        guard(seq==ids,'heterogeneous rank paths, report separately')
        for j,x in enumerate(rows,1):
            parts=x['parts_ms'];elapsed=(stages[j][2]-stages[j][1])/1e6
            guard(x['rank']==i and x['step']==j and len(parts)==3 and min(parts)>=0 and abs(sum(parts)-elapsed)<.002,'invalid step accounting')
            groups[x['path']].append(parts)
        for j in [0,-1]:fixed[j].append((stages[j][2]-stages[j][1])/1e6)
    data=[]
    for k,n in Counter(seq).items():
        c,e,z=[st.fmean(t) for t in zip(*groups[k])]
        data.append(dict(path=k,count=n,compute=c,exposed=e,idle=z,mean_ms=c+e+z))
    before,after=map(st.fmean,fixed)
    guard(abs(before+after+sum(x['count']*x['mean_ms'] for x in data)-record['window'])<.05,'inconsistent total')
    return dict(sequence=seq,groups=data,pre_ms=before,post_ms=after)

def audit(a):
    book,fp=load(a.book,'ledger')
    refs={'ledger':fp};lines=['# 推理实机验证','','服务请求、设备采集及独立实验分别计时。各组数据只适用于本次输入和配置。']
    tab=dict(a.capture)
    guard(len(tab)==len(a.capture) and all(k in book['records'] and book['inputs'][k]['kind']=='device' for k in tab),'unknown or duplicate trace')
    guard(all(v['verified'] for v in book['relationships']['catalog_links']),'unresolved identity')
    stats={}
    for k,d in book['records'].items():
        if k not in book['inputs']:continue
        kind=book['inputs'][k]['kind']
        if kind=='inventory':
            x=d['knowledge']
            lines.extend(['',f"## 环境 · {k}",'',f"模型 {d['model'].get('name')}，分区 {x.get('variant')}。识别到 {len(d['environment']['devices'])} 个设备编号。解析 {x.get('framework_parsed')} 个源码文件，复用 {x.get('framework_reused')} 个。"])
        elif kind=='service':
            rows=d.get('formal_rows',[])
            if not rows:continue
            lines.extend(['',f"## 服务 · {k}",'',f"正式记录 {len(rows)} 条，预热 {d.get('warmups',0)} 条。计时字段为 {d.get('scope')}。",'','|样本|场景|请求时长（秒）|请求步数|耗时（秒）|峰值显存（MB）|','|---|---|---:|---:|---:|---:|'])
            for r in rows:
                o=r.get('observed',{})
                lines.append(f"|{r['case']}|{r['scenario']}|{o.get('duration','—')}|{o.get('steps_requested','—')}|{r['seconds']:.3f}|{r.get('memory_mb','—')}|")
        elif kind=='device':
            lines.extend(['',f"## 设备采集 · {k}",'',f"{d['count']} 个 Rank 的平均设备窗口为 {d['window']/1000:.3f} 秒。以下算子占比以非通信核累计时间为分母。",'','|算子类型|每卡累计（毫秒）|占比|','|---|---:|---:|'])
            for r in d['ranked'][:5]:lines.append(f"|{r['op']}|{r['ms']:.2f}|{r['share']:.2%}|")
            if k in tab:
                x=stats[k]=paths(d,tab[k],refs)
                lines.extend(['',f"按 {len(x['sequence'])} 步统计，步前、步后设备时间分别为 {x['pre_ms']:.2f}、{x['post_ms']:.2f} 毫秒。各列为每卡单步均值。",'','|实际路径|步数|计算 ms|通信暴露 ms|空闲 ms|合计 ms|','|---|---:|---:|---:|---:|---:|'])
                for g in x['groups']:lines.append('|{path}|{count}|{compute:.2f}|{exposed:.2f}|{idle:.2f}|{mean_ms:.2f}|'.format(**g))
        elif kind=='trial' and d.get('query',{}).get('paired_iterations'):
            lines.extend(['',f"## 合成输入专项 · {k}",'','单设备事件计时中位数。两种布局均在计时前准备。未计入权重重排代价。',''])
            groups=defaultdict(dict)
            for x in d['rows']['events']:
                guard(x['sample_count']==len(x['raw_ms'])==d['query']['paired_iterations'] and st.median(x['raw_ms'])==x['device_ms'],'event mismatch')
                bind(groups[x['source_shape']],x['variant'],x)
            for shape,vs in groups.items():
                if not all(v['check'] for v in vs.values()):
                    lines.append('- '+shape+' 校验失败，排除。');continue
                u,v=vs['transpose_view'],vs['contiguous']
                win=sum(b<a for a,b in zip(u['raw_ms'],v['raw_ms']))
                lines.append(f"- {shape} · 转置视图 {u['device_ms']:.3f} ms，连续布局 {v['device_ms']:.3f} ms，耗时变化 {v['device_ms']/u['device_ms']-1:+.2%}。连续布局在 {win}/{u['sample_count']} 对样本中耗时较短。")
            lines.extend(['','独立实验使用同形状合成张量。内核一致性和整次请求收益未经验证。重复拷贝可能命中缓存，逻辑吞吐不能代替显存带宽。'])
    freeze(a.out,'observation',dict(coverage=stats,checks=book['relationships']),refs)
    (Path(a.out)/'report.md').write_text('\n'.join(lines)+'\n')
def parser(sp):
    p=sp.add_parser('check-run',help='validate phase accounting against a live ledger')
    p.add_argument('book');p.add_argument('out');p.add_argument('--capture',nargs=2,action='append',default=[])
