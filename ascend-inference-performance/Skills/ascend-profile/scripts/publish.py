"""Auditable decision records and presentation helpers, evaluated from the current ledger only."""
from core import *
import re,depth,accounting,checks
def bound(o,expr):
    o.refs=set()
    v=o.calc(expr)
    guard(any(not s.startswith('assumption/') for s in o.refs),'expression lacks measured evidence '+expr)
    return v,sorted(o.refs)
def number(o,s):
    v,refs=bound(o,s)
    guard(type(v) in (int,float) and math.isfinite(v),'expected scalar '+s)
    return v,refs
def reject_literal(text):
    stripped=re.sub(r'\{[^{}]+\}',' ',text)
    guard(not re.search(r'(?<![A-Za-z0-9])[-+]?\d+(?:\.\d+)?\s*(?:[%％]|秒|毫秒|毫秒钟|微秒|分钟|(?:[mun]?s|[GT]FLOPS|GB/s|TB/s)\b)',stripped,re.I),
          'bind reported measurements and percentages to an expression in braces')
def compile_plan(book,lines,strict):
    from review import Notebook
    o=Notebook(book);out=[];active=[];ids=set()
    issues=depth.questions(book)
    import methodlib
    protocol=methodlib.plan(book)
    joint=protocol['joint']
    notes=dict(gaps={},sensitivity={},transmission={},dispositions={},impact={},benchmarks={},unavailable={},execution_graph=[],hypotheses={},bottlenecks=[],experiments=[],performance_model=[],opportunities=[],hardware=[],evidence={})
    def line(cmd,obj):
        out.append(cmd+' '+(encode(obj) if type(obj)==dict else obj))
    def ref(key,v,paths):
        guard(key.isidentifier() and key not in o.book and key not in o.names,'duplicate derived object')
        o.names[key]=v;o.record[key]=dict(inputs=sorted(set(paths)),expression='derived')
    for n,s in enumerate(lines,2):
        if not s.strip():continue
        k,_,r=s.strip().partition(' ')
        try:
            if k=='trend':
                label,first,second,unit=r.split('~')
                x,xr=number(o,first);y,yr=number(o,second)
                guard(x>0 and y>=0 and active,'invalid comparison')
                sign='增加' if y>x else '减少' if y<x else '不变'
                value='{abs(('+second+')/('+first+')-1):.2%}' if y!=x else ''
                line('p',label+'从{'+first+':,.2f}'+unit+'变为{'+second+':,.2f}'+unit+'，'+sign+value+'。')
                continue
            if k=='let':
                name,expr=r.split(' ',1);o.define(name,expr)
            elif k=='assume':
                name,val,reason=r.split(' ',2);ref(name,float(val),['assumption/'+name])
            elif k=='panel':
                from review import compare_groups
                name,depth_arg,*paths=r.split();o.refs=set()
                ref(name,compare_groups([o.val(p) for p in paths],int(depth_arg)),o.refs)
            elif k=='use':active=r.split()
            elif k=='judge':
                axis,cid,grade,test,logic,alternate,probe,scope=r.split('~')
                guard(axis in ('framework','communication','operator','overview','experiment','model','opportunity'),'unknown axis')
                o.claim([cid,grade,test,logic,alternate,scope])
                alt,refs=bound(o,probe)
                guard(type(alt)==bool and test.strip()!=probe.strip(),'countercheck requires a distinct predicate')
                guard(grade=='scenario' or not any(a.startswith('assumption/') for a in refs),'conditional countercheck')
                guard(logic.strip()!=alternate.strip(),'explain alternative')
                notes['hypotheses'][cid]=dict(axis=axis,**o.claims[cid],countercheck=probe,outcome=alt,counterevidence=refs)
                if axis in ('framework','communication','operator'):notes['bottlenecks'].append(cid)
                if axis=='experiment':notes['experiments'].append(cid)
                line('claim','~'.join([cid,grade,test,logic,alternate,scope]));line('use',cid);active=[cid];continue
            elif k=='edge':
                parent,child,relation,path,reason=r.split('~')
                guard(relation in ('before','contains','overlap','branch','join','unknown') and reason.strip() and parent!=child,'edge relation')
                value,refs=bound(o,path)
                guard(value is not None,'missing observation')
                notes['execution_graph'].append(dict(parent=parent,child=child,relation=relation,source=path,refs=refs,reason=reason))
                continue
            elif k=='phasecmp':
                source,labels,caption=r.split('~')
                guard(active and caption.strip(),'claim and units required')
                tab=checks.phase_table(book[source],labels.split(','))
                tab['caption']=caption
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=[source+'/phase_compare'],caption=caption,claims=active))
                continue
            elif k=='cohorts':
                key,caption=r.split('~')
                guard(active and caption.strip(),'explain request denominator')
                obs=book[key];groups=obs['strata'];t=[]
                for group,d in groups.items():
                    def ms(field,stat):
                        return format(d[field][stat]*1e3,'.2f') if d.get(field) else '—'
                    t.append([group,d['requests'],ms('ttft_s','avg'),ms('ttft_s','p95'),ms('tpot_s','avg'),ms('elapsed_s','p95')])
                tab=dict(caption=caption,head=['分组','请求数','首项均值','首项 P95','请求等权 TPOT','总时长 P95'],rows=t,width=[1.35,.74,1,1,1.45,1.15])
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=[key+'/strata'],caption=caption,claims=active))
                continue
            elif k=='samples':
                key,metric,cols,caption=r.split('~')
                guard(active and caption.strip(),'bind service caption to judgment')
                tab=accounting.service_map(book[key],metric,int(cols));tab['caption']=caption.rstrip('。')+'。P95 采用最近秩，按升序取样本数乘 0.95 后向上取整的位置。'
                if book[key].get('target_values'):
                    obj=accounting.thresholds(book[key],metric)
                    if obj:
                        line('table',obj)
                        notes.setdefault('exhibits',[]).append(dict(kind='limits',refs=[key+'/target_values'],caption=obj['caption'],claims=active))
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=[key+'/samples'],caption=caption,claims=active))
                continue
            elif k=='frontier':
                base,param,caption,*lineset=r.split('~')
                guard(active and all(o.claims[cid]['grade']=='scenario' for cid in active),'bind scenario first')
                o.refs=set();value=o.calc(param)
                guard(o.refs and caption.strip(),'state the comparison basis with assume or an observable quantity')
                tab,refs,terms=accounting.cases(notes['impact'],base,value,lineset)
                compare=accounting.crossover(terms,notes['impact'])
                tab['caption']=caption.rstrip('。')+f"。基准 {terms[0]['baseline']:.4f} 秒。按条件净节省降序。降幅行按原耗时乘降幅，其余取局部差额。各行分别乘次数、传导率，换算为秒后扣新增秒数。不可相加。"
                if compare:
                    labels={line.split('|')[0]:line.split('|')[1] for line in lineset}
                    fastest=min(compare,key=lambda x:float('inf') if x['required_fraction'] is None else x['required_fraction'])
                    rate=fastest['required_fraction']
                    if rate is not None and 0<rate<=1:
                        tab['caption']+=f"按表内传导与成本，{labels[fastest['name']]}需降时 {rate:.2%} 才能达到{labels[fastest['anchor']]}的条件节省量。"
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=refs+sorted(o.refs),caption=caption,claims=active,workload=base,items=terms,crossovers=compare))
                continue
            elif k in ('idles','pathmap','shortlist'):
                guard(active,'bind the display to a judgment first')
                if k=='shortlist':guard(all(o.claims[j]['grade']=='scenario' for j in active),'use a conditional hypothesis for expected effects')
                tab,refs=accounting.outline(notes['impact'] if k=='shortlist' else book,k,r.split('~'))
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=refs,caption=tab['caption'],claims=active))
                continue
            elif k=='variants':
                alias,caption=r.split('~')
                guard(active and caption,'missing variant judgment or unit')
                table=depth.variant_table(book[alias]);table['caption']=caption.rstrip('。')+'。括号内为快于基准的组数 / 配对组数。'
                line('table',table)
                notes.setdefault('exhibits',[]).append(dict(refs=[alias+'/rows_by_work'],caption=caption,claims=active))
                continue
            elif k=='contention':
                source,ix,caption=r.split('~')
                guard(active and caption,'bind to a judgment')
                vs=book[source]['coactivity'];indexes=list(map(int,ix.split(',')))
                guard(indexes and len(indexes)==len(set(indexes)) and all(0<=i<len(vs) for i in indexes),'check coactivity indexes')
                tab=dict(head=['核类型','通信族','配对单元','未重叠 ms','重叠 ms','配对差 ms','变慢单元'],width=[1.65,1.3,.95,1.05,.95,1,.95],rows=[],
                    caption=caption.rstrip('。')+'。两组各按调用均值，配对差按同卡同步骤单元等权，正数表示重叠时更慢。')
                for i in indexes:
                    t=vs[i]
                    dims=t['signature'][1].replace(';',' / ')
                    if len(dims)>52:dims=dims[:48]+'…'
                    tab['rows'].append([t['op']+' '+dims,t['family'],str(t['cells']),*(format(t[k],'.4g') for k in ('separate_ms','concurrent_ms','paired_mean_ms')),str(t['paired_positive'])])
                tab['head'][0]='类型与输入维度'
                tab['width'][0]=2.5
                tab['compact']=len(indexes)<=6
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=[source+'/coactivity/'+str(i) for i in indexes],caption=caption,claims=active))
                continue
            elif k in ('hostwait','switchview','jointsets'):
                guard(active,'bind to a judgment first')
                tab,refs={'hostwait':accounting.dispatch_table,'switchview':accounting.switch_table,'jointsets':accounting.joint_table}[k](book,r.split('~'))
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=refs,caption=tab['caption'],claims=active))
                continue
            elif k in ('mixaudit','edgeaudit','joinview'):
                guard(active,'bind to a judgment first')
                tab,refs={'mixaudit':accounting.mix_audit,'edgeaudit':accounting.drift_table,'joinview':accounting.joined}[k](book,r.split('~'))
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=refs,caption=tab['caption'],claims=active))
                continue
            elif k=='balance':
                guard(active,'bind to step judgment')
                tab,refs=accounting.conservation(book,r.split('~'))
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=refs,caption=tab['caption'],claims=active))
                continue
            elif k in ('netpairs','netview'):
                guard(active,'bind to communication judgment first')
                tab,refs=accounting.ledger_pairs(book,r.split('~'),compact=k=='netview')
                line('table',tab)
                notes.setdefault('exhibits',[]).append(dict(kind=k,refs=refs,caption=tab['caption'],claims=active))
                continue
            elif k=='network':
                alias,kind,left,right,caption=r.split('~')
                guard(active and caption,'missing communication judgment or caption')
                table=depth.network_table(book,alias,kind,left,right)
                note='。流量取自 Transit Size(MB)，仅比较同口径原值。' if book[alias]['traffic'][kind]['links'] else ''
                table['caption']=caption.rstrip('。')+note
                line('table',table)
                notes.setdefault('exhibits',[]).append(dict(refs=[alias+'/traffic/'+kind],caption=caption,claims=active))
                continue
            elif k=='address':
                fields=r.split('~')
                keys,cid,probe,why=fields[:4]
                guard(len(fields) in (4,5),'address syntax')
                status=fields[4] if len(fields)>4 else 'supported'
                guard(cid in notes['hypotheses'] and why.strip(),'bind to a judgment')
                yes,refs=bound(o,probe)
                guard(type(yes)==bool,'address needs a discriminating predicate')
                for key in keys.split(','):
                    q=issues[key]
                    checks.answer(q,refs,yes,status,why)
                    bind(notes['dispositions'],key,dict(status=status,judgment=cid,question=q,expression=probe,refs=refs,result=yes,reason=why))
                continue
            elif k=='gap':
                key,cid,expr,need,change,hold,signal,stop,cost=r.split('~')
                guard(cid in notes['hypotheses'] and all(x.strip() for x in (need,change,hold,signal,stop,cost)),'incomplete experiment design')
                _,paths=bound(o,expr)
                bind(notes['gaps'],key,dict(claim=cid,source=paths,question=need,change=change,
                    controls=hold,readout=signal,decision=stop,cost=cost,authorization='pending'))
                continue
            elif k=='unknown':
                topic,cid,why=r.split('~')
                guard(topic in ('impact','hardware','budget') and cid in notes['hypotheses'] and why.strip(),'unresolved need and evidence')
                bind(notes['unavailable'],topic,dict(judgment=cid,reason=why))
                continue
            elif k=='transmission':
                key,impact_keys,cid,probe,why=r.split('~')
                guard(cid in notes['hypotheses'] and why.strip(),'link to a judgment with scope')
                yes,refs=bound(o,probe)
                guard(type(yes)==bool,'transmission check must use a predicate')
                guard(yes or impact_keys=='-','unsupported impact; recheck or declare unknown')
                names=impact_keys.split(',') if impact_keys!='-' else []
                guard(names or len(why.strip())>=8,'explain missing basis')
                bind(notes['transmission'],key,dict(names=names,judgment=cid,probe=probe,refs=refs,outcome=yes,scope=why,
                    test_scope='precondition only',request_gain_verified=False))
                continue
            elif k=='reference':
                key,source,scope=r.split('~')
                item=o.val(source)
                guard(scope.strip() and '/cohorts/' in source and 'reported' in item and item['reported']['n']>=2,'expected replicated client reference')
                v=item['reported']['avg']
                guard(v>0,'invalid time')
                ref(key,v,[source+'/reported/avg'])
                line('computed',encode([key,v,[source+'/reported/avg']]))
                bind(notes['benchmarks'],key,dict(seconds=v,source=source,scope=scope,stats=item))
                continue
            elif k=='impact':
                key,mode,base,unit,n,transfer,extra,why=r.split('~')
                guard(active and all(o.claims[cid]['grade']=='scenario' for cid in active),'bind to conditional judgment')
                guard(why.strip() and (base in notes['benchmarks'] or any(u['formula']==base for u in notes['performance_model'])),'unknown budget or reference')
                b,bs=number(o,base);x,xs=number(o,unit)
                guard(not any(z.startswith('assumption/') for z in bs),'unmeasured total')
                vals=[];paths=set(bs+xs)
                for expr in (n,transfer,extra):
                    if expr in ('0','1'):vals.append(float(expr));continue
                    o.refs=set();v=o.calc(expr)
                    guard(type(v) in (float,int) and math.isfinite(v) and o.refs,'unjustified factor')
                    vals.append(v);paths.update(o.refs)
                obj=depth.impact(key,b,x,*vals,mode)
                ref(key,obj,paths)
                line('computed',encode([key,obj,sorted(paths)]))
                bind(notes['impact'],key,dict(result=obj,scope=why,claims=active,refs=sorted(paths),formula=r))
                continue
            elif k=='band':
                name,term,level,lo,hi,small,large,reason=r.split('~')
                guard(active and all(o.claims[cid]['grade']=='scenario' for cid in active) and reason.strip(),'explicit scenario basis')
                obs=notes['impact'][term];paths=set(obs['refs']);params=[]
                for arg in (level,lo,hi,small,large):
                    if arg in ('0','1'):params.append(float(arg));continue
                    o.refs=set();v=o.calc(arg)
                    guard(o.refs and type(v) in (int,float) and math.isfinite(v),'use a measured value or explicit assumption')
                    params.append(v);paths.update(o.refs)
                guard(obs['result']['mode']=='slope' or params[0]==1,'choose level 1 for observed differences')
                obj=checks.bounds(obs,*params[1:],params[0])
                ref(name,obj,paths)
                line('computed',encode([name,obj,sorted(paths)]))
                bind(notes['sensitivity'],name,dict(origin=term,result=obj,reason=reason,refs=sorted(paths)))
                continue
            elif k=='budget':
                # Total and mutually exclusive terms in seconds, with named, bounded residual.
                title,total,parts,why=r.split('~')
                v,refs=number(o,total)
                guard(v>0 and why.strip(),'budget scope')
                rows={}
                for term in parts.split(','):
                    label,expr=term.split('=',1)
                    value,paths=number(o,expr)
                    guard(value>=0,'negative stage')
                    bind(rows,label,dict(expr=expr,seconds=value,refs=paths))
                guard(rows and all(not p.startswith('assumption/') for p in refs+[q for b in rows.values() for q in b['refs']]),'budget cannot use assumptions')
                guard(abs(sum(z['seconds'] for z in rows.values())-v)<1e-6,'budget does not close in seconds')
                notes['performance_model'].append(dict(name=title,scope=why,total=v,formula=total,refs=refs,parts=rows))
                continue
            elif k=='roofpoint':
                key,alias,index,label=r.split('~')
                guard(index.isdecimal() and label.strip(),'select one measured point')
                root=alias+'/roofline'
                path=root+'/points/'+index
                item=o.val(path)
                from roofcalc import evaluate
                guard(item.get('cap') and item.get('bandwidth'),'incomplete roofline, report individual metrics')
                rebuilt=evaluate(item['work'],item['bytes'],item['ms'],item['cap'],item['bandwidth'],item.get('replay_ms'))
                guard(all(item.get(j)==v for j,v in rebuilt.items()),'invalid computed point')
                meta=o.val(root)
                obj=dict(item,name=label,group=item['trace'],watermark=meta['guide'].get('watermark'),
                    hardware_id=[meta['hardware'],meta['revision'],meta['release']])
                paths=[path,root+'/sources',root+'/guide',root+'/conflicts']
                ref(key,obj,paths)
                notes['hardware'].append(dict(name=key,result=obj,inputs=paths,scope=item['trace'],expressions=r))
                line('computed',encode([key,obj,paths]));continue
            elif k=='point':
                key,family,label,work,traffic,latency,replay,peak,bw,scope=r.split('~')
                operands=[number(o,exp) for exp in (work,traffic,latency,peak,bw)]
                fl,by,ms,cap,gb=[x for x,p in operands];guard(min(fl,by,ms,cap,gb)>0 and scope.strip(),'invalid hardware point')
                provenance={p for x,pp in operands[3:] for p in pp}
                guard(provenance,'hardware reference must be cited')
                from roofcalc import evaluate
                conditional=any(any(s in p for s in ('/reference_only/','/engineering_reference/','/performance/','/metrics_by_type/','/roofline_basis/','/roofline/')) for p in provenance)
                obj=dict(reference_only=conditional,name=label,family=family,group=family,**evaluate(fl,by,ms,cap,gb))
                if replay!='-':
                    value,rr=number(o,replay);guard(value>0,'invalid replay')
                    operands.append((value,rr));obj.update(evaluate(fl,by,ms,cap,gb,value))
                paths=sorted({p for x,pp in operands for p in pp})
                guard(not any(x.startswith('assumption/') for x in paths),'unverified hardware input')
                ref(key,obj,paths)
                notes['hardware'].append(dict(name=key,result=obj,inputs=paths,scope=scope,expressions=r))
                # Derived objects enter the common renderer through a single data path.
                line('computed',encode([key,obj,paths]));continue
            elif k=='chart':
                typ,caption,spec=r.split('~')
                if typ in ('roof_groups','replay'):
                    keys=spec.split()
                    vals=[o.names[t] for t in keys]
                    guard(len({(v['cap'],v['bandwidth']) for v in vals})==1,'different reference ceilings')
                    guard(typ!='replay' or all('replay' in v for v in vals),'missing replay')
                    args=[['@'+t for t in keys],'@'+keys[0]+'/cap']
                    if typ=='roof_groups':args.append('@'+keys[0]+'/bandwidth')
                    guard(len({encode([v.get('precision'),v.get('unit'),v.get('hardware_id'),v.get('basis'),v.get('watermark')]) for v in vals})==1,'incompatible hardware, precision or provenance')
                    args.append(vals[0].get('unit','TFLOPS'))
                    if typ=='roof_groups' and vals[0].get('watermark'):args.append(vals[0]['watermark'])
                    if any(v.get('reference_only') for v in vals):caption+='（工程参考，条件测算）'
                elif typ=='ranking':
                    args=[[[x,y,'@'+z] for x,y,z in (t.split(',') for t in spec.split(';'))]]
                elif typ=='ranks':
                    alias,labels=spec.split(';')
                    args=['@'+alias,labels.split(',')]
                else:raise ValueError('use plot for custom chart')
                line('plot',dict(type=typ,args=args,caption=caption));continue
            elif k=='proposal':
                name,action,save,base,condition,risk,test=r.split('~')
                sv,paths=number(o,save);b,bs=number(o,base)
                guard(base in notes['benchmarks'] or any(u['formula']==base for u in notes['performance_model']),'proposal must use a named closed request budget or observed reference')
                notes['opportunities'].append(dict(name=name,seconds=sv,share=sv/b,expression=save,refs=paths,base=base,conditions=condition,cost_risk=risk,check=test,claims=active))
            elif k=='computed':raise ValueError('internal command')
            if strict:
                if k in ('p','note'):reject_literal(r)
                if k=='claim':raise ValueError('publish requires judge')
                if k in ('p','note','table','grid','plot'):
                    guard(active and set(active)<=o.claims.keys(),'missing judgment')
                    if k in ('p','note'):
                        o.refs=set();o.fmt(r)
                        if o.refs:
                            involved={p.split('/')[0] for p in o.refs}
                            roots={p.split('/')[0] for c in active for p in o.claims[c]['evidence']+notes['hypotheses'][c]['counterevidence']}
                            guard(involved&roots,'numeric paragraph unrelated to judgment')
            out.append(s)
        except Exception as e:raise ValueError(f'decision line {n} {s[:74]}: {e}') from e
    if strict:
        for sub in notes['transmission'].values():
            guard(sub['outcome'] or not sub['names'],'unverified transfer')
        axes={x['axis'] for x in notes['hypotheses'].values()}
        device=[d for d in book.values() if isinstance(d,dict) and 'window' in d]
        if device:
            guard({'framework','operator'}<=axes and notes['execution_graph'],'missing graph, framework or operator diagnosis')
            if any(t['count']>1 for t in device):guard('communication' in axes,'missing multi-rank diagnosis')
        if any(isinstance(t,dict) and 'cases' in t for t in book.values()):
            guard('experiment' in axes,'missing experiment verdict')
        guard(notes['hypotheses'] and any(s.startswith('p ') for s in out),'empty review')
        methodlib.enforce(protocol,notes)
        depth.defend(book,notes,joint)
        if joint:
            used={key for link in notes['transmission'] if link.startswith('fit') for key in notes['transmission'][link]['names']}
            shown={t['name'] for display in notes.get('exhibits',[]) for t in display.get('items',[])}
            guard(not used-shown,'publish matched estimates in frontier: '+str(sorted(used-shown)))
    return out,notes
def audit(draw,notes,book):
    import methodlib
    notes['credibility']=methodlib.audit(book,notes)
    flags=[]
    for name,t in book.items():
        if isinstance(t,dict) and 'window' in t:
            notes['evidence'][name]=dict(count=t['count'],window=t['window'],signatures=t['signatures'],groups=list(t['groups']),weighting=t.get('weighting'),query=t.get('query'))
        if isinstance(t,dict) and 'cases' in t:notes['evidence'][name]=t['screen']
    grouped=defaultdict(list)
    for exhibition in notes.get('exhibits',[]):
        if exhibition.get('kind')=='frontier':grouped[exhibition['workload']].append(exhibition)
    for base,charts in grouped.items():
        kinds={t['mechanism'] for chart in charts for t in chart['items']}
        if len(kinds)>1 and not any(len({t['mechanism'] for t in chart['items']})>1 for chart in charts):
            flags.append([base,'review joint ranking for the same scenario; separate incompatible assumptions explicitly'])
    for cid,c in notes['hypotheses'].items():
        if set(c['counterevidence'])==set(c['evidence']):flags.append([cid,'same observations, check discriminating power'])
        if c['grade']=='inference' and not c['outcome']:flags.append([cid,'review negative countercheck and scope'])
    covered=set(notes['dispositions'])
    unresolved=sorted(set(depth.questions(book))-covered)
    cited=set(x for kind,val,ids,refs in draw for x in refs)
    cited.update(x for display in notes.get('exhibits',[]) for x in display['refs'])
    for k,t in notes['impact'].items():
        if not set(t['refs'])<=cited:flags.append([k,'inspect publication of impact result'])
    notes['audit']=dict(limits=sorted(k for k,x in notes['dispositions'].items() if x['status']!='supported'),
        opportunities_review=[k for k,v in notes['impact'].items() if v['result']['pass_through']==1 and v['result']['extra_seconds']==0],
        gaps_pending=list(notes['gaps']),statuses=dict(Counter(v['status'] for v in notes['dispositions'].values())),covered=len(covered),unresolved=unresolved,flags=flags,blocks=len(draw),semantic_review='requires independent reading',sources=list(book))
    return notes
