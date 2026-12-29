"""Reconcile deployment evidence without importing or executing runtime code."""
from core import *
import argparse
def inspect(src):
    if (src/'data.json').is_file():
        d,h=load(src,'inventory');v=d['knowledge'];scope='inventory'
        if (src/'knowledge_match.json').exists():guard(read(src/'knowledge_match.json')==v,'inventory summary conflicts with packet')
    else:
        raw=src/'knowledge_match.json';v=read(raw);h=digest(raw);scope='match_summary_only';d={}
    guard(isinstance(v,dict) and {'hardware','model','framework'}<=v.keys(),'incomplete match summary')
    fs=d.get('framework_changes') or {}
    modules={k:{f:m.get(f) for f in ('component','version','commit','status','analysis_status','python_files','parsed','reused')} for k,m in fs.items()}
    model=d.get('model',{});fw=d.get('framework',{});launch=fw.get('launch',{})
    env=d.get('environment',{});mapping=env.get('device_mapping') or {}
    if mapping.get('rows'):
        rows=mapping['rows']
        guard(len(set(r['chip_logic_id'] for r in rows))==len(rows),'ambiguous device map')
        guard({r['chip_name'] for r in rows}==set(v['hardware']),'hardware identity inconsistent')
    facts=dict(model=model.get('name'),variant=model.get('variant') or v.get('variant'),
        chips=sorted(v['hardware']),frameworks=modules,launch_digest=launch.get('sha256'),
        declared_flags=launch.get('flags',{}),mapping_sha=mapping.get('sha256'),
        managed_devices=len(mapping['rows']) if mapping.get('rows') else None,
        mapping_scope='management_view_only',path_evidence='static_only',inventory_id=h if d else None)
    return dict(environment_summary=v,scope=scope,deployment=facts),h
def main(args):
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('out');p.add_argument('--baseline',type=Path);a=p.parse_args(args)
    data,h=inspect(a.source);refs=dict(snapshot=h)
    if a.baseline:
        before,fp=inspect(a.baseline);refs['baseline']=fp
        left=before['deployment'];right=data['deployment']
        def stable(row):
            return {n:tuple(v.get(f) for f in ('version','commit')) for n,v in row.items()}
        delta={}
        for key in ['model','variant','chips','launch_digest','mapping_sha','frameworks']:
            x,y=left[key],right[key]
            if key=='frameworks':x,y=stable(x),stable(y)
            delta[key]='unknown' if not x or not y or (key=='frameworks' and x==y and any(not all(v) for v in x.values())) else ('matched_fields' if x==y else 'changed')
        data['comparison']=delta
    freeze(a.out,'observation',data,refs)
