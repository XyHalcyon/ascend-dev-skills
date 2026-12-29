"""Trial structure, workload identity and contrast eligibility, independent of scenario names."""
from core import *
import itertools
def catalogue(a):
    from lab import openrows
    sets=defaultdict(list)
    rows,_=openrows(a)
    for k,data in rows.items():
        if not data:continue
        if not all(isinstance(r,dict) for r in data):
            print(k,'non-tabular');continue
        names=tuple(sorted(set.intersection(*(set(r) for r in data))))
        sets[names].append((k,data))
    for cols,files in sets.items():
        print('files',len(files),[k for k,r in files][:a.limit])
        print('sample counts',dict(Counter(len(r) for k,r in files)))
        const={};vary={};blocks={}
        for x in cols:
            vals=[{encode(r[x]) for r in data} for k,data in files]; n=len(set.union(*vals))
            if n==1:const[x]=n
            elif max(map(len,vals))==1:blocks[x]=n
            else:vary[x]=n
        print('constant',list(const),'between files',blocks,'within',vary)
        for x in a.peek or []:
            if x in cols:print(x,[v[:140] for v in sorted({encode(r[x]) for k,data in files for r in data})[:a.limit]])
def identify(c):
    return hashlib.sha256(encode([c['source'],c['path']['request']]).encode()).hexdigest()[:16]
def controls(req,selected,outcomes):
    guard(selected and set(selected)<=req.keys(),'declare observed workload controls')
    guard(not (set(selected)&set(outcomes)),'control also declared as response')
    guard(set(outcomes)<=req.keys(),'missing outcome')
    guard(all(req[k] not in [None,'',[],{}] for k in selected),'empty control')
    # Default-deny mismatches, including nested output metadata, stream types and shape.
    return {k:v for k,v in req.items() if k not in outcomes}
def eligible(x,y):
    guard(x.get('controls') and y.get('controls'),'no workload controls')
    guard(encode(x['controls'])==encode(y['controls']),'workload mismatch')
    guard(x['path']['order']==y['path']['order'] and x['path']['ranks']==y['path']['ranks'] and
          x['path'].get('rank_ids')==y['path'].get('rank_ids'),'different paths')
    guard(x['switches'].keys()==y['switches'].keys(),'different switch schema')
    for row in (x,y):
        guard(row['switches'] and all(len(v)==1 and v[0] and any(v[0]) for v in row['switches'].values()),'absent or inconsistent factor')
    diff=[k for k,v in x['switches'].items() if y['switches'][k]!=v]
    guard(len(diff)==1,'not a single observed change')
    return diff[0]
def screen(cases):
    result={'eligible':[],'rejected':[]}
    for x,y in itertools.combinations(cases,2):
        payload={'pair':[x['uid'],y['uid']]}
        try:
            k=eligible(x,y)
            result['eligible'].append(dict(payload,factor=k,levels=[c['switches'][k] for c in (x,y)]))
        except ValueError as err:result['rejected'].append(dict(payload,reason=str(err)))
    return result
def get(cases,key):
    hits=[v for v in cases if v.get('uid')==key]
    guard(len(hits)==1,'select a unique observation uid from cases, array positions forbidden')
    return hits[0]
def parser(sp):
    p=sp.add_parser('design');p.add_argument('input',type=Path);p.add_argument('--pick',action='append',required=True);p.add_argument('--skip',action='append',default=[]);p.add_argument('--peek',nargs='+');p.add_argument('--limit',type=int,default=6)
