"""Strict standalone static registry. No framework or deployment conclusions."""
from core import *

def name_key(s):return re.sub(r'\s+','',s).casefold()

def inventory(root,manifest=None):
    root=Path(root);m=manifest if manifest is not None else read(root/'manifest.json');items={}
    guard(manifest is not None or not (root/'manifest.json').is_symlink(),'manifest symlink')
    guard(m.get('schema')==1 and m.get('release'),'unknown catalog schema or missing release')
    paths=set()
    for row in m['items']:
        rel=Path(row['file'])
        guard(not rel.is_absolute() and '..' not in rel.parts and not (root/rel).is_symlink(),'unsafe file')
        file=checkpath(root/rel,root)
        guard(file.resolve() not in paths and file.suffix=='.json' and digest(file)==row['sha256'],'catalog mismatch')
        paths.add(file.resolve())
        x=read(file);cat=row['category']
        guard(cat in ('hardware','models') and x.get('category')==cat and x['name']==row['name'],'invalid item')
        guard(x.get('revision') and x.get('sources') and all(s.get('id') and s.get('locator') for s in x['sources']),'missing source')
        guard(len(x['sources'])==len({s['id'] for s in x['sources']}),'duplicate source')
        if 'schema' in x:
            from registry_schema import check
            check(x)
        if cat=='hardware':
            from performance import validate
            validate(x)
        bind(items,x['name'],x)
    if any('schema' in x for x in items.values()):
        guard(all(x.get('schema')==1 for x in items.values()),'mixed registry profiles')
        names=set();signatures=set()
        indexed={r['file'] for r in m['items']}
        guard(indexed=={p.relative_to(root).as_posix() for part in ('Models','Hardware') for p in (root/part).rglob('*.json')},'missing or unindexed file')
        for r in m['items']:
            x=items[r['name']]
            guard(Path(r['file']).parts[0]==x['category'].capitalize(),'wrong registry folder')
            for alias in [x['name'],*x['aliases']]:
                key=(x['category'],name_key(alias))
                guard(key[1] and key not in names,'duplicate alias')
                names.add(key)
            for snapshot in x.get('snapshots',[]):
                sig=encode(snapshot['hashes'])
                guard(sig not in signatures,'ambiguous model signature')
                signatures.add(sig)
    return m['release'],items

def locate(x,path):
    for k in path.split('/'):
        k=k.replace('~1','/').replace('~0','~')
        if isinstance(x,list):
            if not k.isascii() or not k.isdecimal():raise ValueError('invalid array index')
            x=x[int(k)]
        elif isinstance(x,dict):x=x[k]
        else:raise KeyError(k)
    return x

from performance import capacity_check
def resolve(root,token,category=None,precision=None,observed=()):
    release,items=inventory(root)
    hits=[x for x in items.values() if (not category or x['category']==category)
          and name_key(token) in {name_key(s) for s in [x['name'],*x.get('aliases',[])] if s}]
    report=dict(query=token,release=release,status='miss',device_ceiling=None,precision=precision)
    if not hits:
        candidates=[x['name'] for x in items.values() if x['category']=='hardware' and category in (None,'hardware')
                    and name_key(token) and any(name_key(token)==name_key(s) for s in (x.get('generation',''),x.get('series',''),x.get('series','').removeprefix('Ascend')))]
        return dict(report,status='partial',candidates=candidates) if candidates else report
    if len(hits)>1:return dict(report,status='ambiguous',choices=[x['name'] for x in hits])
    x=hits[0];conflicts=[];missing=[];claims={}
    for k,v in observed:
        try:value=json.loads(v)
        except ValueError:value=v
        bind(claims,k,value)
        try:expected=locate(x,k)
        except (IndexError,KeyError,ValueError,TypeError):missing.append(k);continue
        if expected!=value or isinstance(value,bool)!=isinstance(expected,bool):
            conflicts.append(dict(path=k,catalog=expected,observed=value))
    name=x['name']
    if x['category']=='hardware':
        sku=x.get('platform',{}).get('version',{}).get('SoC_version')
        if sku and sku!=name:conflicts.append(dict(path='platform/version/SoC_version',catalog=name,observed=sku))
    report.update(identity=name,category=x['category'],revision=x['revision'],conflicts=conflicts,missing=missing,checked=claims)
    if conflicts:return dict(report,status='conflict')
    if missing:return dict(report,status='partial')
    report.update(record=x,status='matched')
    # A catalog hit alone never certifies a theoretical capacity or a deployed branch.
    if x['category']=='hardware':
        verdict=capacity_check(x,precision)
        report.update(verdict)
    return report
