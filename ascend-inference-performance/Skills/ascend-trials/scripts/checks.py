"""Validate scope, counterevidence, matched phase contrasts and sensitivity."""
from core import *

def close(x,y):
    return math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8)

def phase_pairs(book):
    # Pair only same-boundary captures already contrasted by the user/agent.
    out={}
    for d in list(book.values()):
        if not isinstance(d,dict) or d.get('relation')!='between':continue
        lhs,rhs=[d[k].split('/')[0] for k in ('before','after')]
        x,y=book[lhs],book[rhs]
        if not all('stages' in r and 'ranks' in r for r in (x,y)):continue
        key=lhs+'__'+rhs
        if key in out:continue
        fields=('cut','timeline','cost_edge','cost_stop','cycle','origin','motif','motif_divisor','event','earliest')
        ok=x['labels']==y['labels'] and [r['rank'] for r in x['ranks']]==[r['rank'] for r in y['ranks']] and all(x['query'].get(c)==y['query'].get(c) for c in fields)
        rows=[]
        if ok:
            for j,(a,b) in enumerate(zip(x['stages'],y['stages'])):
                row={k:b[k]-a[k] for k in ('compute','exposed','idle','ms')}
                guard(close(row['ms'],sum(row[k] for k in ('compute','exposed','idle'))),'stage imbalance')
                rows.append(dict(i=j,base_ms=a['ms'],current_ms=b['ms'],delta=row,
                                 reduction=1-b['ms']/a['ms'] if a['ms'] else None))
            guard(close(math.fsum(r['delta']['ms'] for r in rows),y['window']-x['window']),'window imbalance')
        out[key]=dict(phase_compare=rows,compatible=ok,change_ms=y['window']-x['window'],from_id=lhs,to_id=rhs)
    for k,v in out.items():bind(book,k,v)

def extra(add,k,v):
    for tag,field in [('flow','local_paths'),('clock','mesh'),('clients','stream_summary'),('trials','trial_screen'),('scenario','scenario'),('schedule','schedule'),('link','binding'),('dispatch','routing'),('objective','slo'),('static','resolution')]:
        if field in v and isinstance(v[field],(list,dict)):
            add(k+'.'+tag,k,field,dict(entries=len(v[field])))
    if v.get('frequencies'):add(k+'.frequency',k,'frequencies',v['frequencies'])
    if v.get('coactivity'):
        add(k+'.coactivity',k,'coactivity',dict(matched=len(v['coactivity']),largest=v['coactivity'][0]))
    if 'window' in v:
        overlaps=[(z.get('comm',{}).get('并发',0),i) for i,z in enumerate(v.get('iterations',[]))]
        if overlaps and max(overlaps)[0]>0:
            value,pos=max(overlaps)
            add(k+'.overlap',k,f'iterations/{pos}/comm',dict(simultaneous_ms=value,step=pos+1))
    if 'trial_screen' in v:
        if v.get('opposed'):add(k+'.opposed',k,'opposed',v['opposed'])
        if v.get('excluded'):add(k+'.excluded',k,'excluded',len(v['excluded']))
    if v.get('target_values'):add(k+'.targets',k,'overall','check denominators and changing thresholds')
    if 'loads' in v:
        for i,x in enumerate(v['loads']):
            if x['participants']>1 and (x['time_range_s'] or x['work_range'] or x['call_range']):
                add(k+'.load'+str(i),k,'loads/'+str(i),{f:x[f] for f in ('op','call_range','time_range_s','work_range')})
        if v.get('collectives'):add(k+'.sync',k,'collectives',dict(instances=len(v['collectives'])))
    if 'phase_compare' in v:
        if not v['compatible']:add(k+'.boundary',k,'compatible','mismatched scopes, do not subtract stages')
        for i,row in enumerate(v['phase_compare']):
            add(k+'.stage'+str(i),k,'phase_compare/'+str(i),row)
    if 'spread' in v:
        for i,row in enumerate(v['spread']):
            if row.get('same_calls'):
                top=row['same_calls'][0]
                add(k+'.same'+str(i),k,'spread/'+str(i)+'/same_calls/0',dict(op=top['op'],spread=top['range_ms'],calls=top['calls']))

def answer(q,refs,outcome,status,explanation):
    guard(status in ('supported','refuted','partial','unknown','na'),'address status')
    if status=='supported':guard(outcome,'false predicate; correct the claim or explicitly classify contrary evidence')
    elif status=='refuted':guard(not outcome,'refuted requires a false predicate')
    if status!='supported':guard(len(explanation.strip())>=8,'state limitation, evidence needed or consequence')
    path=q['path']
    guard(any(r==path or r.startswith(path+'/') for r in refs),'cite this exact subject: '+path)
    if '/phase_compare/' in path and status=='supported':
        guard(any(r.startswith(path+'/delta/') or r in (path+'/reduction',path+'/current_ms') for r in refs),'inspect actual phase difference')

def check_identity(p):
    return str(p).replace('~','~0').replace('/','~1')

def bounds(item,low,high,cmin,cmax,scenario):
    guard(0<=low<=high<=1 and 0<=cmin<=cmax and 0<scenario<=1,'invalid interval')
    v=item['result']
    factor=100*scenario if v['mode']=='slope' else 1
    local=v['local']*factor;den=v['base']
    guard(0<local<=den+1e-7,'sensitivity exceeds budget')
    x=local*low-cmax;y=local*high-cmin
    return dict(local_s=local,min_s=x,max_s=y,min_share=x/den,max_share=y/den,
                low=low,high=high,extra_min_s=cmin,extra_max_s=cmax,break_even_at_max_cost=cmax/local,
                basis_s=den,assumed_change=scenario if v['mode']=='slope' else None)

def phase_table(d,names):
    guard(d['compatible'] and len(names)==len(d['phase_compare']),'check equal stage labels')
    rows=[];refs=[]
    for label,s in zip(names,d['phase_compare']):
        delta=s['delta']
        rows.append([label,*[f'{v:,.2f}' for v in (s['base_ms'],s['current_ms'],delta['ms'],delta['compute'],delta['exposed'],delta['idle'])],
                     '—' if s['reduction'] is None else format(s['reduction'],'.2%')])
    return dict(head=['阶段','基线','当前','耗时差','计算差','暴露差','空闲差','降幅'],rows=rows,width=[1.5,1.1,1.1,1,1,1,1,1])
