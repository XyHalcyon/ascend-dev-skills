from catalogue import *
import argparse
def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('operation',choices=['verify','resolve','audit'])
    cli.add_argument('root',type=Path)
    cli.add_argument('--name');cli.add_argument('--category',choices=['hardware','models'])
    cli.add_argument('--observed',nargs=2,action='append',default=[])
    cli.add_argument('--precision')
    cli.add_argument('--mapping',type=Path,help='npu-smi info -m output')
    cli.add_argument('--logical-id',type=int)
    cli.add_argument('--out',type=Path)
    a=cli.parse_args()
    guard(a.logical_id is None or a.mapping,'logical ID requires --mapping')
    guard(not a.mapping or a.operation=='resolve','use mapping with resolve')
    if a.operation=='audit':
        version,items=inventory(a.root)
        rows=[]
        for x in items.values():
            if x['category']!='hardware':continue
            check=capacity_check(x,a.precision)
            spec=x.get('performance',{})
            rows.append(dict(name=x['name'],generation=x.get('generation'),basis=check['mapping_policy'],
                metrics=check['metrics_by_type'],status=check['analysis_capabilities'],pair=check['roofline_basis'],
                conflicts=check['performance_conflicts'],family_only=spec.get('vendor_spec'),aggregate=spec.get('aggregate_reference'),
                missing=spec.get('missing_reference'),sources=x['sources']))
        result=dict(release=version,precision=a.precision,rows=rows)
    elif a.operation=='verify':
        v,all_items=inventory(a.root)
        result=dict(release=v,count=len(all_items),categories=dict(Counter(x['category'] for x in all_items.values())))
    else:
        guard(a.name,'name required')
        result=resolve(a.root,a.name,a.category,a.precision,a.observed)
        if a.mapping:
            from device_map import parse_map,binding
            guard(result.get('category')=='hardware' and result['status']=='matched','exact hardware identity required')
            link=binding(parse_map(a.mapping.read_text()),result['record'],a.logical_id)
            if link['status']!='matched':
                result=dict(query=a.name,category='hardware',status='conflict',device_ceiling=None,reason='mapping not verified')
            result['device_binding']=link
    if a.out:freeze(a.out,'observation',dict(resolution=result,registry_id=hashlib.sha256(encode(read(a.root/'manifest.json')).encode()).hexdigest()),dict(manifest=digest(a.root/'manifest.json')),quiet=True)
    print(encode(result))
