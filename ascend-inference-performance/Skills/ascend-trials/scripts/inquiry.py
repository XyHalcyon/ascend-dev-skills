"""Offline exchange only. Human or agent supplies falsifiable questions, never device commands."""
from core import *
from statistics import median,mean
import contract
def register(sp,cli,role):
    commands={'S4':{'gaps':(gaps,'book out'),'reassess':(reassess,'book result out')},
              'S5':{'trial-plan':(plan,'gaps design out'),'trial-audit':(audit,'plan out')}}
    for key,(fn,params) in commands[role].items():
        p=sp.add_parser(key)
        for k in params.split():p.add_argument(k)
        if fn==audit:p.add_argument('--trial',action='append',default=[])
        if fn==reassess:p.add_argument('--judgment')
        cli[key]=fn

def fetch(path,kind):
    d,h=load(path,'observation')
    guard(d.get('schema')=='inquiry/1' and d.get('stage')==kind,'unexpected exchange stage')
    return d,h

def save(out,stage,payload,sources):
    freeze(out,'observation',dict(schema='inquiry/1',stage=stage,**payload),sources)

def gaps(a):
    d,h=load(a.book,'observation');facts=d['facts'];items={}
    def flag(k,domain,issue,obs):
        items[k]=dict(domain=domain,issue=issue,observation=obs)
    for k,r in facts.items():
        if 'label' in r:
            flag(k,'framework','critical_dependency',dict(path=r['label'],share=r['window_share'],idle_share=r['idle_window_fraction'],compute_spread_proxy_ms=r['equal_work_proxy_ms']))
        if 'collective' in r and r['exposed_ms']>0:
            flag(k,'communication','arrival_alignment' if r['peers']<1 else 'causal_overlap',dict(family=r['collective'],load=r['load'],share=r['exposed_window_fraction'],peer_ratio=r['peers'],timed_ratio=r['timed']))
        if 'ideal_gap_ms' in r:
            flag(k,'operator','same_implementation_control', {q:r[q] for q in ('trace','op','shape','precision','ms','util','calls')})
        if 'top' in r and r['top']:
            flag(k,'operator','hot_path_work',dict(ranking=r['top'],concurrency_ms=r['concurrency_gap_ms']))
        if 'service_s' in r:
            flag(k,'service','request_link',dict(scenario=r['scenario'],seconds=r['service_s'],steps=r['observed'].get('steps_requested')))
        if 'dispatch_ms' in r:
            vals=r['dispatch_ms']
            flag(k,'framework','dispatch_dependency',dict(events={q:dict(peak_position=v.index(max(v)),peak_ms=max(v),median_ms=median(v)) for q,v in vals.items()}))
    guard(items,'no diagnostic fields')
    save(a.out,'gaps',dict(book=h,candidates=items,facts=facts),{'book':h})

    # A diagnostic inventory, not an automatic queue of experiments.
    lines=['# 证据盘点','同域内按窗口影响排序。没有统一分母的记录保留原单位，不能跨域相加。']
    for domain in sorted({v['domain'] for v in items.values()}):
        lines.append('## '+domain)
        for k,v in sorted(items.items(),key=lambda it:-it[1]['observation'].get('share',0)):
            if v['domain']!=domain:continue
            z=v['observation']
            if 'ranking' in z:z={'top':z['ranking'][:2],'concurrency_ms':z['concurrency_ms']}
            lines.append('- '+k+' · '+v['issue']+' · '+encode(z))
    (Path(a.out)/'inventory.md').write_text('\n'.join(lines))

def required(row,fields):
    for key in fields.split():
        guard(isinstance(row.get(key),str) and row[key].strip(),'missing '+key)

def plan(a):
    d,h=fetch(a.gaps,'gaps');spec=read(a.design);tests={}
    guard(spec['gaps']==h,'stale evidence')
    for t in spec['tests']:
        required(t,'id question hypothesis rival missing variable metric unit boundary method prior accept reject stop risk cost priority')
        guard(t['refs'] and set(t['refs'])<=d['facts'].keys(),'unlinked claim')
        guard(t['target'] in t['refs'] and t['target'] in d['candidates'],'target missing')
        guard(t['mode'] in ('existing','propose') and isinstance(t['controls'],dict) and t['controls'] and all(str(v).strip() and v!=None for v in t['controls'].values()),'controls')
        guard(type(t['warmup'])==int and t['warmup']>0 and type(t['pairs'])==int and t['pairs']>0,'sample policy')
        guard(t['accept']!=t['reject'] and t['hypothesis']!=t['rival'],'non-discriminating test')
        guard(t['format'] in ['events','pairs','trace'],'unknown result type')
        if t['format']=='events':
            r=d['facts'][t['target']]
            guard('ideal_gap_ms' in r and t['unit']=='ms' and t['metric']=='device_ms' and t['boundary']=='device_event','unsupported event comparison')
            t['match']={k:r[k] for k in ('trace','shape','op','precision','ms')}
            t['match']['device']=d['facts'][t['target'].split('.')[0]+'.basis']['hardware']
        if t['format']!='trace':
            required(t,'baseline candidate')
            guard(t['baseline']!=t['candidate'],'identical conditions')
        bind(tests,t['id'],t)
    guard(tests,'empty plan')
    save(a.out,'plan',dict(book=d['book'],tests=tests,execution_allowed=False),dict(gaps=h,design=digest(a.design)))
    lines=['# 待核对实验与补测提案','仅供评审。新增采集和设备实验均需另行确认。']
    for k,t in tests.items():
        lines.extend(['','## '+k+' · '+t['question'],('已有数据离线复核' if t['mode']=='existing' else '等待用户确认')+' · '+t['priority'],'',t['prior']+' '+t['missing'],t['hypothesis']+' 竞争解释为'+t['rival'],t['method'],'控制条件 '+encode(t['controls']),f"变量 {t['variable']}，独立预热 {t['warmup']}，正式配对或重复 {t['pairs']}，指标 {t['metric']}（{t['unit']}），计时范围 {t['boundary']}。",t['accept']+' '+t['reject'],t['stop']+' '+t['risk']+' '+t['cost'],'证据 '+', '.join(t['refs'])])
    (Path(a.out)/'plan.md').write_text('\n\n'.join(lines))

def positive(vals,n):
    guard(len(vals)==n and all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in vals),'invalid samples')
def compare(x,y):
    guard(len(x)==len(y)>0,'unpaired')
    positive(x,len(x));positive(y,len(x))
    dif=[a-b for a,b in zip(x,y)]
    ordered=sorted(dif);n=len(dif)
    # Extremal leave-one-out medians occur on removal of either endpoint.
    loo=[median(ordered[:-1]),median(ordered[1:])] if n>1 else None
    return dict(n=len(dif),baseline=median(x),candidate=median(y),wins=sum(z>0 for z in dif),ties=dif.count(0),
          losses=sum(z<0 for z in dif),leave_one_out_ms_or_native=loo,
          direction_survives_omission=bool(loo and (loo[0]>0 or loo[1]<0)),
          paired_saving=median(dif),range_saving=[min(dif),max(dif)],median_reduction=1-median(y)/median(x))

def event(t,d):
    if 'query' not in d:return
    q=d['query'];m=t['match']
    if (q['trace'],q['operator'])!=(m['trace'],m['op']):return
    if not any(g['source_shape']==m['shape'] and g['precision']==m['precision'] for g in q['groups']):return
    # A legacy D2D probe cannot satisfy a proposal for an actual weight transpose.
    if t.get('controls',{}).get('copy')=='weight_transpose_into_preallocated' and q.get('copy')!='weight_transpose_into_preallocated':return
    guard(d['environment']['device']==m['device'],'device mismatch')
    guard(q['warmups']>=t['warmup'] and q['paired_iterations']>=t['pairs'],'insufficient sample')
    guard(len(set(q['variants']))==len(q['variants']),'repeated variant')
    guard(set([t['baseline'],t['candidate']])<=set(q['variants']),'undeclared treatment')
    guard(all(q.get(k)==v for k,v in t['controls'].items()),'control mismatch')
    rows={}
    for r in d['rows']['events']:
        if (r['source_shape'],r['precision'])!=(m['shape'],m['precision']):continue
        guard(r['check'] is True and r['sample_count']==q['paired_iterations'] and math.isclose(m['ms'],r['observed_ms'],rel_tol=1e-6),'quality or linkage failure')
        positive(r['raw_ms'],r['sample_count'])
        bind(rows,r['variant'],r['raw_ms'])
    result=compare(rows[t['baseline']],rows[t['candidate']])
    result.update(scope=q['scope'],boundary='device_event',service_saving=None)
    cost=t.get('cost_variant')
    if cost:
        guard(cost not in q['variants'] and cost in rows,'invalid cost control')
        if cost=='copy' and q.get('copy')!='weight_transpose_into_preallocated':
            result.update(cost_proxy_only=median(rows[cost]),cost_scope='unverified or unrelated transfer; no net layout benefit calculated')
            return result
        c=median(rows[cost]);s=result['paired_saving']
        result.update(cost_proxy=c,conditional_net_once=s-c,minimum_reuse=math.floor(c/s)+1 if s>0 else None,
            net_range_with_observed_copy=[s-max(rows[cost]),s-min(rows[cost])],
            cost_scope='vary observed one-time cost only; keep gross median fixed; no request timing')
        if result['leave_one_out_ms_or_native']:
            result['net_leave_one_out']=[v-c for v in result['leave_one_out_ms_or_native']]
    return result

def paired(t,d,fp):
    if d.get('question')!=t['id']:return
    guard(d.get('plan_id')==fp and d.get('warmup',0)>=t['warmup'],'stale or cold')
    guard(all(d[k]==t[k] for k in ('boundary','metric','unit','variable')),'metric mismatch')
    groups=defaultdict(dict)
    for r in d['rows']['pairs']:
        guard(r['controls']==t['controls'] and r['valid'] is True and r['pair'] not in ('',None) and r['input_id'],'unverified pair')
        bind(groups[r['pair']],r['arm'],r)
    guard(len(groups)>=t['pairs'],'insufficient pairs')
    x=[];y=[]
    for g in groups.values():
        guard(set(g)=={t['baseline'],t['candidate']},'missing arm')
        u,v=g[t['baseline']],g[t['candidate']]
        guard(u['input_id']==v['input_id'],'different workload')
        x.append(u['value']);y.append(v['value'])
    observed=compare(x,y)
    direct=t['boundary']=='service_request' and t['metric']=='elapsed' and t['unit'] in ('s','ms','us') and all(r.get('formal') is True and r.get('output_equivalent') is True and r.get('request_id') for r in d['rows']['pairs'])
    if direct:
        guard(len({r['request_id'] for r in d['rows']['pairs']})==len(x)*2,'reused service request')
    return dict(**observed,scope='paired observations only',boundary=t['boundary'],service_saving=dict(paired_median=observed['paired_saving'],unit=t['unit'],ratio_of_medians=observed['median_reduction']) if direct else None)

def trace(t,d,fp):
    if d.get('question')!=t['id']:return
    guard(d.get('plan_id')==fp and d.get('warmup',0)>=t['warmup'],'stale or cold')
    guard(all(d[k]==t[k] for k in ('boundary','metric','unit','variable','controls')),'trace conditions changed')
    rows=d['rows']['trace'];guard(len(rows)>=t['pairs'],'insufficient repeats')
    seen=set();sources=set();fields=set(rows[0]['values'])
    for r in rows:
        guard(r['repeat'] not in seen and r['valid'] is True and r['path_match'] is True,'duplicate or invalid capture')
        guard(re.fullmatch('[0-9a-f]{64}',r['observation_id']) and r.get('locator'),'unlinked trace')
        guard((r['observation_id'],r['locator']) not in sources,'reused trace source')
        sources.add((r['observation_id'],r['locator']))
        seen.add(r['repeat'])
        guard(fields and fields==set(r['values']) and all(type(x) in (int,float) and math.isfinite(x) for x in r['values'].values()),'inconsistent trace metrics')
    return dict(n=len(rows),boundary=t['boundary'],scope='trace summaries require dependency review',service_saving=None,
        medians={k:median(r['values'][k] for r in rows) for k in sorted(fields)},observations=rows)

def audit(a):
    d,h=fetch(a.plan,'plan');data={};result={}
    for p in a.trial:
        item,key=load(p,'trial');bind(data,key,item)
    for k,t in d['tests'].items():
        matches=[];issues=[]
        for key,item in data.items():
            try:
                value=event(t,item) if t['format']=='events' else paired(t,item,h) if t['format']=='pairs' else trace(t,item,h)
                if value:matches.append((key,value))
            except (KeyError,TypeError,ValueError,IndexError) as exc:issues.append(str(exc))
        status='conflict' if len(matches)>1 or issues else ('needs_review' if t['format']=='trace' else 'local_only') if matches else 'pending'
        result[k]=dict(status=status,issues=issues,matches=matches,design=t)
    save(a.out,'audit',dict(book=d['book'],results=result,execution_allowed=False),dict(plan=h,**{'trial_'+str(i):k for i,k in enumerate(data)}))

def reassess(a):
    b,h=load(a.book,'observation');d,fp=fetch(a.result,'audit')
    guard(d['book']==h,'different initial evidence')
    records={};sources=dict(book=h,audit=fp)
    if a.judgment:
        verdict=read(a.judgment);sources['judgment']=digest(a.judgment)
        guard(verdict['audit']==fp and verdict['items'].keys()==d['results'].keys(),'stale or missing judgments')
    lines=['# 剩余空间复评','节省取基准减候选。设备局部对照不直接换算为请求收益。']
    for k,r in d['results'].items():
        t=r['design'];s=r['status']
        guard(set(t['refs'])<=b['facts'].keys(),'unlinked evidence')
        rec=dict(before=t['prior'],status=s,refs=t['refs'],request_saving=None,unit=t['unit'],boundary=t['boundary'])
        lines.extend(['## '+k+' · '+t['question'],t['prior']])
        if s=='local_only':
            v=r['matches'][0][1];rec['observed']=v;rec['request_saving']=v.get('service_saving')
            lines.append(f"实测 {v['n']} 对，候选更快 {v['wins']} 对。两组中位数 {v['baseline']:.4f} → {v['candidate']:.4f} {t['unit']}，中位数降幅 {v['median_reduction']:.2%}，配对节省中位数 {v['paired_saving']:.4f} {t['unit']}。")
            if 'cost_proxy_only' in v:lines.append('复制记录未核实为本次权重重排，不能据此计算净节省。')
            if 'cost_proxy' in v:lines.append(f"条件测算　单次额外成本按独立样本中位数 {v['cost_proxy']:.4f} {t['unit']} 计，单次净节省 {v['conditional_net_once']:.4f} {t['unit']}，未计其他开销。")
        elif s=='needs_review':
            rec['observed']=r['matches'][0][1]
            lines.append('已提供重复观测，需人工或 Agent 核对事件依赖与来源。各指标中位数 '+encode(rec['observed']['medians']))
        else:lines.append('对照冲突，保留判断。' if s=='conflict' else '缺少对应对照，等待确认。')
        if a.judgment:
            j=verdict['items'][k];required(j,'decision reasoning contrary limit')
            guard(j['decision'] in (['支持局部判断','削弱原判断','未决'] if s in ('local_only','needs_review') else ['未决']),'unsubstantiated decision')
            if s=='needs_review':
                guard(j.get('verified_observations') and set(j['verified_observations'])=={r['observation_id'] for r in rec['observed']['observations']},'trace review missing')
            rec['review']=j;lines.extend([j['decision']+'　'+j['reasoning'],j['contrary'],j['limit']])
        records[k]=rec
    save(a.out,'reassessment',dict(items=records),sources)
    (Path(a.out)/'review.md').write_text('\n\n'.join(lines))
