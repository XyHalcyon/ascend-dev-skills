"""Static discovery is also available inside S2/S3 for stand-alone plans."""
from pathlib import Path
import discovery
from bridge import read,sha,publish
def inventory(args):
    if '--mode' not in args and not any(v.startswith('--mode=') for v in args):
        args=args+['--mode','standard' if '--knowledge-dir' in args else 'empty']
    opts=discovery.main(['discover',*args])
    out=Path(next((v.split('=',1)[1] for v in args if v.startswith('--output=')),None) or args[args.index('--output')+1]).resolve()
    get=lambda name:read(out/(name+'.json'))
    data=dict(model=get('model_architecture'),hardware=get('hardware_profile'),knowledge=opts,
              framework=get('framework_analysis'),paths=get('execution_paths'),identity=get('discovery'))
    for key in ('environment','parallel_strategy','inference_pipeline','optimization_inventory','framework_changes'):
        if (out/(key+'.json')).is_file():data[key]=get(key)
    return publish(out,'S1',data,{'inventory_files':sha(out/'checksums.json')},(out/'DiscoveryReport.md').read_text())
