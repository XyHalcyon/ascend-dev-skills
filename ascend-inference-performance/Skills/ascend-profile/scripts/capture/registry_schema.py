from core import guard as require, Path, re
def check(item):
    c=item['category']
    require(c in ('hardware','models') and item['schema']==1 and item['revision'] and item['name'].strip(),'schema or identity')
    base={'name','category','schema','revision','aliases','sources','reviewed','analysis_limits'}
    fields=({'family','pipeline','conditional_paths','workload_inputs','snapshots','upstream_revision'}
            if c=='models' else {'generation','series','platform','units','scope','unknown','reference_only','rated','per_device','performance'})
    require(set(item)<=base|fields,'unexpected field in model or hardware entry')
    require(isinstance(item.get('aliases'),list) and item['sources'] and item.get('reviewed'),'source provenance missing')
    refs={s['id']:s for s in item['sources']}
    require(len(refs)==len(item['sources']) and all(s['locator'] and s['fields'] for s in refs.values()),'ambiguous sources')
    if c=='hardware':
        from soc_inventory import FIELDS
        soc=item['platform']
        require(set(soc)<=set(FIELDS) and all(set(fields)<=set(FIELDS[group].split()) for group,fields in soc.items()),'unexpected chip field')
        require(soc['version']['SoC_version']==item['name'] and item['generation'] and item['scope'],'wrong target')
        require('cann' in refs and re.fullmatch('[a-f0-9]{64}',refs['cann']['sha256']),'platform provenance')
        for key in ('cube_core_cnt','vector_core_cnt'):
            require(type(soc['SoCInfo'][key])==int and soc['SoCInfo'][key]>0,'invalid resources')
        if item.get('rated'):
            r=item['rated']
            require(r.get('scope')=='per_device' and r.get('source_id') in refs and r.get('verified') is True,'unverified rating')
            for x in [*r.get('peaks',{}).values(),r.get('bandwidth_GBs',1)]:
                require(type(x) in (int,float) and 0<x<float('inf'),'invalid rating')
    else:
        require(item['family'] and item['pipeline'] and item['snapshots'] and item['upstream_revision'],'missing model data')
        for s in item['snapshots']:
            require(s['variant'] and s['hashes'] and s['hashes'].keys()==s['facts'].keys(),'incomplete variant')
            for name,h in s['hashes'].items():
                require(re.fullmatch('[a-f0-9]{64}',h) and not name.startswith('/') and '..' not in Path(name).parts and
                        any(v.get('sha256')==h for v in refs.values()),'bad file signature')
            if 'component_oids' in s:
                require('component_tree' in refs and all(re.fullmatch('[a-f0-9]{40}',h)
                        and '..' not in Path(k).parts and not Path(k).is_absolute() and k not in s['hashes']
                        for k,h in s['component_oids'].items()),'invalid file identity')
            require(any(set(f)&{'model_type','_class_name','architectures'} for f in s['facts'].values()),'missing model identity')

