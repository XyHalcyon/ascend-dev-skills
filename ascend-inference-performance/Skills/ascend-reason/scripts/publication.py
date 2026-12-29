"""Render arithmetic directly from the same evidence used to audit each interpretation."""
from core import *
from docx import Document
from docx.shared import Pt,Cm,RGBColor
from docx.oxml import OxmlElement as xml
from docx.oxml.ns import qn
from figures import Figure

def fmt(x,pattern='.2f'):return '—' if x is None else format(x,pattern)
def publish(out,f,review):
    from io import BytesIO
    doc=Document();sec=doc.sections[0];sec.page_width=Cm(21);sec.page_height=Cm(29.7)
    sec.left_margin=sec.right_margin=Cm(2.0);sec.top_margin=sec.bottom_margin=Cm(1.85)
    for tag,size in [('Normal',10.5),('Heading 1',16),('Heading 2',12),('Title',21)]:
        s=doc.styles[tag];s.font.name='Arial';s.font.size=Pt(size)
        s.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
        s.paragraph_format.space_after=Pt(6);s.paragraph_format.line_spacing=1.15
    footer=sec.footer.paragraphs[0];footer.alignment=2
    x=xml('w:fldSimple');x.set(qn('w:instr'),'PAGE');footer._p.append(x)
    citations=[];images={};seen=set()
    def cite(keys):
        guard(keys and set(keys)<=set(f),'invalid refs '+str(keys));citations.append(list(keys))
    def text(t):
        guard(isinstance(t,str) and t.strip(),'empty finding');return doc.add_paragraph(t)
    chapters=[]
    def section(t,new=True):
        chapters.append(t)
        p=doc.add_heading(f'{len(chapters):02d}　'+t,1);p.paragraph_format.page_break_before=new
    def note(t):
        p=text(t);r=p.runs[0];r.font.size=Pt(9);r.font.color.rgb=RGBColor.from_string('465F71')
    def table(h,rows,widths=None):
        if not rows:return
        t=doc.add_table(rows=0,cols=len(h));t.autofit=False
        widths=widths or [1]*len(h)
        for col,w in zip(t.columns,widths):col.width=Cm(17*w/sum(widths))
        for i,row in enumerate([h]+rows):
            guard(len(row)==len(h),'column count')
            tr=t.add_row();pr=tr._tr.get_or_add_trPr();pr.append(xml('w:cantSplit'))
            if not i:pr.append(xml('w:tblHeader'))
            for j,(cell,value) in enumerate(zip(tr.cells,row)):
                sh=xml('w:shd');sh.set(qn('w:fill'),'164562' if not i else ('E8F2F5' if i%2 else 'F4F7FA'))
                cell._tc.get_or_add_tcPr().append(sh)
                p=cell.paragraphs[0];p.paragraph_format.space_before=Pt(4);p.paragraph_format.space_after=Pt(4)
                r=p.add_run(str(value));r.font.size=Pt(9.5)
                if not i:r.bold=True;r.font.color.rgb=RGBColor.from_string('FFFFFF')
    def chart(img,label,refs):
        cite(refs);n=len(images)+1;images['figure%d.png'%n]=img.getvalue()
        doc.add_picture(img,width=Cm(16.9));doc.paragraphs[-1].paragraph_format.keep_with_next=True
        note('图 '+str(n)+'　'+label)
    def explain(axis):
        for i,b in enumerate(review['findings']):
            if b['axis']!=axis:continue
            seen.add(i);cite(b['refs'])
            guard(b['kind'] in ('实测','推断','条件测算','证据不足'),'kind')
            if b['kind']=='条件测算':guard(b.get('formula') and b.get('assumption'),'missing assumptions')
            doc.add_heading(b['title'],2)
            text(b['text'])
            if b.get('formula'):note('条件测算　'+b['assumption']+'　'+b['formula'])
    def pick(prop):return [(k,r) for k,r in f.items() if prop in r]
    def label(k):return k.split('.')[0]
    def pathrows(prefix):return [(k,r) for k,r in pick('label') if label(k)==prefix]
    doc.add_heading(review['title'],0)
    axes={b['axis'] for b in review['findings']}
    guard({'scope','summary'}<=axes,'need scope and summary')
    if pick('sequence'):guard({'framework','operator','communication'}<=axes,'need three axes')
    section('分析范围与主要发现',False)
    explain('scope')
    identities=[(k,v) for k,v in pick('identity') if 'category' in v and 'status' in v]
    if identities:
        cite([k for k,_ in identities])
        note('环境记录　'+'　'.join(str(r.get('identity') or '未识别')+'（'+('已匹配' if r['status']=='matched' else str(r['status']))+'）' for k,r in identities))
    for k,r in pick('mean_s'):
        cite([k]);doc.add_heading('正式服务样本',2)
        table(['样本数','排除预热','均值（秒）','中位数（秒）','范围（秒）'],[[r['n'],r['excluded_warmups'],fmt(r['mean_s']),fmt(r['median_s']),' ～ '.join(fmt(x) for x in r['range_s'])]],[1,1.2,1.3,1.5,2])
    rows=[];keys=[]
    for k,r in pick('category_ms'):
        keys.append(k);z=r['category_ms']
        rows.append([label(k),*[fmt(z[q]/1000,'.3f') for q in ['compute_ms','exposed_ms','idle_ms']],fmt(r['total_ms']/1000,'.3f')])
    if keys:
        cite(keys);doc.add_heading('设备窗口构成（每卡均值，秒）',2)
        table(['采集','计算','通信暴露','空闲','窗口合计'],rows)
        note('计算与通信重叠的时间归入计算。窗口时间按卡取均值，不能作为完整服务耗时。')
    if pick('sequence'):
        for k,v in pick('sequence'):
            prefix=label(k);rows=pathrows(prefix)
            section('执行路径与计算热点 · '+prefix)
            cite([k]+[a for a,_ in rows])
            text(f"覆盖 {v['rank_count']} 个设备进程。按相同路径汇总，累计时间为实际次数与路径均时的乘积。")
            table(['执行路径','次数','均时（ms）','累计（秒）','窗口占比'],[[z['label'],z['n'],fmt(z['mean_ms']),fmt(z['n']*z['mean_ms']/1000,'.3f'),fmt(z['window_share'],'.2%')] for _,z in rows],[2,0.75,1.2,1.2,1.1])
            selected=sorted(rows,key=lambda x:-x[1]['window_share'])[:6]
            bars=[('',z['label'],[z[t] for t in ('compute_ms','exposed_ms','idle_ms')]) for _,z in selected]
            chart(Figure().breakdown(bars,['计算','通信暴露','空闲'],True),'按窗口贡献选取路径，显示每次执行的平均时间（毫秒）',[a for a,_ in selected])
            rank=[];refs=[]
            for a,z in selected:
                op=f.get(a+'.ops',{}).get('top',[])
                if op:
                    refs.append(a+'.ops');rank.append([z['label'],op[0][0],fmt(op[0][1]),fmt(op[0][2],'.1%')])
            if refs:
                cite(refs);table(['路径','首位算子','每次累计（ms）','核时占比'],rank,[1.4,2,1.3,1])
                note('占比分母为该路径内非通信核累计耗时，核并发可能使总和大于设备计算时间。')
    if pick('rankings'):
        section('设备窗口内的主要计算算子')
        note('各场景分别按实际参与的设备进程数取均值。核时占比按该场景全部非通信核的累计时间计算，不能直接换算为服务耗时占比。')
        for k,r in pick('rankings'):
            cite([k]);doc.add_heading(label(k),2)
            top=r['rankings'][:6]
            table(['算子类型','每卡调用次数','每卡核时（秒）','核时占比'],[[x['op'],fmt(x['calls_per_rank'],'.1f'),fmt(x['ms_per_rank']/1000,'.3f'),fmt(x['share'],'.2%')] for x in top],[2.4,1.35,1.55,1.05])
            note(f"以上 {len(top)} 类合计占 {sum(x['share'] for x in top):.2%}。每卡非通信核累计用时 {r['noncomm_ms']/1000:.3f} 秒。")
    if axes&{'framework','communication','operator'}:
        section('性能瓶颈与剩余空间')
        for axis in ('framework','communication','operator'):explain(axis)
    points=pick('ideal_gap_ms')
    if points:
        section('硬件效率与理论参照')
        aliases={}
        for name,item in pick('links'):
            cite([name])
            aliases.update({geo:trace for trace,geo in item['links'].items() if geo})
        groups=defaultdict(list)
        for k,r in points:groups[(r['precision'],r['cap'],r['bandwidth'],r.get('unit'))].append((k,r))
        for (prec,cap,bw,unit),rows in groups.items():
            rows.sort(key=lambda kv:(kv[1]['op'],kv[1]['trace'],-kv[1]['calls']*kv[1]['ms']))
            cite([k for k,_ in rows])
            note(prec+'　'+('工程参考，未作为现场核定值。' if any(r['reference_only'] for k,r in rows) else '仅使用可核验的参数。')+f"　算力 {fmt(cap)} {unit or ''}，带宽 {fmt(bw)} GB/s。缺少的参数用横线表示。")
            if cap and bw:
                families=list(dict.fromkeys(r['op'] for k,r in rows))
                for j in range(0,len(families),3):
                    chunk=[(k,r) for k,r in rows if r['op'] in families[j:j+3]]
                    chart(Figure().roof_groups([dict(r,effective_T=r['business'],family=r['op']) for k,r in chunk],cap,bw,unit or 'TFLOPS'),'按主张量逻辑流量估算的 Roofline。每个点对应一组实测算子形状。',[k for k,_ in chunk])
            table(['采集','算子','调用数','均时 ms','有效算力','峰值占比','理论最短 ms'],[[aliases.get(r['trace'],r['trace']),r['op'],r['calls'],fmt(r['ms'],'.3f'),fmt(r['business'],'.1f'),fmt(r['util'],'.1%'),fmt(r['ideal_ms'],'.3f')] for k,r in rows],[1.25,2.25,1,1.1,1.2,1.2,1.4])
            note('理论最短耗时取计算量除以峰值与逻辑流量除以带宽二者的较大值。分块重读、同步及非乘加运算使理论差额不能直接视为收益。')
        explain('hardware')
    if pick('residual_ms'):
        section('请求耗时模型与敏感性')
        text('请求耗时 = 已覆盖阶段耗时 + 未拆分时间。仅当同一请求的关键路径净缩短时，才按净节省时间除以原请求耗时计算降幅。')
        models=pick('residual_ms');cite([k for k,_ in models])
        if any(r['method']=='single_duration_conditional' for k,r in models):
            note('缺少阶段起止时间的记录仅取最长的单项时长。假设它位于同一服务计时范围内，余量由相减得到，不能归因于具体操作。')
        table(['样本','场景','步数','服务（秒）','已覆盖（秒）','余量（秒）'],[[r['case'],r['scenario'],r['steps'] or '—',fmt(r['service_ms']/1000,'.3f'),fmt(sum(r['phase_ms'].values())/1000,'.3f'),fmt(r['residual_ms']/1000,'.3f')] for k,r in models])
        fields=sorted({v for k,r in models for v in r['phase_ms']})
        if fields:note('覆盖字段　'+'、'.join(fields)+'。有相交区间时按并集计算，相交部分仅计一次。')
        for k,r in pick('conditional_request_reduction'):
            cite([k,r['request']]);text(f"条件测算　{r['basis'].rstrip('。')}。{f[r['request']]['case']} 的 {r['phase']} 耗时降低 {r['reduction']:.2%}，新增开销 {r['overhead_ms']:.2f} 毫秒，则净节省 {r['net_ms']:.2f} 毫秒，服务耗时降幅 {r['conditional_request_reduction']:.2%}。")
        explain('request')
    if pick('before'):
        section('受控实验与判断更新')
        for k,r in pick('before'):
            cite([k]+r['refs']);j=r.get('review',{})
            doc.add_heading(k.split('.',1)[-1]+'　'+j.get('decision','尚待核验'),2)
            text(r['before']);obs=r.get('observed',{})
            if 'paired_saving' in obs:
                note(f"共 {obs['n']} 对，候选更快 {obs['wins']} 对。中位数降幅 {obs['median_reduction']:.2%}，配对节省中位数 {obs['paired_saving']:.4f} {r.get('unit','')}。")
                if obs.get('conditional_net_once') is not None:note(f"条件测算　按单次成本代理 {obs['cost_proxy']:.4f} {r.get('unit','')} 扣减后，净节省 {obs['conditional_net_once']:.4f} {r.get('unit','')}。")
                if obs.get('net_range_with_observed_copy'):
                    lo,hi=obs['net_range_with_observed_copy']
                    note(f"保持配对节省中位数不变，仅把复制成本换成实测最大值和最小值，单次净节省范围为 {lo:.4f} 至 {hi:.4f} ms。负值表示更慢。")
            if j:text(j['reasoning']+' '+j['contrary']+' '+j['limit'])
    section('综合评估与优化方向')
    explain('summary')
    items=review.get('options',[])
    if items:
        for row in items:
            cite(row['refs'])
            if row['basis']=='条件测算':guard(row.get('formula'),'missing calculation')
            guard(row['basis'] in ('局部实测','条件测算','未量化','请求实测'),'invalid benefit')
            if row['basis']=='请求实测':
                guard(any(f[k].get('request_saving') is not None for k in row['refs']),'unverified service saving')
        table(['优化方向','依据及适用场景','收益性质与范围','主要限制'],[[r['name'],r['scope'],r['basis']+'　'+r['benefit']+' '+r.get('formula',''),r['risk']] for r in items],[1.1,1.55,1.55,1.35])
    if review.get('limits'):note(review['limits'])
    guard(len(seen)==len(review['findings']),'unused or unsupported finding')
    out.mkdir(exist_ok=False);doc.save(out/'report.docx')
    for file,b in images.items():(out/file).write_bytes(b)
    put(out/'facts.json',f);put(out/'review.json',review);put(out/'references.json',citations)
    put(out/'index.json',{p.name:digest(p) for p in out.iterdir()})
