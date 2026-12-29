"""Architecture-explicit streaming benchmark adapter. All timestamps in seconds."""
import json,math
from statistics import mean
from collections import defaultdict
from numeric import val,check

def language(cfg,base):
    m=cfg['language'];h=cfg['hardware'];groups=defaultdict(list)
    check(h.get('generation') and h.get('name') and h.get('cards',0)>=0,'device identity')
    check(m.get('model') and m.get('framework') and m.get('attention') and m.get('ffn') and m.get('parallel'),'model and parallel config')
    versions=cfg['versions']
    if h.get('peaks') or h.get('bandwidth_GBs'):
        check(h.get('scope')=='per_device' and h['name']!=h['generation'],'need SKU and per-device units')
    seen=set()
    for line in (base/m['trace']).read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():continue
        r=json.loads(line)
        if r.get('warmup') or r.get('phase','benchmark') not in ('formal','benchmark'):continue
        version=r.get('version',versions[0] if len(versions)==1 else None)
        check(version in versions,'tag trace with version')
        uid=(version,r['run'],r['id'])
        check(uid not in seen and type(r['ok'])==bool,'duplicate request or missing status')
        seen.add(uid)
        a,b=val(r['start_s'],True),val(r['end_s'])
        check(b>a,'nonpositive request')
        if r['ok']:
            f=val(r['first_s'],True);last=val(r['last_s'],True);k=r['output_tokens']
            check(type(k)==int and k>0 and a<=f<=last<=b and (k>1 or f==last),'token sequence')
            check(type(r['input_tokens'])==int and r['input_tokens']>0,'input tokens')
            if r.get('token_times_s'):
                ts=r['token_times_s']
                check(len(ts)==k and ts==sorted(ts) and ts[0]==f and ts[-1]==last,'invalid token timestamps')
                r['itl']=[u-t for t,u in zip(ts,ts[1:])]
            r.update(ttft=f-a,decode=last-f,finish=b-last,e2e=b-a,tpot=(last-f)/(k-1) if k>1 else None)
        groups[(version,r['run'])].append(r)
    def dist(v):
        v=sorted(v)
        return [v[math.ceil(len(v)*p)-1] if len(v)>=round(1/(1-p)) else None for p in (.5,.9,.95,.99)] if v else [None]*4
    out=[]
    for (version,load),rows in groups.items():
        k=load if len(versions)==1 else version+' / '+load
        rr=[r for r in rows if r['ok']];check(rr,'run with no successes')
        window=max(r['end_s'] for r in rows)-min(r['start_s'] for r in rows)
        times={f:dist([r[f] for r in rr if r[f]!=None]) for f in ('e2e','ttft','tpot')}
        if any(r.get('itl') for r in rr):times['itl']=dist([t for r in rr for t in r.get('itl',[])])
        means=[mean(r[f] for r in rr) for f in ('ttft','decode','finish')]
        check(abs(sum(means)-mean(r['e2e'] for r in rr))<1e-7,'closure')
        out.append(dict(run=k,version=version,load=load,n=len(rr),errors=len(rows)-len(rr),seconds=window,output_tps=sum(r['output_tokens'] for r in rr)/window,
            p=times,means=means,input=mean(r['input_tokens'] for r in rr),output=mean(r['output_tokens'] for r in rr),
            itl_n=sum(len(r.get('itl',[])) for r in rr),tpot_n=sum(r['tpot'] is not None for r in rr)))
    check(out,'empty benchmark')
    result=dict(runs=out,config=m)
    if m.get('routing_trace'):
        by_group=defaultdict(dict)
        for line in (base/m['routing_trace']).read_text().splitlines():
            if not line.strip():continue
            z=json.loads(line);key=(z['batch'],z['layer'])
            check(z['rank'] not in by_group[key],'duplicate EP shard')
            by_group[key][z['rank']]=val(z['tokens'],True)
        groups=[]
        for (batch,layer),row in by_group.items():
            check(set(row)==set(range(m['ep'])),'incomplete expert group')
            if sum(row.values()):groups.append(dict(batch=batch,layer=layer,counts=[row[i] for i in range(m['ep'])],ratio=max(row.values())/mean(row.values())))
        check(groups,'empty routing trace')
        worst=max(groups,key=lambda v:v['ratio'])
        result['routing']=groups
        m=dict(m,expert_tokens=worst['counts'])
        result['config']=m
    if m.get('expert_tokens'):
        v=[val(y,True) for y in m['expert_tokens']]
        check('MoE' in m['ffn'] and len(v)==m['ep'] and mean(v)>0,'expert group')
        result['skew']=max(v)/mean(v)
    if m.get('cache'):
        b=m['cache']
        check(b.get('layout') and b.get('source'),'actual cache layout required')
        result['kv_bytes']=math.prod(val(b[k]) for k in ('local_layers','resident_tokens','bytes_per_token_layer'))
    return result

def chapter(c,n):
    x=c.x;L=x['language'];m=L['config'];R=L['runs'];h=x['hardware']
    t,g,tab,sub=c.t,c.g,c.tab,c.sub
    def ms(v):return '—' if v is None else f'{v*1000:.2f}'
    if n==1:
        t(f"{m['model']} · {m['framework']} · {m['parallel']} · {m['attention']} · {m['ffn']} · {h['generation']} / {h.get('topology','拓扑未提供')}")
        g('pipeline','流式推理的请求路径',[('服务端','接收与排队',['请求入队','批次调度'],True),(h['name']+(' × '+str(h['cards']) if h['cards'] else ''),'Prefill',['输入序列',m['attention']],False),('客户端','首个 token',['首包到达','记录 TTFT'],True),(h['name']+(' × '+str(h['cards']) if h['cards'] else ''),'Decode',[m['ffn'],'逐步生成'],False),('客户端','响应收尾',['末 token','请求结束'],True)])
        tab(['负载','成功 / 失败','均输入 / 输出','输出 token/s','P95 请求 / ms'],[[r['run'],f"{r['n']} / {r['errors']}",f"{r['input']:.1f} / {r['output']:.1f}",f"{r['output_tps']:.2f}",ms(r['p']['e2e'][2])] for r in R])
    elif n==2:
        t('每组独立计时，剔除预热。吞吐用成功输出 token 数除以首发至末次结束的时间，窗口包含失败请求。')
    elif n==3:
        sub('3.1　首 token 与逐 token 时延')
        g('bars','请求均值分解（秒）',[(r['run'],r['means']) for r in R],['首 token 前','首至末 token','响应收尾'],' 秒')
        tab(['负载','指标 / ms','样本数','P50','P90','P95','P99'],[[r['run'],k.upper(),r.get(k+'_n',r['n']),*map(ms,v)] for r in R for k,v in r['p'].items()])
        t('TTFT 包含排队、预填充和传输。TPOT 按首末 token 间隔除以后续 token 数，单 token 请求不参与。分位数取最近上秩，观测不足时不列尾部分位数。吞吐窗口包含失败请求。')
        for r in R:
            v=r['means'];j=v.index(max(v))
            t(r['run']+' 的平均请求时间中，'+['首 token 前','生成后续 token','响应收尾'][j]+f'占 {v[j]/sum(v):.1%}。'+['需用服务端排队与 Prefill 标记区分来源。','输出长度固定时，逐步节省会随解码次数累计。','末 token 返回后仍存在交接开销。'][j])
        sub('3.2　模型结构与设备负载')
        if L.get('routing'):
            w=max(L['routing'],key=lambda a:a['ratio'])
            t(f"同批同层共 {len(L['routing'])} 组，最大偏差出现在批次 {w['batch']}、层 {w['layer']}。下图展示该组。")
        if 'skew' in L:
            g('bars','同一层、同一批次各专家并行分片的路由量',[(f'EP {i}',[v]) for i,v in enumerate(m['expert_tokens'])],['路由 token 数'])
            t(f"最忙分片处理量是均值的 {L['skew']:.2f} 倍。同步完成时间还受专家计算和 Dispatch、Combine 到达时差影响。")
        if 'kv_bytes' in L:t(f"根据 {m['cache']['layout']} 的实际本地布局，单卡 KV 有效载荷为 {L['kv_bytes']/2**20:.2f} MiB，未计分页、元数据及预留。")
    elif n==4:

        c.equation([('端到端耗时','T_e2e = T_first + T_gen + T_end'),('逐词元生成','T_gen = ( N_out − 1 ) × t_token')],
            ['端到端参数','含义与单位','生成参数','含义与单位'],
            [['T_e2e','请求发出到响应结束（秒）','N_out','实际输出 token 数'],
             ['T_first','首个有效 token 到达前的耗时（秒）','t_token','首末 token 间平均间隔（秒/token）'],
             ['T_gen','首末 token 到达时间差（秒）','T_gen','仅一个 token 时取零，TPOT 缺失'],
             ['T_end','末 token 后的收尾时间（秒）','','']])
        t('按单请求计算后再求均值。')
        for j in range(0,len(R),4):
            batch=R[j:j+4]
            keys=['首 token 前','首至末 token','响应收尾']
            focus=max(range(3),key=lambda i:sum(r['means'][i] for r in batch))
            g('request_mix','客户端耗时构成，条内标注'+keys[focus]+'的占比。',[(r['run'],r['means']) for r in batch],keys,focus)
            c.exhibit_table('stages',['阶段 / 秒']+[r['run'] for r in batch],[[k,*[f"{r['means'][i]:.5f}" for r in batch]] for i,k in enumerate(keys)]+[['端到端',*[f"{sum(r['means']):.5f}" for r in batch]]],[4.6]+[12.3/len(batch)]*len(batch))
        if L.get('skew'):
            t('专家并行的最大分片负载只说明计算量分布。量化调度收益还需同批次的路由、专家计算和合并完成时刻，避免将负载偏差直接折算为请求收益。')
        if L.get('kv_bytes'):
            t('缓存占用反映可容纳的上下文规模。只有结合每步实际读取量、缓存命中和设备带宽，才能判断降低 KV 精度能否缩短 Decode。')
        return False
    return True
