"""Read-only knowledge pack. No model names or chip constants in matching code."""
import hashlib,json,re,os
from pathlib import Path
from integrity import digest,require
from soc_inventory import parse_ini

def read(p):
    require(p.is_file() and not p.is_symlink() and p.stat().st_size<=16*1024*1024,'unsafe or missing JSON '+str(p))
    return json.loads(p.read_text(encoding='utf-8'))
def file_sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
from catalogue import inventory, name_key as norm, capacity_check
def get(d,key):
    for p in key.split('.'):
        if not isinstance(d,dict):return None
        d=d.get(p)
    return d
def inside(root,name):
    q=root/name
    require(not Path(name).is_absolute() and '..' not in Path(name).parts and not q.is_symlink()
            and q.resolve().is_relative_to(root.resolve()),'unsafe path '+str(name))
    return q

from registry_schema import check
def index(root,version):
    root=Path(root).resolve()
    items=[]
    for part in ('Hardware','Models'):
        for p in sorted((root/part).rglob('*.json')):
            x=read(p);check(x)
            items.append(dict(file=p.relative_to(root).as_posix(),sha256=file_sha(p),name=x['name'],category=x['category']))
    manifest=dict(schema=1,release=version,items=items)
    Catalog(root,manifest)
    path=root/'manifest.json'
    require(not path.is_symlink(),'manifest symlink')
    tmp=root/('.manifest-'+str(os.getpid()))
    with tmp.open('x') as f:json.dump(manifest,f,indent=2,ensure_ascii=False)
    tmp.replace(path)
    return dict(version=version,count=len(items),manifest=file_sha(path))

class Catalog:
    def __init__(self,root=None,manifest=None):
        self.items={'hardware':{},'models':{}};self.aliases={};self.version='empty';self.id=None
        if not root:return
        root=Path(root).resolve()
        m=manifest or read(root/'manifest.json')
        require(m['schema']==1 and m['release'] and m['items'],'empty or incompatible catalog')
        self.version,records=inventory(root,m);self.id=digest(m)
        for n,x in records.items():
            require(x.get("schema")==1,"discovery requires full static facts")
            c=x["category"]
            for alias in [n,*x["aliases"]]:self.aliases[(c,norm(alias))]=n
            self.items[c][n]=x
    def by(self,c,name):
        return self.items[c].get(self.aliases.get((c,norm(name or ''))))
    def describe(self):
        return dict(release=self.version,id=self.id,counts={k:len(v) for k,v in self.items.items()})

def hardware(pack,sku,platform=None,observed=None):
    result=dict(observed_name=sku,status='miss',conflicts=[],matched_by=None)
    item=pack.by('hardware',sku)
    if not item:
        options=[x['name'] for x in pack.items['hardware'].values() if norm(sku) in
                 (norm(x['generation']),norm(x['series']),norm(x['series'].removeprefix('Ascend')))]
        if options:result.update(status='partial',candidates=options)
        return result
    result.update(name=item['name'],generation=item['generation'],status='full',matched_by='exact_soc_identifier')
    if platform:
        f=inside(platform,item['name']+'.ini')
        if f.is_file():
            local=parse_ini(f)
            result['platform_file']=local['sha256']
            for section,values in item['platform'].items():
                for k,v in values.items():
                    if local['fields'].get(section,{}).get(k)!=v:result['conflicts'].append(section+'.'+k)
            if not result['conflicts']:result['matched_by']='exact_soc_and_platform_fields'
    for k,v in (observed or {}).items():
        expected=get(item['platform'],k)
        if expected is not None and expected!=v:result['conflicts'].append(k)
    if result['conflicts']:
        result['status']='conflict';return result
    result['knowledge']=item
    result.update(capacity_check(item,None))
    return result

def summary(config):
    keys=('model_type','architectures','_class_name','num_hidden_layers','hidden_size','num_layers',
          'num_attention_heads','num_key_value_heads','dtype','torch_dtype','num_experts_per_tok',
          'n_routed_experts','num_experts','max_position_embeddings','intermediate_size','vocab_size','patch_size')
    return {k:config[k] for k in keys if k in config and not isinstance(config[k],dict)}

def components(root,s):
    # Compare component identities to the exact publisher revision without importing code.
    expected=s.get('component_oids',{})
    observed={}
    for p in root.rglob('*'):
        if not (p.suffix=='.py' or p.name=='config.json' or p.is_symlink() and p.is_dir()):continue
        rel=p.relative_to(root).as_posix()
        if rel in s['hashes']:continue
        if p.is_symlink() or not p.is_file() or p.stat().st_size>16*1024*1024:
            observed[rel]='unverified'
            continue
        raw=p.read_bytes()
        observed[rel]=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw,usedforsecurity=False).hexdigest()
    missing=sorted(set(expected)-set(observed)) if observed else []
    different=sorted(k for k,v in observed.items() if expected.get(k)!=v)
    return dict(checked=len(observed),known=len(expected),missing=missing,changed_or_unknown=different,
                scope='config_only' if not observed else 'config_and_components',files=observed)
