"""Reconstruct a static match and validate the observed deployment before using a ceiling."""
from catalogue import *
import argparse
def main(argv):
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path);p.add_argument('record');p.add_argument('out')
    p.add_argument('--inventory',action='append',default=[]);a=p.parse_args(argv)
    d,h=load(a.record,'observation');obs=d['resolution'];refs={'record':h}
    registry=hashlib.sha256(encode(read(a.root/'manifest.json')).encode()).hexdigest()
    guard(d['registry_id']==registry,'catalog version differs')
    guard(obs.get('status')=='matched','unresolved identity')
    cat=obs['category'];r=resolve(a.root,obs.get('query') or obs['identity'],cat,obs.get('precision'),[(k,encode(v)) for k,v in obs.get('checked',{}).items()])
    guard(r.get('status')=='matched','catalog no longer matches')
    link=obs.get('device_binding')
    guard({k:v for k,v in obs.items() if k!='device_binding'}==r,'catalog content or capacity mismatch')
    if link:
        guard(cat=='hardware' and link.get('status')=='matched' and not link.get('aggregate_allowed') and not link.get('rank_map'),'unverified mapping')
        ids=[x['chip_logic_id'] for x in link['devices']]
        guard(ids and len(ids)==len(set(ids)),'ambiguous logical identifiers')
        names={name_key(s) for s in [r['identity'],*r['record'].get('aliases',[])]}
        guard(all(name_key(row['chip_name']) in names for row in link['devices']),'chip mismatch')
    for i,path in enumerate(a.inventory):
        inv,z=load(path,'inventory');refs['inventory'+str(i)]=z
        guard((inv['knowledge'].get('pack') or {}).get('id')==registry,'inventory uses different catalog')
        matches=inv['hardware'] if cat=='hardware' else [inv['model']]
        guard(matches and all(x.get('name')==r.get('identity') and x.get('status')=='full' for x in matches),'deployment identity mismatch or partial match')
        if cat=='hardware':
            env=inv.get('environment',{});table=env.get('device_mapping') or {}
            guard(env.get('mapping_status')!='unresolved','conflicting management mapping')
            if link and table:
                guard(link.get('sha256')==table.get('sha256') and all(row in table['rows'] for row in link['devices']),'inventory mapping mismatch')
    freeze(a.out,'observation',dict(resolution=obs,registry_id=registry,verified_inventories=len(a.inventory),
            mapping_scope='management_identity_only',precision=r.get('precision')),refs)
