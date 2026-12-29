"""Offline budget analysis. No task discovery outside named, signed packets."""
from core import *
from statistics import median,mean
from collections import defaultdict

def register(sp,cli):
    p=sp.add_parser('space')
    p.add_argument('out');p.add_argument('--use',nargs=2,action='append',required=True)
    cli['space']=build
    for cmd,fn in [("space-report",report),("space-check",check)]:
        p=sp.add_parser(cmd);p.add_argument("book");p.add_argument("out");cli[cmd]=fn
        if cmd=="space-report":p.add_argument("review")

def build(a):
    facts={}; refs={}
    for name,path in a.use:
        d,h=load(path)
        guard(re.fullmatch(r'[\w-]+',name) and name not in refs and h not in refs.values(),'duplicate/invalid input')
        refs[name]=h
        def add(key,**v):
            bind(facts,name+'.'+key,v)
        if 'series' in d:
            buckets=defaultdict(list)
            for r in d['series']:buckets[tuple(v['label'] for v in r['parts'])].append(r)
            if len(buckets)==1:profile(d,add)
            else:
                for i,b in enumerate(buckets.values()):
                    profile(dict(d,series=b,peers={'eligible':False,'scope':'heterogeneous subgroup only'}),lambda k,**v:bind(facts,name+'-group'+str(i)+'.'+k,v))
                add('partitions',count=len(buckets),note='different rank sequences; do not add subgroup averages')
        elif 'formal_rows' in d:
            import latency
            latency.measure(d,add)
            for j,r in enumerate(d['formal_rows']):
                obs=r.get('observed',{})
                add('request'+str(j),case=r['case'],scenario=r['scenario'],service_s=r['seconds'],observed=obs,version=r.get('version'))
            t=[r['seconds'] for r in d['formal_rows']]
            add('sample',n=len(t),mean_s=mean(t),median_s=median(t),range_s=[min(t),max(t)],excluded_warmups=len(d['warmups']) if isinstance(d['warmups'],list) else d['warmups'])
        else:extra(d,add)
    cross(facts)
    freeze(a.out,'observation',dict(facts=facts),refs)


def profile(d,add):
    series=d['series']; m=len(series)
    guard(m and len(set(x['rank'] for x in series))==m,'rank identity')
    labels=[x['label'] for x in series[0]['parts']]
    for s in series:
        guard([x['label'] for x in s['parts']]==labels,'heterogeneous paths: split compatible groups before pooling')
        end=None
        for x in s['parts']:
            l,h=x['bounds']
            guard((end is None or end==l) and min(x['parts'])>=0 and abs(sum(x['parts'])-(h-l)/1e6)<.001 and abs(sum(x['comm'].values())-x['parts'][1])<.001,'invalid partition')
            end=h
    total=mean(sum(sum(x['parts']) for x in s['parts']) for s in series)
    add('window',rank_count=m,mean_ms=total,sequence=labels,peer_basis=d.get('peers'),confirmed=[s.get('phases',{}).get('confirmed') for s in series])
    all_ops=Counter();cnt=Counter()
    for row in series:
        for part in row['parts']:
            all_ops.update(part.get('op_ms',{}));cnt.update(part.get('calls',{}))
    work=sum(all_ops.values())
    if work>0:
        add('hotspots',noncomm_ms=work/m,rankings=[dict(op=k,ms_per_rank=v/m,share=v/work,
            calls_per_rank=cnt[k]/m if k in cnt else None) for k,v in all_ops.most_common()],scope='kernel aggregate, not a wall-clock or service measurement')
    if all('dispatch' in x for r in series for x in r['parts']):
        fields=sorted(set.intersection(*(set(x['dispatch']) for r in series for x in r['parts'])))
        add('dispatch',labels=labels,dispatch_ms={k:[mean(r['parts'][i]['dispatch'][k] for r in series) for i in range(len(labels))] for k in fields})
    groups=defaultdict(list)
    for j,l in enumerate(labels):groups[l].append(j)
    for j,(label,pos) in enumerate(groups.items()):
        rows=[[s['parts'][i] for s in series] for i in pos]
        key='path'+str(j)
        rank=[[sum(x['parts']) for x in step] for step in rows]
        per=[mean(t) for t in zip(*rank)]
        compute=[mean(x['parts'][0] for x in step) for step in rows]
        idle=[mean(x['parts'][2] for step in rows for x in [step[i]]) for i in range(m)]
        exposed=mean(x['parts'][1] for step in rows for x in step)
        samples=list(map(mean,rank))
        add(key+'.variability',positions=pos,range_ms=[min(samples),max(samples)],median_ms=median(samples),first_ms=samples[0],
            subsequent_median_ms=median(samples[1:]) if len(samples)>1 else None,
            sensitivity_ms_per_ms=len(samples),window_points_per_ms=100*len(samples)/total,
            scope='one millisecond net on each occurrence of this path, device window only')
        add(key,label=label,n=len(rows),mean_ms=mean(per),step_ms=list(map(mean,rank)),compute_ms=mean(compute),idle_ms=mean(idle),exposed_ms=exposed,
            window_share=sum(map(mean,rank))/total,rank_mean_ms=per,rank_idle_ms=idle,
            rank_compute_ms=[mean(step[i]['parts'][0] for step in rows) for i in range(m)],
            equal_work_proxy_ms=mean(max(x['parts'][0] for x in step)-v for step,v in zip(rows,compute)),
            bottleneck_spread_ms=mean(max(t)-min(t) for t in rank))
        detail(rows,key,add,total)

def detail(rows,key,add,total):
    cells=sum(rows,[]);n=len(cells)
    times=Counter()
    for x in cells:times.update(x['op_ms'])
    if sum(times.values()):
        main=[]
        for op,v in times.most_common():
            if v<=0:continue
            main.append([op,v/n,v/sum(times.values()),sum(x['calls'].get(op,0) for x in cells)/n])
        add(key+'.ops',top=main[:10],types=len(main),kernel_ms=sum(times.values())/n,concurrency_gap_ms=sum(times.values())/n-mean(x['parts'][0] for x in cells))
    families=sorted(set().union(*(x['families'] for x in cells)))
    assigned=0.0
    for i,k in enumerate(families):
        group=defaultdict(list)
        for step in rows:
            sig=tuple((x['families'].get(k,{}).get('payload'),x['families'].get(k,{}).get('n')) for x in step)
            group[sig].append(step)
        for j,(sig,selected) in enumerate(group.items()):
            subset=sum(selected,[]);den=len(subset); t=Counter()
            for x in subset:t.update(x.get('timers',{}).get(k,{}))
            calls=sum(x['families'].get(k,{}).get('n',0) for x in subset)
            if not calls:continue
            wall=sum(x['families'].get(k,{}).get('wall',0) for x in subset)
            exp=sum(x['comm'].get(k,0) for x in subset)
            assigned+=exp
            guard(abs(t['elapsed']-t['wait']-t['transit']-t['residual'])<.01,'inconsistent timers')
            add(key+'.comm'+str(i)+'_'+str(j),collective=k,load=hashlib.sha256(encode(sig).encode()).hexdigest()[:12] if all(a for a,b in sig) else None,
                steps=len(selected),calls=calls/den,wall_ms=wall/den,covered=max(0,min(1,sum(x['families'][k]['wall']*(x['families'][k]['covered'] or 0) for x in subset if k in x['families'])/wall)) if wall else None,
                exposed_ms=exp/den,exposed_window_fraction=exp/len(rows[0])/total,
                timed=t['timed']/calls,peers=t['aligned']/calls,
                timed_ms={q:t[q]/den for q in ['wait','transit','residual']} if t['timed']==calls else None,
                mb=t['traffic_mb']/den if t['traffic_samples']==calls else None)
    remainder=sum(x["parts"][1] for x in cells)-assigned
    guard(remainder>=-1e-5,"double allocation")
    if remainder>1e-5:
        add(key+".comm_unallocated",steps=len(rows),exposed_ms=remainder/n,exposed_window_fraction=remainder/len(rows[0])/total,reason="shared or without attributable calls")
def extra(d,add):
    if 'roofline' in d:
        r=d['roofline'];add('basis',hardware=r['hardware'],conflicts=r['conflicts'],revision=r['revision'])
        for j,p in enumerate(r['points']):
            guard(p['ms']>0 and p['business']>0,'invalid measurement')
            if p.get('cap'):
                guard(p['cap']>0 and abs(p['business']/p['cap']-p['util'])<1e-5,'check consistent units')
            ideal=p.get('ideal_ms')
            add('point'+str(j),**{k:p.get(k) for k in ('trace','op','shape','precision','mode','ms','cap','bandwidth','intensity','ridge','business','util','ideal_ms','roof_ratio','above_roof','basis','calls','reference_only','unit','replay','ratio','logical_GBs')},ideal_gap_ms=p['ms']-ideal if ideal else None)
    elif 'links' in d and 'traces' in d:add('lineage',**d)
    elif 'resolution' in d:
        r=d['resolution'];add('identity',**{k:r.get(k) for k in ('identity','status','precision','category','device_binding','ceiling_gaps')})
    elif 'environment_summary' in d:add('environment',**d)
    elif 'coverage' in d:add('paths',**d['coverage'])
    elif 'inventory_verified' in d:add('formal',**d)
    elif 'events' in d.get('rows',{}):
        sets=defaultdict(dict)
        for e in d['rows']['events']:
            guard(e['check'] and len(e['raw_ms'])==e['sample_count'] and min(e['raw_ms'])>0,'trial quality')
            bind(sets[e['source_shape'],e['precision']],e['variant'],e)
        for j,((shape,precision),events) in enumerate(sets.items()):
            summary={k:dict(n=len(v['raw_ms']),median_ms=median(v['raw_ms']),span=[min(v['raw_ms']),max(v['raw_ms'])]) for k,v in events.items()}
            pairs=[]
            for k,u in events.items():
                for l,v in events.items():
                    if not {k,l}.issubset(d["query"].get("variants",[])):continue
                    if l<=k or not u['flops'] or u['flops']!=v['flops'] or not d['query'].get('paired_iterations'):continue
                    guard(len(u['raw_ms'])==len(v['raw_ms']),'invalid pairs')
                    dif=[a-b for a,b in zip(u['raw_ms'],v['raw_ms'])]
                    pairs.append(dict(first=k,second=l,first_faster=sum(x<0 for x in dif),ties=dif.count(0),median_first_minus_second_ms=median(dif)))
            add('trial'+str(j),trace=d['query']['trace'],scope=d['query']['scope'],operator=d['query']['operator'],shape=shape,precision=precision,variants=summary,pairs=pairs)
    else:raise ValueError('unsupported packet')

def cross(facts):
    groups=defaultdict(list)
    for k,v in list(facts.items()):
        if 'collective' in v and v['load']:
            groups[k.split('.')[0],v['collective'],v['load']].append(k)
        if 'variants' in v:
            for a in v['pairs']:
                b=v['variants'][a['second']]['median_ms']
                a['median_reduction_vs_second']=1-v['variants'][a['first']]['median_ms']/b
            v['point_candidates']=[j for j,p in facts.items() if 'ideal_gap_ms' in p and (p['precision'],p['trace'],p['shape'],p['op'])==(v['precision'],v['trace'],v['shape'],v['operator'])]
        if 'label' in v:
            v['idle_window_fraction']=v['idle_ms']*v['n']/facts[k.split('.')[0]+'.window']['mean_ms']
    for (name,family,sig),keys in groups.items():
        for i,k in enumerate(keys):
            for j in keys[i+1:]:
                x,y=facts[k],facts[j]
                delta={q:y[q]-x[q] for q in ['exposed_ms','wall_ms','calls']}
                if x['timed_ms'] and y['timed_ms']:
                    delta.update({q+'_ms':y['timed_ms'][q]-x['timed_ms'][q] for q in x['timed_ms']})
                bind(facts,k+'.vs.'+j.split('.',1)[1],dict(left=k,right=j,delta_right_minus_left=delta))

def report(a):
    from docx import Document
    from docx.shared import Pt,Cm,RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    data,h=load(a.book,'observation');facts=data['facts']
    r=read(a.review);guard(r['id']==h,'wrong evidence')
    doc=Document();sec=doc.sections[0];sec.page_width=Cm(21);sec.page_height=Cm(29.7)
    sec.left_margin=sec.right_margin=Cm(1.9);sec.top_margin=sec.bottom_margin=Cm(1.8)
    normal=doc.styles['Normal'];normal.font.size=Pt(10);normal.font.name='Arial'
    normal.element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
    normal.paragraph_format.space_after=Pt(6)
    doc.add_heading(r['title'],0)
    def table(rows):
        guard(1<len(rows) and 2<=len(rows[0])<=6,'table shape')
        t=doc.add_table(rows=0,cols=len(rows[0]))
        for i,row in enumerate(rows):
            guard(len(row)==len(rows[0]),'columns')
            tr=t.add_row();pr=tr._tr.get_or_add_trPr();pr.append(OxmlElement('w:cantSplit'))
            if not i:pr.append(OxmlElement('w:tblHeader'))
            for c,txt in zip(tr.cells,row):
                sh=OxmlElement('w:shd');sh.set(qn('w:fill'),'164562' if not i else ('E7F3F6' if i%2 else 'F5F8FA'));c._tc.get_or_add_tcPr().append(sh)
                p=c.paragraphs[0];p.paragraph_format.space_before=Pt(4);p.paragraph_format.space_after=Pt(4)
                run=p.add_run(str(txt));run.font.size=Pt(9)
                if not i:run.bold=True;run.font.color.rgb=RGBColor.from_string('FFFFFF')
    seen=set();used=set()
    for i,s in enumerate(r['sections']):
        guard(s['axis'] in ('framework','communication','operator','scope','summary'),'axis')
        seen.add(s['axis'])
        if i and s.get('break'):doc.add_page_break()
        doc.add_heading(s['title'],1)
        for b in s['blocks']:
            keys=b['refs'];guard(keys and all(k in facts for k in keys),'invalid references '+str(keys))
            used.update(keys)
            guard(b['kind'] in ('实测','条件测算','推断','证据不足') and b['text'].strip(),'claim')
            if b['kind']=='条件测算':guard(b.get('assumption') and b.get('formula'),'missing basis')
            p=doc.add_paragraph();rr=p.add_run(b['kind']+'  ');rr.bold=True;rr.font.color.rgb=RGBColor.from_string('087D79')
            p.add_run(b['text'])
            if 'table' in b:table(b['table'])
            if b.get('assumption'):doc.add_paragraph(b['assumption']+'  '+b.get('formula',''))
        if s['axis'] in ('framework','communication','operator'):
            guard(s.get('alternative') and s.get('limit'),'missing rival explanation or limit')
            doc.add_paragraph(s['alternative']);doc.add_paragraph(s['limit'])
    guard({'framework','communication','operator'}<=seen,'missing domain')
    guard({k.split('.')[0] for k in used}=={k.split('.')[0] for k in facts},'unreviewed input')
    out=Path(a.out);out.mkdir(exist_ok=False);doc.save(out/'report.docx')
    put(out/'review.json',r);put(out/'trace.json',{k:facts[k] for k in sorted(used)})
    put(out/'index.json',{p.name:digest(p) for p in out.iterdir()})
    check(a)

def check(a):
    out=Path(a.out);d,h=load(a.book,'observation')
    idx=read(out/'index.json')
    guard(set(idx)=={'review.json','report.docx','trace.json'} and all(digest(out/k)==fp for k,fp in idx.items()),'output changed')
    r=read(out/'review.json')
    keys={k for s in r['sections'] for b in s['blocks'] for k in b['refs']}
    guard(h==r['id'] and read(out/'trace.json')=={k:d['facts'][k] for k in keys},'evidence changed')
    print('linked facts:',len(keys),'sections:',len(r['sections']),'manual interpretation review required')
