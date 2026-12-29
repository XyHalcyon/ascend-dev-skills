"""Read or index only model and SoC metadata."""
import argparse
from pathlib import Path
from integrity import require,encode
import catalog as ck

def main(argv):
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=('verify','index','check-platform'))
    p.add_argument('--knowledge-dir',type=Path,required=True)
    p.add_argument('--release')
    p.add_argument('--platform-dir',type=Path)
    a=p.parse_args(argv)
    if a.action=='index':
        require(a.release,'specify --release')
        r=ck.index(a.knowledge_dir,a.release)
    else:
        pack=ck.Catalog(a.knowledge_dir);r=pack.describe()
        if a.action=='check-platform':
            require(a.platform_dir,'provide --platform-dir')
            results={}
            for name,ref in pack.items['hardware'].items():
                x=ck.hardware(pack,name,a.platform_dir)
                match=x.get('platform_file')==next(s['sha256'] for s in ref['sources'] if s['id']=='cann')
                results[name]=dict(fields=x.get('matched_by')=='exact_soc_and_platform_fields' and x['status']=='full',sha256=match)
            r.update(targets=results,passed=sum(all(y.values()) for y in results.values()))
            if r['passed']!=len(results):print(encode(r));raise SystemExit(2)
    return r
