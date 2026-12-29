"""Match local model configuration and inspect unmatched source in S1."""
from pathlib import Path
from catalog import read,file_sha,inside,summary,components,get
from integrity import require

def model(pack,path,hint=None):
    root=Path(path).resolve(strict=True)
    require(root.is_dir(),'provide one model root or partition')
    inputs={}
    for name in ('model_index.json','config.json','transformer/config.json','text_config.json'):
        f=inside(root,name)
        if f.is_file():inputs[name]=read(f)
    require(inputs,'no readable model configuration')
    matches=[];hashed={k:file_sha(root/k) for k in inputs}
    out=dict(status='miss',files=hashed,observed={},deep_scan=False,conflicts=[])
    for n,item in pack.items['models'].items():
        for s in item['snapshots']:
            for rel in s['hashes']:
                if rel not in inputs:
                    p=inside(root,rel)
                    if p.is_file():inputs[rel]=read(p);hashed[rel]=file_sha(p)
            agree=0;diff={};incompatible=[]
            for rel,keys in s['facts'].items():
                for k,v in keys.items():
                    q=get(inputs.get(rel),k)
                    if q!=v:
                        name=rel+'#'+k
                        diff[name]=dict(expected=v,observed=q)
                        if k in ('model_type','_class_name','architectures') and q is not None:incompatible.append(name)
                    elif k in ('model_type','_class_name','architectures'):agree+=1
            exact=all(hashed.get(k)==h for k,h in s['hashes'].items()) and not diff
            if exact or agree:matches.append(((int(exact),agree,-len(diff)),item,s,diff,incompatible))
    matches.sort(key=lambda t:t[0],reverse=True)
    named=pack.by('models',hint)
    if matches and (len(matches)==1 or matches[0][0]>matches[1][0]):
        score,item,s,diff,bad=matches[0]
        out.update(name=item['name'],variant=s['variant'],differences=diff)
        if hint and (not named or named['name']!=item['name']):bad.append('declared_model')
        if score[0]:out['components']=components(root,s)
        if bad:out.update(status='conflict',conflicts=bad)
        elif score[0] and (set(hashed)!=set(s['hashes']) or out['components']['missing'] or out['components']['changed_or_unknown']):
            out.update(status='partial',config_match=True,reason='additional model config or local Python overrides')
        elif score[0]:
            out.update(status='full',matched_by='publisher_config_sha256',knowledge={
                **{k:v for k,v in item.items() if k!='snapshots'},'snapshot':s})
            return out
        else:out.update(status='partial',family_candidate=item['family'])
    elif matches:
        out.update(status='partial',candidates=sorted({x[1]['name'] for x in matches}))
        if named and named['name'] not in out['candidates']:out.update(status='conflict',conflicts=['declared_model'])
    elif named:out.update(status='conflict',conflicts=['declared_model'])
    out['deep_scan']=True
    for rel,x in inputs.items():
        out['observed'][rel]={k:summary(y) for k,y in [('$',x)]+list(x.items()) if isinstance(y,dict) and summary(y)}
    from model_map import graph
    evidence=graph(root)
    out['implementation']={k:evidence[k] for k in ('symbols','branch_candidates','hook_candidates','route_candidates')}
    out['implementation']['files']={k:v['sha'] for k,v in evidence['provenance']['files'].items()}
    return out

