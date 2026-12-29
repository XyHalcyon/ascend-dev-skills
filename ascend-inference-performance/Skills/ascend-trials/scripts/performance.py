"""Independent, unit-aware hardware evidence. Measured rates belong to the experiment."""
from core import guard,math,defaultdict

def dtype(s):
    k=(s or '').strip().upper().removeprefix('DT_')
    return {'BFLOAT16':'BF16','FLOAT16':'FP16','HALF':'FP16','FLOAT':'FP32','FLOAT32':'FP32'}.get(k,k)

def unit(k):
    return 'GB/s' if k=='HBM' else 'TOPS' if k.startswith(('INT','UINT')) else 'TFLOPS'

def positive(n):return type(n) in (int,float) and 0<n<math.inf

def validate(x):
    if 'performance' not in x:return
    spec=x['performance'];refs={s['id'] for s in x['sources']}
    guard(spec.get('schema')==1 and isinstance(spec.get('metrics'),list),'hardware performance schema')
    sources={s['id']:s for s in x['sources']}
    policy=spec.get('mapping')
    if policy:
        guard(policy['allow_scaling'] is False and policy['key']==['npu_id','chip_id'] and
              policy['logical']=='chip_logic_id' and policy['device_basis'] in ('full_chip','single_die','full_soc_target'),'invalid device scope')
        if 'source_id' in policy:guard(policy['source_id'] in refs,'missing mapping source')
        if 'bare_metal_devices_per_npu' in policy:guard(type(policy['bare_metal_devices_per_npu'])==int and policy['bare_metal_devices_per_npu']>0,'bad device count')
    for key in ('vendor_spec','aggregate_reference'):
        table=spec.get(key)
        if not table:continue
        guard(table['automatic_use'] is False and table['source_id'] in refs,'not a device rating')
        if key=='vendor_spec':
            guard(sources[table['source_id']].get('kind')=='vendor' and table['scope']=='chip_family','invalid family source')
            for k in ('cube_cores','vector_cores','memory_GB','memory_TBs','L2_MB'):
                guard(table[k] and all(map(positive,table[k])),'bad family resources')
            for k in ('cube','vector','combined'):
                guard(table[k] and all(len(v)==len(table['cube_cores']) and all(map(positive,v)) for v in table[k].values()),'bad family tier')
        else:
            guard(table['scope']=='whole_chip' and table['engine']=='cube_plus_vector' and all(positive(v) for k in ('TFLOPS','TOPS') for v in table[k].values()),'invalid aggregate')
    guide=spec.get('guide')
    if guide:guard(guide['source_id'] in refs and positive(guide['watermark']) and guide['watermark']<1,'invalid guide')
    for row in spec.get('conflicts',[]):
        guard(row['source_id'] in refs and row['scope'] and row['reason'] and positive(row['value']) and row['unit']==unit(row['metric']),'invalid conflict')
    for r in spec['metrics']:
        k=r['metric']
        guard(r.get('engine','memory' if k=='HBM' else 'matrix') in (('memory',) if k=='HBM' else ('cube','matrix')),'wrong execution engine')
        if r.get('verified') and policy:guard(sources.get(r['source_id'],{}).get('kind')=='vendor','no vendor rating')
        guard(k and k==dtype(k) and r['source_id'] in refs and r['sku']==x['name'] and r['scope']=='per_device','invalid hardware binding')
        guard(r['operation']==('memory' if k=='HBM' else 'dense_matrix') and r['unit']==unit(k) and positive(r['value']),'invalid metric or unit')
        guard(r['level'] in ('rated','engineering_reference') and r['verified'] is (r['level']=='rated'),'invalid rating')
        for old in x.get('reference_only',[]):
            if r['level']!='engineering_reference' or old.get('source_id')!=r['source_id']:continue
            v=old.get('bandwidth_GBs') if k=='HBM' else old.get('peaks',{}).get(k)
            guard(v is None or v==r['value'],'legacy reference drift')

def capacity_check(record,precision):
    validate(record)
    spec=record.get('performance',{})
    candidates=defaultdict(list)
    for row in spec.get('metrics',[]):candidates[row['metric']].append(row)
    problems=[];refs={s['id'] for s in record['sources']}
    def import_old(item,rated):
        if not isinstance(item,dict) or not item:return
        key=item.get('source_id')
        checks=dict(scope=item.get('scope')==('per_device' if rated else 'engineering_scenario'),
                    verified=item.get('verified') is True if rated else item.get('usable_as_device_peak') is False,
                    sku=item.get('sku')==record['name'],source_id=key in refs)
        if not all(checks.values()):
            if rated:problems.extend(k for k,v in checks.items() if not v)
            return
        for kind,value in [*item.get('peaks',{}).items(),('HBM',item.get('bandwidth_GBs'))]:
            k=dtype(kind)
            if not positive(value) or not k:continue
            if not rated and k.startswith(('INT','UINT')) and item.get('peak_units',{}).get(k)!=unit(k):continue
            candidates[k].append(dict(metric=k,value=value,unit=unit(k),source_id=key,scope='per_device',
                sku=record['name'],level='rated' if rated else 'engineering_reference',verified=rated))
    for field in ('per_device','rated'):import_old(record.get(field),True)
    if not spec:
        for item in record.get('reference_only',[]):import_old(item,False)
    conflicts=list(spec.get('conflicts',[]));selected={}
    for k,rows in candidates.items():
        group=[r for r in rows if r['verified']] or rows
        if len({r['value'] for r in group})>1:
            conflicts.append(dict(metric=k,reason='conflicting values at same level',candidates=group))
            continue
        selected[k]=group[0]
    p=dtype(precision);guard(p!='HBM','expected compute precision')
    peak=selected.get(p);bw=selected.get('HBM')
    def state(*items):
        if not all(items):return 'insufficient'
        return 'rated' if all(r['verified'] for r in items) else 'conditional'
    caps=dict(compute_efficiency=state(peak),memory_efficiency=state(bw),roofline=state(peak,bw))
    if not p:problems.append('precision')
    if state(peak)!='rated':problems.append('peak')
    if state(bw)!='rated':problems.append('bandwidth_GBs')
    limits=None;pair=None
    if peak and bw:
        pair=dict(peak_T=peak['value'],unit=peak['unit'],bandwidth_GBs=bw['value'],ridge=1000*peak['value']/bw['value'],
                  level=caps['roofline'],sources=[peak['source_id'],bw['source_id']])
        if caps['roofline']=='rated':
            limits=dict(peak_T=peak['value'],bandwidth_GBs=bw['value'],source=peak['source_id'] if peak['source_id']==bw['source_id'] else pair['sources'])
    return dict(mapping_policy=spec.get('mapping'),device_ceiling=limits,ceiling_gaps=sorted(set(problems)),performance_conflicts=conflicts,
        selected_precision=p,metrics_by_type=selected,analysis_capabilities=caps,roofline_basis=pair,
        engineering_reference={k:v for k,v in selected.items() if not v['verified']},
        rated_performance={k:v for k,v in selected.items() if v['verified']},guide=spec.get('guide',{}))
