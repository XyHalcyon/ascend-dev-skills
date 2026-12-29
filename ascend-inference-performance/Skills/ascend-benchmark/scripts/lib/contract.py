"""Shared portable handoff. Nothing here starts a collection or mutates an input."""
from core import *
import argparse
FIELDS=('project','environment','model','hardware','deployment','workload','run','request','measurement')
PRODUCER='unknown'
CONTEXT={}
def init(name):
    global PRODUCER
    PRODUCER=name
    if sys.argv[1:2]==['inspect-input']:
        p=argparse.ArgumentParser()
        p.add_argument('path');p.add_argument('--kind')
        a=p.parse_args(sys.argv[2:])
        obj,fp=packet(a.path,a.kind)
        print(encode(dict(id=fp,kind=obj['kind'],meta=obj.get('meta'),fields=sorted(obj['data']))))
        sys.exit()
    while sys.argv[1:2]==['--context-id']:
        guard(len(sys.argv)>3,'expected --context-id FIELD VALUE before command')
        field,val=sys.argv[2:4]
        guard(field in FIELDS and val.strip(),'invalid context id')
        bind(CONTEXT,field,val);del sys.argv[1:4]
    if sys.argv[1:2]==['knowledge']:
        import kb_cli
        del sys.argv[1];kb_cli.main();sys.exit()

def service(payload):
    rows=payload['rows'];labels=payload['versions']
    guard(labels and len(set(labels))==len(labels) and all(isinstance(x,str) and x for x in labels),'invalid versions')
    base=dict(labels=labels,scope=payload.get('scope'),excluded=payload.get('excluded'),warmups=payload.get('warmups'),
              deployment=payload.get('identity',{}),inventory_ref=payload.get('inventory_ref'))
    if payload.get('service_inventories'):
        base['service_inventories']=payload['service_inventories']
    if not rows:
        guard(payload.get('streams'),'missing stream samples')
        return 'client_stream',dict(**base,client_records=payload['streams'],client_summary=payload['language'])
    guard(not payload.get('streams'),'mixed measurements')
    fields=['case','scenario','workload','replicate']
    sets=[{} for _ in labels]
    for row in rows:
        guard(row['version'] in labels and type(row['seconds']) in (float,int) and 0<row['seconds']<math.inf,'invalid service time')
        guard(row.get('unit','s')=='s' and row.get('ok',True) is True and not row.get('warmup') and not row.get('compiling')
              and row.get('quality',True) is True and row.get('phase','formal') in ('formal','benchmark'),'invalid formal sample')
        key=tuple(str(row.get(k,'')) for k in fields)
        guard(all(key[:2]),'missing key')
        bind(sets[labels.index(row['version'])],key,row)
    ids=sorted(sets[0])
    guard(ids and all(set(z)==set(ids) for z in sets),'incomplete pairs')
    metrics=['seconds'];units={'seconds':'s'}
    if all(r.get('memory_mb') is not None for r in rows):
        guard(all(type(r['memory_mb']) in (int,float) and 0<=r['memory_mb']<math.inf for r in rows),'invalid memory')
        metrics.append('memory_mb');units['memory_mb']='MB'
    limits=[k for k in ('basic_s','challenge_s') if any(k in r for r in rows)]
    def target(r,k):
        x=r.get(k)
        return float(x) if x is not None and 0<float(x)<math.inf else None
    targets=[{i:{k:target(z[i],k) for k in limits} for i in ids} for z in sets]
    def stats(xs):
        v=agg(xs)
        if v['n']<20:v['p95']=None
        return v
    def compare(span):
        out={}
        for metric in metrics:
            series=[[z[i][metric] for i in span] for z in sets]
            item=out[metric]=dict(values=[stats(g) for g in series])
            if len(series)==2:
                x,y=series
                item.update(delta=stats(b-a for a,b in zip(x,y)),lower=sum(a>b for a,b in zip(x,y)),
                            reduction=1-sum(y)/sum(x) if sum(x) else None)
            for col in limits if metric=='seconds' else []:
                levels=[[t[i][col] for i in span] for t in targets]
                eligible=[[a<=b for a,b in zip(xs,l) if b is not None] for xs,l in zip(series,levels)]
                item.setdefault('targets',{})[col]=dict(passed=list(map(sum,eligible)),eligible=list(map(len,eligible)),
                    identical=all(l==levels[0] for l in levels),excluded=[len(span)-len(t) for t in eligible])
        return out
    groups={f:{v:compare([i for i in ids if i[j]==v]) for v in sorted({i[j] for i in ids})} for j,f in enumerate(fields) if j}
    checks=[dict(unique=len(z),key_digest=hashlib.sha256(encode(ids).encode()).hexdigest()) for z in sets]
    inspection={}
    for col in sorted({k for r in rows for k in r.get('attributes',{})}):
        vals=[[z[i].get('attributes',{}).get(col) for z in sets] for i in ids]
        inspection[col]=dict(equal=sum(None not in v and len(set(v))==1 for v in vals),missing=sum(None in v for v in vals),
            distinct=[len(set(v)) for v in zip(*vals)],disagreements=[i for i,v in enumerate(vals) if len(set(v))>1])
    return 'service',dict(**base,identity=dict(fields=fields,matched=len(ids),unpaired=0,checks=checks,inspection=inspection),
        metrics=metrics,units=units,overall=compare(ids),groups=groups,target_values=[[z[i] for z in targets] for i in ids] if limits else [],
        samples=[[list(i),*[[z[i][k] for k in metrics] for z in sets]] for i in ids],formal_rows=rows)

def envelope(kind,data,sources,producer=None,context=None,**extra):
    ids=dict(context if context is not None else CONTEXT)
    if kind=='inventory':
        guard(all(k in data for k in ('model','hardware','knowledge')),'inventory fields missing')
        data=dict(data)
        if 'identity' in data:data['discovery']=data.pop('identity')
    if kind=='service':
        guard(all(k in data for k in ('samples','overall','metrics','identity','units','labels')),'incomplete service')
    if kind=='benchmark':kind,data=service(data)
    return dict(format='observations/1',kind=kind,data=data,sources=sources,
                meta=dict(contract='ascend/1',producer=producer or PRODUCER,ids=ids,**extra))

def legacy(obj,context=None):
    body=dict(obj);fp=body.pop('sha256')
    guard(hashlib.sha256(encode(body).encode()).hexdigest()==fp,'legacy digest mismatch')
    guard(body['schema']=='ascend.evidence/1' and (body['producer'],body['kind']) in
          (('S1','inventory'),('S2','benchmark')) and body['units']['seconds']=='s' and body['measurement_id'],'invalid legacy envelope')
    guard(body['sources'] and all(re.fullmatch('[a-f0-9]{64}',v) for v in body['sources'].values()),'invalid source')
    return envelope(body['kind'],body['payload'],body['sources'],body['producer'],context,
                    legacy_sha256=fp,measurement_id=body['measurement_id'],units=body['units'])

def write(out,obj):
    p=Path(out);guard(not (p/'data.json').exists() and not (p/'id').exists(),'existing evidence')
    put(p/'data.json',obj)
    fp=digest(p/'data.json');(p/'id').write_text(fp)
    return fp

def packet(path,kind=None):
    p=Path(path)
    if p.is_file() and p.name in ('data.json','result.json'):p=p.parent
    if (p/'data.json').exists() or (p/'id').exists():
        fp=digest(p/'data.json');guard(fp==(p/'id').read_text(),'evidence changed')
        obj=read(p/'data.json')
        guard(obj.get('format')=='observations/1','wrong evidence type')
        meta=obj.get('meta',{})
        if 'meta' in obj:
            guard(meta.get('contract')=='ascend/1' and set(meta['ids'])<=set(FIELDS) and
                  all(isinstance(v,str) and v.strip() for v in meta['ids'].values()),'unknown contract or invalid ids')
        if 'legacy_sha256' in meta and ((p/'result.json').exists() or (p/'manifest.json').exists()):
            guard(obj==legacy(read(p/'result.json'),meta['ids']),'dual output mismatch')
    else:
        raw=read(p/'result.json');obj=legacy(raw,{});fp=raw['sha256']
        if (p/'manifest.json').exists():
            m=read(p/'manifest.json')
            guard('data.json' not in m and m['result.json']==digest(p/'result.json'),'legacy manifest mismatch')
    guard(isinstance(obj.get('kind'),str) and isinstance(obj.get('sources'),dict) and isinstance(obj.get('data'),dict),'invalid evidence fields')
    if obj['kind']=='service':
        s=obj['data']
        guard(all(k in s for k in ('labels','metrics','units','samples','overall','identity','groups')) and
              all(k in s['units'] and k in s['overall'] for k in s['metrics']) and
              len(s['samples'])==s['identity']['matched'],'incomplete service packet')
    if obj['kind']=='inventory' and (p/'checksums.json').is_file():
        guard(obj['sources']['inventory_files']==digest(p/'checksums.json'),'inventory source mismatch')
    guard(not kind or kind==obj['kind'],'wrong evidence type')
    return obj,fp

def compare_ids(index,strict):
    result={}
    for field in FIELDS:
        vals={name:x['ids'].get(field) for name,x in index.items()}
        known=set(vals.values())-{None}
        state='different' if len(known)>1 else 'missing' if None in vals.values() else 'equal'
        if field in strict:guard(state=='equal','missing or conflicting '+field)
        if known:result[field]=dict(state=state,values=vals)
    return result

def relationships(records,index,refs):
    """Compare original artifacts, never equate device ranks with declared SKU counts."""
    inv={a:records[a] for a,m in index.items() if m['kind']=='inventory'}
    report=dict(inventory_links={},catalog_links=[],profile_ranks={},warnings=[])
    for alias,meta in index.items():
        rec=records[alias]
        if meta['kind']=='device':report['profile_ranks'][alias]=rec.get('count')
        if meta['kind'] in ('client_stream','service'):
            bindings=rec.get('service_inventories')
            if bindings:
                guard(not rec.get('inventory_ref') and set(bindings)=={r.get('service') for r in rec['formal_rows']},'invalid service bindings')
                for name,fp in bindings.items():
                    hits=[a for a in inv if refs[a]==fp]
                    guard(not inv or hits,'missing inventory for service '+name)
                    report['inventory_links'][alias+'/'+name]=hits
                    if not hits:report['warnings'].append(alias+'/'+name+' inventory unavailable')
                continue
            target=rec.get('inventory_ref')
            hits=[a for a in inv if refs[a]==target]
            guard(not target or not inv or hits,'benchmark inventory digest mismatch')
            report['inventory_links'][alias]=hits
            if not hits:report['warnings'].append(alias+' has no bound inventory in this pool')
        if meta['kind']!='observation' or not rec.get('resolution',{}).get('category'):continue
        res=rec['resolution'];cat=res['category']
        for name,env in inv.items():
            items=env['hardware'] if cat=='hardware' else [env['model']]
            matched=[x for x in items if x.get('name')==res.get('identity') and x.get('status')=='full']
            static=env['knowledge'].get('pack') or {}
            same=bool(static.get('id') and static['id']==rec.get('registry_id'))
            verified=same and bool(matched) and res['status']=='matched'
            if cat=='hardware':
                observed=env.get('environment',{});link=res.get('device_binding')
                table=observed.get('device_mapping')
                if observed.get('mapping_status')=='unresolved':verified=False
                if table and link:
                    verified=verified and link['status']=='matched' and all(r in table['rows'] for r in link['devices'])
                elif table and len(items)>1:
                    verified=False
                    report['warnings'].append('select a logical ID for mixed inventory')
            report['catalog_links'].append(dict(inventory=name,knowledge=alias,category=cat,
                registry_equal=same,verified=verified,capacity_available=verified and bool(res.get('device_ceiling')),
                capabilities=res.get('analysis_capabilities',{}) if verified else {}))
            if not verified:report['warnings'].append(name+' / '+alias+' static identity or catalog not verified')
    return report
