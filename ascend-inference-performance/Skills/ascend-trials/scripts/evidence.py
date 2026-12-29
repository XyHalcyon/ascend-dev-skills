"""Derived, re-computable views. No mapping from names or observations to conclusions."""
from core import *
import depth
def vec(r):
    return {k:r[k] for k in ('compute','exposed','idle','ms')}
def profile(d):
    ranks=d['ranks']; spread=[]
    for j,s in enumerate(d['stages']):
        obs=[r['stages'][j] for r in ranks]
        duration=[sum(row['parts']) for row in obs]
        load=[row['parts'][0] for row in obs]
        calls=sorted(s['op'],key=s['op'].get,reverse=True)
        spread.append(dict(wall=agg(duration),compute=agg(load),share=s['ms']/d['window'],
            extrema=[ranks[load.index(f(load))]['rank'] for f in [min,max]],
            skew_ms=max(load)-st.fmean(load),
            calls={op:[r['calls'].get(op,0) for r in obs] for op in calls[:10]}))
    for j,row in enumerate(spread):
        row.update(depth.phase_load(ranks,j,d['aligned']))
        row['join_views']=depth.join_views(ranks,j,row['imbalances'])
    paths=defaultdict(list)
    all_ops=sorted(set().union(*(s.get('op',{}) for s in d['iterations'])))
    for i,t in enumerate(d['iterations']):
        counts={op:[x['steps'][i]['calls'].get(op,0) for x in ranks] for op in all_ops}
        hits={k:[x['steps'][i]['hits'][k] for x in ranks] for k in ranks[0]['steps'][i]['hits']}
        signature=encode({k:[min(v),max(v)] for k,v in {**counts,**{'host/'+k:v for k,v in hits.items()}}.items()})
        paths[hashlib.sha256(signature.encode()).hexdigest()[:12]].append(i+1)
        t['body_calls']={k:st.fmean(v) for k,v in counts.items() if max(v)}
        t['rank_disagreement']={k:v for k,v in counts.items() if len(set(v))>1}
    top=defaultdict(lambda:defaultdict(lambda:[0,0.,set()]))
    for r in ranks:
        for op,shape,dtype,layout,kernel,n,ms in r['shapes']:
            z=top[op][shape,dtype,layout];z[0]+=n;z[1]+=ms;z[2].add(kernel)
    outputs=defaultdict(Counter)
    for r in ranks:
        for op,shape,dtype,layout,s,t,f,n in r.get('outputs',[]):
            outputs[op,shape,dtype,layout][s,t,f]+=n
    shapes={}
    for op,group in top.items():
        shapes[op]=[dict(shape=key[0],dtype=key[1],layout=key[2],calls=n,ms_per_card=total/len(ranks),avg_ms=total/n,kernels=sorted(names)) for key,(n,total,names) in sorted(group.items(),key=lambda p:-p[1][1])]
    for op,variants in shapes.items():
        for row in variants:
            kinds=outputs[op,row['shape'],row['dtype'],row['layout']]
            row['outputs']=[dict(shape=s,dtype=t,layout=f,n=n) for (s,t,f),n in kinds.most_common()]
    d.update(spread=spread,signatures=list(paths.values()),shapes=shapes)
    return d
def delta(x,y):
    diff={k:y[k]-v for k,v in vec(x).items()}
    guard(abs(diff['ms']-sum(diff[k] for k in ('compute','exposed','idle')))<1e-5,'gap mismatch')
    ops={}
    for k in set(x['op'])|set(y['op']):
        a=x['op'].get(k,0);b=y['op'].get(k,0)
        row=dict(before=a,after=b,delta=b-a,present=[k in v['op'] for v in (x,y)])
        n,m=(v.get('body_calls',{}).get(k,0) for v in (x,y))
        if n and m:
            row.update(count_effect=(m-n)*a/n,per_call_effect=m*(b/m-a/n))
        ops[k]=row
    delta_comm={k:y['comm'].get(k,0)-x['comm'].get(k,0) for k in x['comm'].keys()|y['comm'].keys()}
    return dict(delta=diff,traffic=depth.restore(x,y,depth.traffic(x,y)),relative=diff['ms']/x['ms'] if x['ms'] else None,
        offset=(diff['exposed']+diff['idle'])/-diff['compute'] if diff['compute']<0 else None,
        op=ops,order=sorted(ops,key=lambda k:(-abs(ops[k]['delta']),k)),comm=delta_comm)
def brief(a):
    from review import find
    records,fp=load(a.book,'ledger')
    print(fp)
    for alias,t in records['records'].items():
        if a.alias and alias not in a.alias:continue
        print(alias)
        if 'window' in t:
            print('stages ms compute exposed idle | share, load min/max, rank counts')
            for i,(s,dist) in enumerate(zip(t['stages'],t['spread'])):
                print(i,*[round(x,2) for x in vec(s).values()],round(dist['share'],4),*[round(dist['compute'][k],2) for k in ['lo','hi']],list(dist['calls'].items())[:a.limit])
            lead=max(t['ranks'],key=lambda x:x['pre_ms'])
            for q in lead['timing'].get('prefix_tasks',[])[:a.limit]:
                print('prefix rank',lead['rank'],round(q['ms'],3),q['symbol'])
            print('exact body call signatures (one-based)',t['signatures'])
            print('steps (one-based), cost ms compute exposed idle total, comm, contributors')
            for i,x in enumerate(t['iterations']):
                print(i+1,*[round(v,2) for v in vec(x).values()],{k:round(v,2) for k,v in x['comm'].items()},[(k,round(v,2),x['body_calls'].get(k)) for k,v in sorted(x['op'].items(),key=lambda p:-p[1])[:a.limit]])
            for field in ['ranked','weighted']:
                if field in t: print(field,[(z['op'],round(z['ms'],3),round(z['share'],4)) for z in t[field][:a.limit]])
            if t['barriers']:print('barriers',encode(t['barriers'])[:750])
        elif 'cases' in t:
            for i,c in enumerate(t['cases']): print(i,c['uid'],c['source'],c['path']['request'],c['switches'],c['path']['total'],{k:round(v['median'],5) for k,v in c['metrics'].items()})
            print('eligible',encode(t['screen']['eligible']),'rejected',Counter(x['reason'] for x in t['screen']['rejected']))
        elif isinstance(t,list):
            for i,r in enumerate(t):
                if isinstance(r,dict) and 'samples' in r:print(i,r['key'],r['op'],r['shape'],r['replay'],{k:v['avg'] for k,v in r['samples'].items()})
                else:print(i,encode(r)[:120])
        elif isinstance(t,dict) and 'overall' in t:print(encode(t['overall'])[:1800])
        elif isinstance(t,dict) and 'order' in t and 'delta' in t:print(t['delta'],t['comm'],[(k,t['op'][k]) for k in t['order'][:a.limit]])
        else:print(encode(t)[:480])
def columns(a):
    import openpyxl,csv
    for p in a.files:
        if p.suffix.lower()=='.csv':
            with p.open(encoding='utf-8-sig') as f:print(p.name,next(csv.reader(f)))
        else:
            wb=openpyxl.load_workbook(p,read_only=True,data_only=True)
            for sheet in wb:
                print(p.name,sheet.title,sheet.max_row,list(next(sheet.values,())))
            wb.close()
def parser(sp):
    t=sp.add_parser('columns');t.add_argument('files',nargs='+',type=Path)
    p=sp.add_parser('brief');p.add_argument('book');p.add_argument('alias',nargs='*');p.add_argument('--limit',type=int,default=4)
