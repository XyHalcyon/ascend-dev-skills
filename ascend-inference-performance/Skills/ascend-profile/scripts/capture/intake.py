"""Read-only discovery. Input files are data, never imported as code."""
import csv,json,re,statistics as st
from pathlib import Path
from profile_data import check
from io_data import read
KB=Path(__file__).resolve().parent
def write(f,d):
    f.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False))
def natural(s):return [(0,int(x)) if x.isdigit() else (1,x.lower()) for x in re.split(r'(\d+)',s)]
DEFS={}
def definitions(kind):
    if kind in DEFS:return DEFS[kind]
    return [read(f) for f in sorted((KB/kind).glob('*.json'))]
def lookup(kind,key,extra=None):
    if extra:
        result=read(Path(extra))
        check(key in [None,'unknown','未标注',result['name']]+result.get('aliases',[]),'knowledge identity mismatch')
        return result
    if not key:return {}
    values=definitions(kind)
    matches=[d for d in values if key.casefold() in [s.casefold() for s in [d['name']]+d.get('aliases',[])]]
    check(len(matches)<=1,'ambiguous knowledge entry')
    if not matches:return {}
    result=matches[0]
    if result.get('extends'):
        parent=next(r for r in values if r['name']==result['extends'])
        return {**parent,**result}
    return result

def native_model(root):
    f=root/'config.json'
    if not f.exists():return {}
    obj=read(f)
    if not isinstance(obj,dict) or 'model_type' not in obj:return {}
    key=str(obj['model_type'])
    known=next((d['name'] for d in definitions('models') if d.get('variant_regex') and re.fullmatch(d['variant_regex'],key,re.I)),key)
    record=lookup('models',known)
    return dict(name=record.get('name',key),variant=key,config={k:obj[k] for k in sorted(set(record.get('inspect',[]))|set('architectures hidden_size num_hidden_layers num_attention_heads num_key_value_heads intermediate_size torch_dtype vocab_size num_experts num_local_experts'.split())) if k in obj})

def version(path):
    for part in reversed(Path(path).parts):
        m=re.search(r'(?i)(?:^|[-_. ])(v\d+(?:\.\d+)*|\d+opt|baseline|optimized|candidate|current|release[-_]?[\d.]+)(?=$|[-_. ])',part)
        if m:return m[1]
    return None

def discover(root,opt):
    pattern=opt.get('rank_regex',r'(?i)(?:^|[/_.-])rank[_-]?(\d+)(?=[/_.-]|$)')
    result={}
    for file in sorted(root.rglob('kernel_details.csv')):
        rel=file.relative_to(root)
        if not re.search(opt.get('profiles_include','.'),str(rel)):continue
        rank=None
        for parent in file.parents:
            if parent==root:break
            m=re.search(pattern,parent.name)
            if m:rank=int(m[1]);base=parent.parent;break
        if rank is None:
            base=file.parent;rank=0
            if base.name=='ASCEND_PROFILER_OUTPUT':
                infos=list(base.parent.glob('profiler_info_*.json'))
                if len(infos)==1:
                    rank=int(infos[0].stem.rsplit('_',1)[1]);base=base.parent.parent
        rel=str(base.relative_to(root))
        meta={}
        if (base/'capture.json').exists():meta=read(base/'capture.json')
        name=base.name
        m=re.search(opt.get('scene_regex',r'(?i)^prof(?:ile)?[-_]([^-_]+)'),name)
        scene=meta.get('scenario') or (m[1].upper() if m else name)
        v=meta.get('version') or opt.get('profile_versions',{}).get(rel) or version(rel)
        item=result.setdefault(rel,dict(root=rel,comparison=scene,version=v,scope=meta.get('scope',rel),files={},meta=meta))
        check(rank not in item['files'],f'duplicate rank {rank} under {rel}')
        item['files'][rank]=str(file.relative_to(root))
    for item in result.values():
        steps=[]
        for rank,rel in item['files'].items():
            f=root/rel
            info=list(f.parent.parent.glob('profiler_info_*.json')) if f.parent.name=='ASCEND_PROFILER_OUTPUT' else []
            if len(info)==1:check(int(read(info[0]).get('rank_id',rank))==rank,'rank metadata disagrees with directory')
            trace=f.with_name('step_trace_time.csv')
            if trace.exists():
                with trace.open(encoding='utf-8-sig') as fh:steps.append([v['Step'] for v in csv.DictReader(fh) if v.get('Step','').strip()])
        if steps and steps[0]:
            check(len(steps)==len(item['files']) and all(ids==steps[0] for ids in steps),'profiler step IDs disagree')
            item['profiler_steps']=len(set(steps[0]))
        n=len(item['files']);meta=item['meta']
        check(sorted(item['files'])==list(range(n)) and int(meta.get('cards',n))==n,'missing or non-contiguous ranks: '+item['root'])
        item['ranks']=n
    return list(result.values())

def sheets(file):
    if file.suffix.lower()=='.csv':
        with file.open(encoding='utf-8-sig',newline='') as f:
            yield file.stem,csv.reader(f)
    else:
        import openpyxl
        wb=openpyxl.load_workbook(file,read_only=True,data_only=True)
        try:
            for sheet in wb:yield sheet.title,iter(sheet.values)
        finally:wb.close()

def services(root,opt):
    aliases=read(KB/'formats'/'service.json')
    reverse={v.strip().casefold():k for k,values in aliases.items() for v in [k]+values}
    reverse.update({v.casefold():k for k,v in opt.get('service_columns',{}).items()})
    files=opt.get('service_versions',{})
    rows=[];sources=[];unlabelled=set()
    for path in sorted(root.rglob('*')):
        if path.suffix.lower() not in ('.xlsx','.csv') or path.name.startswith(('~','.') ) or path.name=='kernel_details.csv':continue
        rel=str(path.relative_to(root))
        if 'ASCEND_PROFILER_OUTPUT' in path.parts or files and rel not in files:continue
        if not re.search(opt.get('service_include','.'),rel):continue
        for sheet,data in sheets(path):
            if opt.get('sheet') and opt['sheet']!=sheet:continue
            heads=next(data,[])
            keys=[reverse.get(str(h).strip().casefold()) for h in heads]
            if 'seconds' not in keys or 'case' not in keys:continue
            check(all(keys.count(k)==1 for k in set(keys) if k),'duplicate column aliases in '+rel)
            check(all(heads.count(h)==1 for h in opt.get('inspect',[])),'missing or ambiguous inspection field')
            sources.append([rel,sheet])
            for rownum,vals in enumerate(data,2):
                d={k:v for k,v in zip(keys,vals) if k and v not in ('',None)}
                if 'case' not in d:continue
                if str(d.get('phase','benchmark')).lower() not in ('benchmark','formal'):continue
                if str(d.get('status','ok')).lower() not in ('已完成','ok','success','true','completed','成功') or str(d.get('quality','true')).lower() in ('false','0','fail'):
                    opt.setdefault('_failures',[]).append(dict(file=rel,sheet=sheet,row=rownum,case=str(d['case'])))
                    continue
                if 'version' in d and rel in files:check(str(d['version'])==files[rel],'version contradicts mapping')
                v=d.get('version') or files.get(rel) or version(rel) or version(sheet)
                if v is None:unlabelled.add((rel,sheet))
                item=str(d['case'])
                if opt.get('case_regex'):item=re.search(opt['case_regex'],item)[0]
                row=dict(case=item,scope='service_reported' if any(str(h).lower()=='推理耗时(s)' for h in heads) else 'request',version=str(v) if v else None,scenario=str(d.get('scenario','默认')),workload=str(d.get('workload','未标注'))+(' 秒' if '输出时长(s)' in [str(h).lower() for h in heads] else ''),seconds=float(d['seconds']))
                for k in ('memory_mb','basic_s','challenge_s'):
                    if k in d:row[k]=float(d[k])
                if opt.get('inspect'):
                    row['attributes']={h:str(vals[heads.index(h)]) if vals[heads.index(h)] is not None else None for h in opt['inspect']}
                row.update(source=rel,sheet=sheet,source_row=rownum)
                if d.get('replicate') is not None:row['replicate']=str(d['replicate'])
                rows.append(row)
    check(len(unlabelled)<=1,'multiple unlabeled service tables; provide service_versions')
    check(not files or set(files)=={a for a,b in sources},'configured workbook or required columns missing')
    return rows,sources

def resolve(opt,profiles,rows,streams):
    seen={r['version'] for r in profiles+rows+streams if r.get('version')}
    versions=opt.get('versions') or sorted(seen,key=natural) or ['current']
    if not opt.get('versions') and len(seen)>1:
        check(all(re.fullmatch(r'(?i)v[0-9.]+|[0-9]+opt|release[-_0-9.]+',s) for s in seen) or ('baseline' in seen and len(seen)==2),'version order unclear; supply versions in baseline-first order')
    if not opt.get('versions') and 'baseline' in versions:versions.insert(0,versions.pop(versions.index('baseline')))
    check(seen<=set(versions),'unknown version')
    for r in profiles+rows+streams:
        if not r.get('version'):
            check(len(versions)==1,'ambiguous version, provide file mapping');r['version']=versions[0]
    for p in profiles:
        p['label']=p['comparison']+' '+p['version']
        if sum(x['comparison']==p['comparison'] and x['version']==p['version'] for x in profiles)>1:p['label']+=' '+p['root']
    return versions

def stream_data(root,opt):
    rows=[]
    for path in sorted(root.rglob('*.jsonl')):
        if path.name in ('execution.jsonl','events.jsonl'):continue
        if not re.search(opt.get('stream_include','.'),str(path.relative_to(root))):continue
        with path.open() as f:
            first=next(f,'').strip()
            if not first.startswith('{'):continue
            try:sample=json.loads(first)
            except ValueError:continue
            if not {'run','id','start_s','end_s','ok'}<=sample.keys():continue
            for row in [sample]+[json.loads(s) for s in f if s.strip()]:
                if not row.get('version'):row['version']=version(path.relative_to(root))
                rows.append(row)
    return rows
