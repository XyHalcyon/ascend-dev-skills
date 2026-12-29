"""Queryable views and reviewed, data-bound publications. Inputs are observation packets."""
import profile_infer as infer
from core import *
def view(seq):
    guard(seq,'empty selection')
    def total(values):return sum(values)/len(seq)
    parts=[total(sum(s['parts'][k] for s in xs) for xs in seq) for k in range(3)]
    group=dict(zip(('compute','exposed','idle'),parts));group['ms']=sum(parts)
    group['s']=group['ms']/1000
    for k in ('compute','exposed','idle'):group[k+'_ratio']=group[k]/group['ms']
    rows=sum(seq,[])
    for entry in ['op_ms','calls','comm','dispatch']:
        group[entry]={k:total(x[entry].get(k,0) for x in rows) for k in sorted(set().union(*(x[entry] for x in rows)))}
    guard(abs(sum(group['comm'].values())-parts[1])<.001,'exposure mismatch')
    group['families']={}
    for k in sorted(set().union(*(x['families'] for x in rows))):
        f=[x['families'][k] for x in rows if k in x['families']]
        w=sum(x['wall'] for x in f)
        group['families'][k]=dict(calls=total(x['n'] for x in f),wall=w/len(seq),covered=sum(x['wall']*(x['covered'] or 0) for x in f)/w if w else None,variants=len({x['payload'] for x in f}),clipped=sum(x['clipped_calls'] for x in f))
        if w:
            raw=group["families"][k]["covered"]
            guard(-1e-8<=raw<=1+1e-8,"invalid coverage")
            group["families"][k]["covered"]=max(0.,min(1.,raw))
    group["timers"]={k:infer.timers(rows,k,len(seq)) for k in group["families"]}
    group['kernel']=sum(group['op_ms'].values())
    group['ranking']=[dict(op=k,ms=v,share=v/group['kernel'],calls=group['calls'].get(k,0)) for k,v in Counter(group['op_ms']).most_common() if v>0]
    group['pmu']={}
    for k in sorted(set().union(*(r.get('pmu',{}) for r in rows))):
        kp=[r['pmu'][k] for r in rows if k in r.get('pmu',{})]
        group['pmu'][k]={}
        for name in sorted(set().union(*kp)):
            z=[e[name] for e in kp if name in e]
            group['pmu'][k][name]=dict(samples=sum(e['samples'] for e in z),active=sum(e['active_ms'] for e in z)/sum(e['time_ms'] for e in z))
    return group

def selection(s,n):
    guard(s=='*' or re.fullmatch(r'\d+(-\d+)?(,\d+(-\d+)?)*',s),'invalid index expression')
    if s!='*':guard(all(int(p.split('-')[0])<=int(p.split('-')[-1])<n for p in s.split(',')),'invalid range')
    ids=list(range(n)) if s=='*' else [j for pair in s.split(',') for j in range(int(pair.split('-')[0]),int(pair.split('-')[-1])+1)]
    guard(ids and len(ids)==len(set(ids)) and min(ids)>=0 and max(ids)<n,'invalid subset')
    return ids

def index(a):
    cases={};refs={}
    for name,source in a.use:
        data,fp=load(source,'observation')
        guard(name not in refs and fp not in refs.values(),'duplicate alias or evidence')
        refs[name]=fp;series=data['series']
        guard(len({s['rank'] for s in series})==len(series),'duplicate rank')
        groups={}
        for s in series:
            sign=tuple(z['label'] for z in s['parts'])
            groups.setdefault(sign,[]).append(s)
        for no,(labels,ranks) in enumerate(groups.items(),1):
            key=name if len(groups)==1 else name+'~'+str(no)
            guard(key not in cases,'duplicate group')
            seq=[s['parts'] for s in ranks]
            origins=[]
            if a.origin:
                for s in ranks:
                    matches=[event for event in s['host'] if event[0]==a.origin and event[1]<=0]
                    guard(len(matches)==1,'need unique enclosing host start on every rank')
                    origins.append(-matches[0][1])
            whole=view(seq)
            d=dict(source=name,ranks=[r['rank'] for r in ranks],sequence=labels,whole=whole,steps=[],paths=[],by_rank=[],first=[s['first'] for s in ranks])
            d.update(origin=a.origin,prefix=origins,host=[s['host'] for s in ranks],tail=[s['last'] for s in ranks])
            for j,lab in enumerate(labels):
                z=view([[x[j]] for x in seq]);z.update(label=lab,share=z['ms']/whole['ms'],signature=[x[j].get('signature') for x in seq])
                d['steps'].append(z)
            for s in ranks:
                d['by_rank'].append([dict(parts=x['parts'],calls=x['calls'],op_ms=x['op_ms'],comm=x['comm'],markers=x['markers'],ms=sum(x['parts'])) for x in s['parts']])
            for lab in dict.fromkeys(labels):
                pos=[i for i,x in enumerate(labels) if x==lab]
                z=view([[x[j]] for x in seq for j in pos])
                z.update(label=lab,count=len(pos),positions=[j+1 for j in pos],cumulative=z['ms']*len(pos),share=z['ms']*len(pos)/whole['ms'],low=min(d['steps'][j]['ms'] for j in pos),high=max(d['steps'][j]['ms'] for j in pos))
                z["indices"]=pos
                d['paths'].append(z)
            guard(abs(sum(z['cumulative'] for z in d['paths'])-whole['ms'])<.001,'path accounting')
            d['segments']={};d['deltas']={}
            d["peers"]=data.get("peers",{})
            pm=d["phase_map"]=infer.stages(d,seq,ranks)
            d["role_candidates"]=infer.splits(d,seq,view)
            d["matched"]=infer.matched_views(seq,d,view)
            for z in d["paths"]:
                z["ordinal"]=[pm["core"].index(i)+1 for i in z["indices"] if i in pm["core"]]
            for tag,js in [(k,pm[k]) for k in ("core","prefix","suffix")]+[("run"+str(j),v["indices"]) for j,v in enumerate(pm["runs"])]:
                if js:
                    y=view([[s[j] for j in js] for s in seq]);y.update(indices=js,members=d["ranks"],mean_step=y["ms"]/len(js),share=y["ms"]/whole["ms"]);d["segments"][tag]=y
            for who,tag,positions,indices in a.segment:
                if who not in ('*',key):continue
                js=selection(positions,len(labels));rs=selection(indices,len(seq))
                guard(tag not in d['segments'],'duplicate segment')
                y=view([[seq[i][j] for j in js] for i in rs])
                y.update(indices=js,members=[d['ranks'][i] for i in rs],mean_step=y['ms']/len(js),share=y['ms']/st.fmean(sum(sum(x['parts']) for x in seq[i]) for i in rs))
                d['segments'][tag]=y
            for who,tag,l,h in a.delta:
                if who not in ('*',key):continue
                guard(tag not in d['deltas'],'duplicate comparison')
                d['deltas'][tag]=dict(left=l,right=h,**contrast(value(d,l),value(d,h)))
            cases[key]=d
            print(key,d['ranks'],[(x['label'],x['count'],round(x['ms'],2)) for x in d['paths']])
    guard(all(row[0]=='*' or row[0] in cases for row in a.segment+a.delta),'unknown group')
    freeze(a.out,'observation',dict(cases=cases),refs)

def register(sp,cli):
    p=sp.add_parser("depth-diagnose");p.add_argument("book");p.add_argument("--top",type=int,default=3);cli["depth-diagnose"]=infer.diagnose
    p=sp.add_parser("depth-challenge");p.add_argument("book");p.add_argument("out");p.add_argument("--top",type=int,default=3);cli["depth-challenge"]=challenge
    p=sp.add_parser("depth-verify");p.add_argument("book");p.add_argument("review");p.add_argument("report");cli["depth-verify"]=verify_report
    p=sp.add_parser('depth-index');p.add_argument('out')
    p.add_argument('--use',nargs=2,action='append',required=True);p.add_argument('--origin')
    for flag in ('--segment','--delta'):p.add_argument(flag,action='append',nargs=4,default=[])
    cli['depth-index']=index
    p=sp.add_parser("depth-review");p.add_argument("book");p.add_argument("--case");p.add_argument("--top",type=int,default=4);p.add_argument("--step",type=int);p.add_argument("--compare",type=int,nargs=2);cli["depth-review"]=explore
    p=sp.add_parser("depth-report");p.add_argument("book");p.add_argument("review");p.add_argument("out");cli["depth-report"]=report

def contrast(left,right):
    """Positive deltas mean longer. Keep kernel sums separate from device union."""
    d={k:right[k]-left[k] for k in ('ms','compute','exposed','idle','kernel')}
    d['delta_fraction']=d['ms']/left['ms']
    d['overlap_residual']=d['compute']-d['kernel']
    for k in ('op_ms','comm','calls'):
        ds={v:right[k].get(v,0)-left[k].get(v,0) for v in set(left[k])|set(right[k])}
        d[k]=sorted(ds.items(),key=lambda x:(-abs(x[1]),x[0]))
    guard(abs(d['ms']-sum(d[k] for k in ('compute','exposed','idle')))<.001,'delta not closed')
    return d

def examples(d):
    v=d['whole']
    hints=[]
    for j,x in enumerate(d['steps']):
        rr=[r[j] for r in d['by_rank']]
        factors={}
        for k in set().union(*(r['op_ms'] for r in rr)):
            times=[r['op_ms'].get(k,0) for r in rr]
            counts=[r['calls'].get(k,0) for r in rr]
            factors[k]=(max(times)-min(times),counts,times)
        hints.append(dict(split=sorted(factors.items(),key=lambda item:(-item[1][0],item[0]))[:5],busy_ms=[r['parts'][0] for r in rr],wall_ms=[r['ms'] for r in rr]))
    return dict(hints=hints,priority=sorted(range(len(d['paths'])),key=lambda j:-d['paths'][j]['share']),
                kernel_union_delta=v['kernel']-v['compute'],primary=v['ranking'][:8])

def explore(a):
    data,fp=load(a.book,'observation')
    print('evidence',fp)
    guard(not a.case or a.case in data['cases'],'unknown capture')
    for k,d in data['cases'].items():
        if a.case and a.case!=k:continue
        print(k)
        if a.compare is not None:
            l,h=a.compare
            guard(0<=l<len(d['paths']) and 0<=h<len(d['paths']) and l!=h,'invalid selection')
            z=contrast(d['paths'][l],d['paths'][h])
            for key in ('op_ms','comm','calls'):z[key]=z[key][:a.top]
            print(encode(z));continue
        if a.step is not None:
            print(encode(examples(d)['hints'][a.step]));continue
        print('rank order',d['ranks'])
        for i,z in enumerate(d['paths']):
            print(i,z['label'],z['positions'],f"{z['share']:.2%}",*[round(z[k],3) for k in ('compute','exposed','idle','ms','low','high')],[(r['op'],round(r['ms'],2)) for r in z['ranking'][:a.top]])
        print('Review cumulative vs mean; check rank dispersion, event boundaries, overlap, signatures and unmatched calls before assigning a cause.')

def value(data,key):
    p=data
    for k in key.split('/'):p=p[int(k)] if isinstance(p,list) else p[k]
    return p

def reviewed(book,review):
    raw,fp=load(book,'observation')
    data=raw['cases']
    spec=read(review)
    guard(spec['evidence']==fp,'review belongs to another trace')
    if 'challenge' in spec:
        root=Path(review).resolve().parent
        path=root/spec['challenge']
        checkpath(path/'data.json',root)
        out,proof=load(path,'observation')
        guard(proof==spec['proof'] and read(path/'data.json')['sources']==dict(index=fp),'foreign review')
        for k in data:data[k]['challenge']=out[k]
    return data,fp,spec

def report(a):
    from printout import render
    data,fp,spec=reviewed(a.book,a.review)
    out=Path(a.out);draw=[];audit=[];seen=set()
    def attach(cmd,z):draw.append((cmd,z,[],[]))
    def sub(m):
        key,fmt=m.group(1),m.group(2) or ""
        if key.startswith("?"):
            parent,leaf=key[1:].rsplit("/",1);mapping=value(data,parent)
            guard(parent.endswith("/op_ms") and isinstance(mapping,dict),"optional references limited to observed op maps")
            if leaf not in mapping:return "—"
            key=key[1:]
        v=value(data,key)
        guard(isinstance(v,(int,float,str)) and re.fullmatch(r'[,.0-9%fgs]*',fmt),'invalid reference')
        return format(0. if isinstance(v,float) and abs(v)<1e-10 else v,fmt)
    def line(s):return re.sub(r"\{([^{}:]+)(?::([^{}]*))?\}",sub,s)
    for item in spec['blocks']:
        typ,*rest=item
        if typ in ('title','h1','h2','note','page'):
            attach(typ,line(rest[0]));continue
        if typ=='finding':
            text,refs,limit=rest
            guard(refs and limit.strip() and text.strip(),'missing countercheck')
            evidence={key:value(data,key) for key in refs}
            seen.update(k.split('/')[0] for k in refs)
            audit.append(dict(claim=line(text),evidence=evidence,limitation=limit))
            attach('p',line(text));continue
        if typ=='matrix':
            head,items,formats,width=rest
            rows=[[label]+[line(t.replace('@',key)) for t in formats] for label,key in items]
            guard(len(width)==len(head)==len(formats)+1 and rows,'table layout')
            attach('table',dict(head=head,rows=rows,width=width));continue
        if typ=='table':
            head,rows,width=rest
            guard(len(width)==len(head) and rows,'empty table')
            attach('table',dict(head=head,rows=[[line(t) for t in row] for row in rows],width=width));continue
        caption=line(rest[0])
        if typ=='ranks':
            name,labels,groups=rest[1:4]
            d=data[name]
            guard(sum(groups,[])==list(range(len(d['steps']))) and len(labels)==len(groups) and all(groups),'rank partition')
            rows=[('卡 '+str(i),[],[[sum(rank[j]['parts'][k] for j in group) for k in range(3)] for group in groups]) for i,rank in zip(d['ranks'],d['by_rank'])]
            if d['prefix']:
                for row,v in zip(rows,d['prefix']):row[1].append(v)
            if len(rest)>4:
                family,legend=rest[4:]
                guard(d['prefix'] and groups[0]==[0],'requires a host origin and a separate opening phase')
                for row,event,rank in zip(rows,d['first'],d['by_rank']):
                    b=event[family];v=b['exposed']
                    guard(0<=b['offset_ms'] and b['offset_ms']+b['duration']<=rank[0]['ms'] and v<=rank[0]['comm'].get(family,0)+1e-6,'cannot isolate event')
                    row[1].append(v);row[2][0][1]-=v
                args=[rows,labels,True,None,legend]
            else:args=[rows,labels,bool(d['prefix'])]
        elif typ=='ranking':
            args=[[(name,scope,value(data,key)['ranking']) for name,scope,key in rest[1]]]
        elif typ=='pathmix':
            mixes,labels=rest[1:]
            rows=[]
            for name,indices,segment in mixes:
                z=data[name]
                guard(len(labels)==len(indices)==len(set(indices)),'path selection')
                target=z['segments'][segment]
                guard(sorted(i-1 for j in indices for i in z['paths'][j]['positions'])==sorted(target['indices']) and target['members']==z['ranks'],'inconsistent aggregation')
                rows.append((name,'累计',[z['paths'][j]['cumulative'] for j in indices]))
            typ='breakdown';args=[rows,labels,False]
        elif typ=='breakdown':
            keys,labels,kind=rest[1:]
            rows=[]
            for name,label,key in keys:
                z=value(data,key)
                if kind=='comm':
                    vals=[z['comm'].get(k,0) for k in labels[:-1]]
                    vals.append(z['exposed']-sum(vals))
                elif kind=='operators':
                    guard(len(labels)>=4 and abs(z['compute']-z['kernel'])<.001,'non-additive kernel time, use time view')
                    vals=[z['op_ms'].get(k,0) for k in labels[:-3]]
                    vals.extend([z['compute']-sum(vals),z['exposed'],z['idle']])
                else:
                    guard(kind=='time' and len(labels)==3,'invalid measure')
                    vals=[z[k] for k in ('compute','exposed','idle')]
                guard(min(vals)>-.001 and len(set(labels))==len(labels),'bad bins')
                rows.append((name,label,[max(v,0) for v in vals]))
            args=[rows,labels,kind=='comm']
        else:raise ValueError('unsupported evidence view '+typ)
        attach('plot',dict(type=typ,args=args,caption=caption))
    infer.check_text(draw)
    guard(set(data)==seen,'missing conclusions for one or more captures')
    out.mkdir(parents=True,exist_ok=False)
    render(draw,out)
    put(out/'audit.json',dict(index=fp,review=digest(a.review),claims=audit))
    put(out/'checksums.json',{x.name:digest(x) for x in sorted(out.iterdir())})
    print(out,len(audit),'findings')

def challenge(a):
    data,fp=load(a.book,'observation')
    findings={}
    for name,d in data['cases'].items():
        out=examples(d)
        out['paths']=[]
        for z in d['paths']:
            pos=[e-1 for e in z['positions']]
            r=dict(label=z['label'],indices=pos)
            if len(pos)>1:
                worst=max(pos,key=lambda i:d['steps'][i]['ms'])
                peers=[i for i in pos if i!=worst]
                q=d['steps'][worst]
                diff={k:q[k]-st.fmean(d['steps'][j][k] for j in peers) for k in ('compute','exposed','idle','ms')}
                r.update(peak_index=worst,other_indices=peers,delta_ms=diff,primary=max(('compute','exposed','idle'),key=diff.get))
                if all(d['steps'][j]['dispatch'] for j in pos):
                    r['idle_links']={k:v-st.fmean(d['steps'][j]['dispatch'][k] for j in peers) for k,v in q['dispatch'].items()}
                r['shape_signatures_agree']=all(q['signature']) and all(q['signature']==d['steps'][j]['signature'] for j in peers)
            r['uncovered']=sorted(z['comm'].items(),key=lambda kv:-kv[1])
            r['calls_not_volume']=[k for k,x in z['families'].items() if x['variants']>1 or x['clipped']]
            r['coverage']=dict(op_share=sum(x['share'] for x in z['ranking'][:a.top]),samples=len(pos),ranks=len(d['ranks']))
            out['paths'].append(r)
        findings[name]=out
    freeze(a.out,'observation',findings,dict(index=fp))

def verify_report(a):
    root=Path(a.report)
    for name,h in read(root/'checksums.json').items():guard(digest(checkpath(root/name,root))==h,'file changed '+name)
    data,fp,_=reviewed(a.book,a.review); audit=read(root/'audit.json')
    guard(audit['index']==fp and audit['review']==digest(a.review),'wrong review or source')
    for c in audit['claims']:
        guard(all(value(data,k)==v for k,v in c['evidence'].items()),'evidence drift')
    import zipfile
    from xml.etree import ElementTree as ET
    with zipfile.ZipFile(root/'report.docx') as z:
        guard(z.testzip() is None,'broken archive')
        xml=ET.fromstring(z.read('word/document.xml'))
        guard(len(xml.findall('.//{*}drawing'))==len(list(root.glob('fig-*.png'))),'figure count')
        text=''.join(xml.itertext())
        guard(all(c['claim'] in text for c in audit['claims']),'missing finding')
    print('verified',len(audit['claims']),'claims and references',len(xml.findall('.//{*}drawing')),'figures',len(xml.findall('.//{*}tbl')),'tables')
