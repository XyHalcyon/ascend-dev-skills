"""Validate findings without desktop libraries. Render a plain evidence-based field report."""
from core import *
def check(f,r):
    guard(isinstance(r.get('title'),str) and r['title'].strip(),'report title')
    topics=set();refs=[]
    def verify(item):
        keys=item['refs']
        guard(isinstance(keys,list) and keys and set(keys)<=set(f),'unknown evidence keys')
        refs.append(keys)
    for x in r['findings']:
        verify(x)
        guard(x['kind'] in ('实测','推断','条件测算','证据不足') and x['text'].strip() and x['title'].strip(),'finding')
        if x['kind']=='条件测算':guard(x.get('formula') and x.get('assumption'),'assumptions')
        guard(x['axis'] in ('scope','framework','communication','operator','hardware','request','summary'),'unknown axis')
        topics.add(x['axis'])
    guard({'scope','summary'}<=topics,'scope and summary required')
    if any('sequence' in v for v in f.values()):guard({'framework','operator','communication'}<=topics,'three dimensions required')
    if 'hardware' in topics:guard(any('ideal_gap_ms' in v for v in f.values()),'hardware data absent')
    if 'request' in topics:guard(any('residual_ms' in v for v in f.values()),'service data absent')
    for x in r.get('options',[]):
        verify(x)
        guard(all(x[q].strip() for q in ('name','scope','benefit','risk')),'incomplete direction')
        guard(x['basis'] in ('未量化','条件测算','局部实测','请求实测'),'invalid basis')
        if x['basis']=='条件测算':guard(x.get('formula'),'missing sensitivity calculation')
        if x['basis']=='请求实测':
            guard(any(f[k].get('request_saving') is not None for k in x['refs']),'missing service test')
        if x['basis']=='局部实测':
            guard(any('paired_saving' in (f[k].get('observed') or {}) or f[k].get('pairs') or f[k].get('replay') for k in x['refs']),'missing local comparison')
    return refs
def publish(out,f,r):
    refs=check(f,r);out.mkdir(exist_ok=False)
    lines=['# '+r['title']]
    for k,v in f.items():
        if 'mean_s' in v:
            lines.append(f"正式服务样本 {v['n']} 次，均值 {v['mean_s']:.3f} 秒，中位数 {v['median_s']:.3f} 秒。")
        if 'category_ms' in v:
            lines.append(f"{k.split('.')[0]} 每卡设备窗口 {v['total_ms']/1000:.3f} 秒。")
    for axis,title in [('scope','分析范围'),('framework','推理框架'),('communication','多卡通信'),('operator','计算算子'),('hardware','硬件效率'),('request','请求耗时'),('summary','综合判断')]:
        group=[x for x in r['findings'] if x['axis']==axis]
        if not group:continue
        lines.append('## '+title)
        for x in group:
            lines.extend(['### '+x['title'],x['kind']+'　'+x['text']])
            if x.get('formula'):lines.append(x.get('assumption','')+'　'+x['formula'])
    for k,v in f.items():
        if 'before' in v and v.get('review'):
            j=v['review'];lines.extend(['### '+k+'　'+j['decision'],j['reasoning']+' '+j['contrary']+' '+j['limit']])
        if 'conditional_request_reduction' in v:
            lines.append(f"条件测算　{v['basis']}　净节省 {v['net_ms']:.3f} ms，服务耗时降幅 {v['conditional_request_reduction']:.2%}。")
    if r.get('options'):lines.append('## 优化方向与适用边界')
    for x in r.get('options',[]):
        lines.extend(['### '+x['name'],x['scope']+'。'+x['basis']+'　'+x['benefit']+' '+x.get('formula','')+' '+x['risk']])
    if r.get('limits'):lines.append(r['limits'])
    (out/'report.md').write_text('\n\n'.join(lines)+'\n')
    put(out/'facts.json',f);put(out/'review.json',r);put(out/'references.json',refs)
    put(out/'index.json',{p.name:digest(p) for p in out.iterdir()})
