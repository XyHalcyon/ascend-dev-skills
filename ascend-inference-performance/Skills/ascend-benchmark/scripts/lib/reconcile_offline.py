"""Validate service identities and elapsed seconds across two exports."""
from core import *
import argparse
def index(d):
    out={};ids=set()
    for r in d['formal_rows']:
        key=tuple(str(r[k]) for k in ('service','version','case','scenario','replicate'))
        guard(key not in out and type(r['seconds']) in (int,float) and math.isfinite(r['seconds']) and r['seconds']>0,'ambiguous or invalid request')
        guard(not r.get('warmup') and not r.get('compiling') and r.get('ok',True) is True and r.get('quality',True) is True and r.get('phase','formal') in ('formal','benchmark'),'non-formal request')
        if r.get('request_id'):
            guard(r['request_id'] not in ids,'duplicate request identifier');ids.add(r['request_id'])
        o=r.get('observed') or {}
        guard(all(k not in o or str(o[k])==str(r[k]) for k in ('case','scenario')),'observed request mismatch')
        out[key]=r
    guard(out,'empty sample')
    return out
def main(args):
    p=argparse.ArgumentParser();p.add_argument('packet');p.add_argument('out');p.add_argument('--compare')
    p.add_argument('--inventory',action='append',default=[]);a=p.parse_args(args)
    d,h=load(a.packet,'service');x=index(d);refs={'service':h}
    if a.compare:
        v,k=load(a.compare,'service');y=index(v);refs['comparison']=k
        guard(v.get('scope')==d.get('scope'),'different duration scope')
        guard(x.keys()==y.keys(),'different request sets')
        for i,r in x.items():
            for f in ('seconds','memory_mb'):
                if r.get(f)!=None and y[i].get(f)!=None:guard(math.isclose(r[f],y[i][f],abs_tol=1e-6),'changed '+f+' '+str(i))
    bindings=d.get('service_inventories') or {}
    if bindings:guard(set(bindings)=={r['service'] for r in x.values()},'incorrect deployment set')
    inventories={}
    for i,src in enumerate(a.inventory):
        inv,h1=load(src,'inventory');bind(inventories,h1,inv);refs['inventory'+str(i)]=h1
    if inventories:
        guard(set(bindings.values())<=set(inventories),'mismatched service inventory')
        if d.get('inventory_ref'):guard(d['inventory_ref'] in inventories,'inventory not found')
    groups=defaultdict(list)
    for r in x.values():
        o=r.get('observed') or {}
        groups[tuple(str(r.get(k) or '') for k in ('version','service','scenario','case','input_digest','workload'))+(o.get('steps_requested'),)].append(r['seconds'])
    results=[dict(version=k[0],service=k[1],scenario=k[2],case=k[3],input_digest=k[4],workload=k[5],steps=k[6],
                  repeats=len(times),median_s=st.median(times),range_s=[min(times),max(times)],
                  scope='single_observation' if len(times)==1 else ('repeated_identity' if k[4] else 'input_unverified')) for k,times in groups.items()]
    freeze(a.out,'observation',dict(formal=len(x),paired=len(x) if a.compare else None,excluded_warmups=d.get('warmups'),
           inventory_verified=bool(inventories and (bindings or d.get('inventory_ref'))),groups=results),refs)
