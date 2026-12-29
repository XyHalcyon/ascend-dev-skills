"""Request-clock streams and paired interventions independent of file or model naming."""
from sources import *

def streams(a):
    raw,h=mapped(a,['request','start','stop','times'],['admit','work','batch','accepted','offered','length','count','cohort'])
    scale=UNITS[a.unit]
    req={};groups=defaultdict(list);sweep=[];all_gaps=[]
    for row in raw:
        k=str(row['request']);begin,end=stamp(row['start']),stamp(row['stop'])
        seq=row['times'];seq=json.loads(seq) if isinstance(seq,str) else seq
        stamps=list(map(stamp,seq));n=len(stamps)
        guard(k not in req and end>begin and n and sorted([begin,*stamps,end])==[begin,*stamps,end],'bad stream or duplicate id')
        if 'count' in row:guard(int(row['count'])==n,'output timestamps must represent individual delivered items')
        z=dict(start=begin,stop=end,tokens=n,ttft_s=(stamps[0]-begin)*scale,elapsed_s=(end-begin)*scale,tail_s=(end-stamps[-1])*scale)
        gaps=[(y-x)*scale for x,y in zip(stamps,stamps[1:])]
        all_gaps.extend(gaps)
        if gaps:z.update(tpot_s=st.fmean(gaps),itl_s=quantiles(gaps))
        if 'admit' in row:
            t=stamp(row['admit']);guard(begin<=t<=stamps[0],'admission outside queue window')
            z.update(queue_s=(t-begin)*scale,post_admit_s=(stamps[0]-t)*scale)
        guard(abs(z['ttft_s']+sum(gaps)+z['tail_s']-z['elapsed_s'])<1e-6,'time budget mismatch')
        if 'accepted' in row or 'offered' in row:
            accepted,offered=int(row['accepted']),int(row['offered'])
            guard(0<=accepted<=min(offered,n) and offered>0,'invalid acceptance counts')
            z.update(accepted=accepted,offered=offered,acceptance=accepted/offered)
        for f in ['length','work','batch','cohort']:
            if f in row:z[f]=row[f]
        req[k]=z;groups[str(row.get('cohort','all'))].append(z);sweep.extend([(begin,1),(end,-1)])
    active=peak=0
    for t,inc in sorted(sweep):active+=inc;peak=max(active,peak)
    window=(max(sweep)[0]-min(sweep)[0])*scale
    def group(rows):
        result={'requests':len(rows)}
        for f in ('elapsed_s','ttft_s','queue_s','post_admit_s','tpot_s','tail_s','tokens'):
            vals=[z[f] for z in rows if f in z]
            if vals:result[f]=quantiles(vals)
        steps=[z['itl_s'] for z in rows if 'itl_s' in z]
        if steps:result['interval_weighted_s']=sum(z['sum'] for z in steps)/sum(z['n'] for z in steps)
        if all('accepted' in z for z in rows):result['acceptance']=sum(z['accepted'] for z in rows)/sum(z['offered'] for z in rows)
        return result
    report=dict(clock=a.clock,stream_summary=group(list(req.values())),strata={k:group(v) for k,v in groups.items()},clients=req,
                window_s=window,peak_concurrency=peak,output_per_s=sum(x['tokens'] for x in req.values())/window,
                requests_per_s=len(req)/window)
    if all_gaps:report['intervals_s']=quantiles(all_gaps)
    if a.slo:
        guard(all(t>0 for t in a.slo),'positive time thresholds')
        eligible=[z for z in req.values() if 'tpot_s' in z]
        ok=[z for z in eligible if z['ttft_s']<=a.slo[0] and z['tpot_s']<=a.slo[1]]
        report['slo']=dict(eligible=len(eligible),without_interval=len(req)-len(eligible),passed=len(ok),goodput_per_s=len(ok)/window)
    emit(a,report,h)

def paired(a):
    raw,h=mapped(a,['pair','factor','local','total','quality','control'],['ok',*a.hold])
    guard(a.base!=a.variant,'same condition')
    pairs=defaultdict(dict);blocked=[];observed=[];scale=UNITS[a.unit]
    for row in raw:
        key=str(row['pair']);variant=str(row['factor'])
        guard(variant in (a.base,a.variant),'unexpected level')
        bind(pairs[key],variant,row)
    for key,variants in pairs.items():
        why=None
        if len(variants)!=2:why='missing arm'
        else:
            x,y=variants[a.base],variants[a.variant]
            if any(str(z.get('ok',True)).lower() not in ('true','1') for z in (x,y)):why='invalid run'
            elif any(x.get(k) in (None,'') or x[k]!=y.get(k) for k in a.hold):why='held field mismatch'
            elif x['control']!=y['control']:why='control mismatch'
            elif not x['quality'] or x['quality']!=y['quality']:why='quality not matched'
        if why:
            blocked.append(dict(pair=key,reason=why));continue
        l,t,m,u=[float(z[f])*scale for z in (x,y) for f in ('local','total')]
        guard(0<=l<=t and 0<=m<=u and t>0 and u>0 and math.isfinite(t+u),'invalid pair budget')
        observed.append(dict(pair=key,control=x['control'],held={k:x[k] for k in a.hold},local_delta_s=l-m,request_delta_s=t-u,
                  other_delta_s=(t-u)-(l-m),ratio=(t-u)/(l-m) if l!=m else None,base_s=t,variant_s=u))
    result=dict(trial_screen=dict(pairs=len(pairs),included=len(observed),excluded=len(blocked)),
                observed=observed,excluded=blocked)
    if observed:
        result['distribution']={k:quantiles(z[k] for z in observed) for k in ('local_delta_s','request_delta_s','other_delta_s','base_s','variant_s')}
        result['observed_share']=sum(z['request_delta_s'] for z in observed)/sum(z['base_s'] for z in observed)
        strata=defaultdict(list)
        for row in observed:strata[encode([row['control'],row['held']])].append(row)
        result['strata']={}
        for key,values in strata.items():
            d=[v['request_delta_s'] for v in values];base=sum(v['base_s'] for v in values)
            drop=[(sum(d)-v['request_delta_s'])/(base-v['base_s']) for v in values] if len(d)>1 else []
            result['strata'][key]=dict(n=len(d),relative=sum(d)/base,positive=sum(v>0 for v in d),
                negative=sum(v<0 for v in d),median_s=st.median(d),leave_one_out=[min(drop),max(drop)] if drop else None)
        result['opposed']=sum(z['request_delta_s']*z['local_delta_s']<0 for z in observed)
    emit(a,result,h)

def parser(sp):
    p=sp.add_parser('streams');fields(p);p.add_argument('--clock');p.add_argument('--slo',type=float,nargs=2)
    p=sp.add_parser('paired');fields(p);p.add_argument('--hold',action='append',default=[]);p.add_argument('--base',required=True);p.add_argument('--variant',required=True)
