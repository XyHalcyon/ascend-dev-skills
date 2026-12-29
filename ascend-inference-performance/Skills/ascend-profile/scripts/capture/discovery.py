"""S1 isolated, reproducible inventory. Only stdlib. No execution of service code."""
import argparse,os,platform,json,time,sys,subprocess,re,zlib
from pathlib import Path
from task_state import TaskState
from integrity import require,encode,digest,utc
import catalog as ck
from model_match import model
import framework_scan as fs

HERE=Path(__file__).resolve()
PROGRAM=HERE.parents[2]
DEFAULT=Path(os.environ.get('ASCEND_BUILTIN_DIR',str(PROGRAM.parent/'KnowledgeBase'/'Builtin')))

def write(p,obj):
    with p.open('x',encoding='utf-8') as f:json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
def command(*args):
    proc=subprocess.run(args,capture_output=True,text=True,timeout=20)
    require(proc.returncode==0,'probe failed: '+args[0])
    return proc.stdout
def parse_smi(raw,group_chips=False):
    devices=[]
    for line in raw.splitlines():
        # The process table also starts with numeric NPU and chip IDs.
        if re.search(r'\|\s*NPU\s+Chip\s*\|\s*Process\s+id\b',line,re.I):break
        m=re.match(r'^\|\s*(\d+)\s+([\w.-]*\d[\w.-]*)\s*\|\s*([\w.-]+)\s',line)
        if m and m[3].isdigit():continue
        if m:devices.append(dict(id=int(m[1]),sku=m[2],health=m[3]))
        elif devices:
            m=re.match(r'^\|\s*(\d+)\s*\|\s*[\da-fA-F:]+\.\d.*?(\d+)\s*/\s*(\d+)\s*\|$',line)
            if m:devices[-1].setdefault('chips',[]).append(dict(chip=int(m[1]),memory_reported_MB=int(m[3])))
    if group_chips:
        groups={}
        for row in devices:
            if row['id'] not in groups:groups[row['id']]=row;continue
            g=groups[row['id']]
            require(g.get('chips') and row.get('chips') and row['sku']==g['sku'] and
                set(c['chip'] for c in row['chips']).isdisjoint(c['chip'] for c in g['chips']),'ambiguous chip inventory')
            g['chips'].extend(row['chips'])
            if row['health']!='OK':g['health']=row['health']
        devices=list(groups.values())
    require(devices and len({x['id'] for x in devices})==len(devices),'unrecognized NPU inventory, provide exact identifiers')
    return devices
def occupancy(raw):
    devices=parse_smi(raw,True)
    ids={d['id'] for d in devices}
    free={int(k) for k in re.findall(r'No running processes found in NPU\s+(\d+)',raw)}
    require(free<=ids,'unexpected free device ID')
    return dict(devices=devices,free=sorted(free),busy_or_unknown=sorted(ids-free),
                exclusive_ready=ids==free and all(d['health']=='OK' for d in devices))

def environment(probe,skus,group_chips=False):
    e=dict(time=utc(),os=platform.system(),arch=platform.machine(),python=platform.python_version(),
           origin='npu-smi' if probe else 'declared',packages={})
    for dist in ('torch','torch-npu','transformers','diffusers'):
        try:e['packages'][dist]=fs.metadata.version(dist)
        except fs.metadata.PackageNotFoundError:pass
    if not probe:
        e['devices']=[dict(id=i,sku=s) for i,s in enumerate(skus)]
        return e
    raw=command('npu-smi','info');e['devices']=parse_smi(raw,group_chips)
    v=re.search(r'Version:\s*([\dA-Za-z.-]+)',raw)
    if v:e['driver']=v[1]
    try:
        topo=command('npu-smi','info','-t','topo')
        e['topology']=[s.strip() for s in topo.splitlines() if re.match(r'^\s*NPU\s*\d',s)]
    except (ValueError,subprocess.TimeoutExpired):e['topology']=[]
    return e

def separate(writable,protected):
    for p in writable:
        for q in protected+[x for x in writable if x!=p]:
            require(not p.is_relative_to(q) and not q.is_relative_to(p),'overlapping paths: '+str(p)+' '+str(q))
    require(len(set(writable))==len(writable),'runtime and output must differ')

def title(t):return {'full':'完全命中','partial':'部分命中','miss':'未命中','conflict':'冲突'}[t]
def render(m,h,f,k,env):
    flags=f.get('launch',{}).get('flags',{})
    s=['# 环境与知识匹配结果','',f"本次使用 {k['mode']} 模式。芯片与模型基础知识{title(k['static'])}，框架源码解析状态为 {f['analysis_status']}，本任务的框架缓存{title(f['cache_status'])}。",
       '',f"设备来源为 {env['origin']}，识别到 {len(env['devices'])} 个设备编号。"]
    if env.get('device_mapping'):
        t=env['device_mapping']
        s.extend(['',f"管理视图中有 {t['npu_count']} 个 NPU ID 和 {t['logical_count']} 个逻辑设备。进程可见序号和 Rank 需另行核实。",'','|NPU ID|Chip ID|物理 ID|逻辑 ID|名称|','|---|---|---|---|---|'])
        for r in t['rows']:s.append(f"|{r['npu_id']}|{r['chip_id']}|{r.get('chip_phy_id','—')}|{r['chip_logic_id']}|{r['chip_name']}|")
        s.append('')
    elif env.get('mapping_status')=='unresolved':s.append('未确认物理设备与逻辑设备的映射，停止设备级参数引用。')
    for x in h:
        s.append(f"- {x['observed_name']} · {title(x['status'])} · {x.get('matched_by') or x['conflicts'] or '无精确依据'}")
    s+=['',f"模型 {m.get('name','待识别')}，分区 {m.get('variant','待确认')}。{title(m['status'])}。"]
    if not m.get('knowledge'):
        seen=[]
        for path,groups in m.get('observed',{}).items():
            for location,d in groups.items():
                for field in ('architectures','model_type','_class_name','num_hidden_layers','num_layers','hidden_size','num_attention_heads','num_experts','n_routed_experts'):
                    if field in d:
                        seen.append('| '+path+' | '+field+' | '+str(d[field]).replace('|','／')+' |')
        if seen:s+=['','## 配置文件中的模型特征','','以下字段来自本地配置，不能单独据此确认模型版本或实际执行路径。','','| 配置文件 | 字段 | 观测值 |','|---|---|---|',*seen[:28]]
    if m.get('components'):
        comp=m['components']
        s.append(f"核对 {len(m['files'])} 份主配置及 {comp['checked']} 份附属文件。缺失 {len(comp['missing'])} 份，变更或未知 {len(comp['changed_or_unknown'])} 份。")
    if m.get('knowledge'):s.append('配置对应的流程为 '+' → '.join(m['knowledge']['pipeline'])+'。')
    if m.get('conflicts'):s.append('需核实 '+'、'.join(m['conflicts'])+'。')
    s+=['','## 框架源码与启动配置','', '| 包 | 版本 | 缓存状态 | Python 文件 | 解析 | 复用 |','|---|---|---|---:|---:|---:|']
    for n,v in f['components'].items():
        s.append(f"| {n} | {v['version'] or '未知'} | {title(v['cache_status'])} | {v['python_files']} | {v['parsed']} | {v['reused']} |")
    s+=['',f"解析失败 {len(f.get('errors',[]))} 个文件，匹配模型实现候选 {len(f.get('model_candidates',[]))} 个。"]
    if f.get('launch_changed'):s.append('启动脚本或配置已变化，重新识别启动参数。')
    for key,val in flags.items():s.append('- '+key+'  '+encode(val))
    s+=['','## 适用范围','','设备命中指具体 SoC 目标。卡级峰值、实际并行组与实测速率需独立证据。模型命中仅覆盖已核对的配置文件，不验证权重内容。框架分析仅表明源码和启动脚本中存在相关路径，未运行推理或测量性能。']
    return '\n'.join(s)+'\n'

def combined(states):
    if 'conflict' in states:return 'conflict'
    if len(set(states))==1:return states[0]
    return 'partial'

def run(a):
    start=time.monotonic()
    out=a.output.resolve();dbroot=a.runtime_dir.resolve();reuse=a.mode=='reuse'
    require(not out.exists() and not a.output.is_symlink(),'output must be new')
    require(not a.runtime_dir.is_symlink(),'no symlink for runtime')
    require((dbroot/'task.db').is_file() if reuse else not dbroot.exists(),'fresh runtime required for standard/empty, reuse needs existing store')
    root=None if a.mode=='empty' else a.knowledge_dir.resolve()
    require(not (a.platform_dir and not a.platform_dir.is_dir()),'missing platform directory')
    if a.without_builtin:
        require(reuse,'--without-builtin only applies to reuse. Use --mode empty to start cold')
        root=None
    roots=fs.resolve(a.framework,a.installed)
    model_dir=a.model_dir.resolve(strict=True)
    plat=a.platform_dir.resolve(strict=True) if a.platform_dir else None
    if a.probe and not plat:
        for folder in ('cann','ascend-toolkit/latest'):
            p=Path('/usr/local/Ascend')/folder/(platform.machine()+'-linux')/'data/platform_config'
            if p.is_dir():plat=p.resolve();break
    protected=[PROGRAM,model_dir,*roots.values()]+[p.resolve() for p in [root,plat,a.start_script] if p]
    separate([dbroot,out],protected)
    pack=ck.Catalog(root)
    env=environment(a.probe,a.soc,True)
    from device_map import parse_map,binding
    table=None
    if getattr(a,'mapping',None):
        table=parse_map(a.mapping.read_text())
        env.update(origin='mapping-file',devices=[dict(id=r['chip_logic_id'],sku=r['chip_name']) for r in table['rows']])
    elif a.probe:
        try:
            table=parse_map(command('npu-smi','info','-m'))
        except (ValueError,OSError,subprocess.TimeoutExpired):
            env['mapping_status']='unresolved'
    if table:
        env.update(device_mapping=table,mapping_status='observed')
        if a.probe:
            env['physical_inventory']=env['devices']
            for r in table['rows']:
                physical=[d for d in env['devices'] if d['id']==r['npu_id']]
                require(physical and (not physical[0].get('chips') or any(c['chip']==r['chip_id'] for c in physical[0]['chips'])),'mapping conflicts with physical inventory')
                item=pack.by('hardware',physical[0]['sku'])
                if item:require(pack.by('hardware',r['chip_name'])==item,'conflicting chip identity')
            env['devices']=[dict(id=r['chip_logic_id'],sku=r['chip_name']) for r in table['rows']]
    if plat:
        require(plat.is_dir(),'expected CANN platform_config directory')
        env['platform_dir']=str(plat)
    hw=[]
    for soc in sorted({d['sku'] for d in env['devices']}):
        x=ck.hardware(pack,soc,plat)
        if env.get('mapping_status')=='unresolved' and x.get('knowledge'):
            x=dict(status='partial',observed_name=soc,conflicts=[],matched_by=None,missing=['mapping'])
        if table and x.get('knowledge'):
            subset=dict(table,rows=[r for r in table['rows'] if ck.norm(r['chip_name'])==ck.norm(soc)])
            x['device_binding']=binding(subset,x['knowledge'])
            if x['device_binding']['status']!='matched':
                x=dict(status='conflict',matched_by=None,observed_name=soc,conflicts=['mapping'],device_binding=x['device_binding'])
        if x.get('knowledge'):x.update(ck.capacity_check(x['knowledge'],getattr(a,'precision',None)))
        if x['status']!='full' and plat and re.fullmatch(r'[\w.-]+',soc):
            for name in (soc,'Ascend'+soc):
                f=ck.inside(plat,name+'.ini')
                if f.is_file():
                    x['unverified_platform']=ck.parse_ini(f)
                    break
        hw.append(x)
    m=model(pack,model_dir,a.model_name)
    refs=[m.get('name') or model_dir.name]+m.get('knowledge',{}).get('aliases',[])
    facts=m.get('knowledge',{}).get('snapshot',{}).get('facts',{})
    for fields in [*facts.values(),*(v for groups in m['observed'].values() for v in groups.values())]:
        for k in ['model_type','architectures','_class_name']:
            v=fields.get(k)
            refs.extend(v if isinstance(v,list) else [v])
    refs=[x for x in refs if x and isinstance(x,str)]
    refs+=([m['variant']] if m.get('variant') and m['variant']!='standard' else [])
    db=TaskState(dbroot)
    try:
        if reuse:db.verify()
        f,snap,key=fs.scan_frameworks(db,roots,a.start_script,refs,reuse)
        with db.transaction():
            ids={}
            if key and f['status']=='full':
                ids['frameworks']=[db.get('frameworks',key)['id']]
            elif key:
                blob=db.content(zlib.compress(encode(snap).encode(),1))
                ids['frameworks']=[db.put('frameworks',key,dict(artifact=blob,components=snap['components'],parser=snap['parser']),'s1/ast')]
        changes=dict(revisions=ids,active=db.verify())
    finally:db.close()
    f['cache_status']=f['status']
    f['analysis_status']='未扫描' if not f['components'] else ('部分解析失败' if f.get('errors') else '解析完成')
    scan='miss' if not f['components'] else ('partial' if f.get('errors') else 'full')
    for component in f['components'].values():
        component['cache_status']=component['status']
        component['analysis_status']='partial' if component['parse_errors'] else 'full'
    static=combined([m['status']]+[x['status'] for x in hw])
    k=dict(mode=a.mode,pack=pack.describe(),static=static,hardware={x['observed_name']:x['status'] for x in hw},
           model=m['status'],variant=m.get('variant'),framework=scan,framework_cache=f['cache_status'],framework_parsed=f['parsed'],framework_reused=f['reused'],
           overall=combined([static,scan]),model_deep_scan=m['deep_scan'],launch_changed=f.get('launch_changed'),
           elapsed_s=round(time.monotonic()-start,3))
    f['status']=scan
    for component in f['components'].values():component['status']=component['analysis_status']
    conf=m.get('knowledge',{})
    launch=f.get('launch',{});flags=launch.get('flags',{})
    parallel={k:v for k,v in flags.items() if 'parallel' in k or k in ('usp','num-gpus','ring')}
    loc=f.get('examples_by_role',{})
    detail=f.get('model_source_details',{})
    candidates=[]
    import collections
    for p,v in detail.items():
        callers=collections.defaultdict(list)
        for ln,fn,ref in v.get('calls',[]):
            if any(rx.search(ref) for _,rx in fs.MATCH):
                callers[fn].append(dict(line=ln,call=ref))
        for fn,calls in callers.items():
            guards=[dict(line=ln,variables=names) for ln,name,names in v.get('guards',[]) if name==fn]
            candidates.append(dict(file=p,caller=fn,calls=calls,conditions=guards))
    paths=dict(call_sites=candidates,scope='static-only',conditions=conf.get('conditional_paths',[]),candidates=f.get('model_candidates',[]),
               functions={p:d.get('guards',[]) for p,d in detail.items() if d.get('guards')},examples=loc)
    handoff=dict(schema=1,source='static',knowledge=k,model=m.get('name'),variant=m.get('variant'),model_files=m['files'],
                 roles=list(loc),observed_devices=env['devices'],launch=launch,unknown=['runtime_paths','runtime_parallel_groups','actual_precision','measured_performance'])
    docs={'hardware_profile':hw,'environment':env,'model_architecture':m,'knowledge_match':k,'task_state':changes,
          'framework_analysis':{key:v for key,v in f.items() if key!='components'},'framework_changes':f['components'],
          'inference_pipeline':dict(stages=conf.get('pipeline',[]),limits=conf.get('analysis_limits',[]),source=conf.get('sources',[])),
          'execution_paths':paths,'parallel_strategy':dict(declared=parallel,runtime_confirmed=False),
          'optimization_inventory':dict(declared={k:v for k,v in flags.items() if k not in parallel},runtime_confirmed=False),
          'discovery':handoff}
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    for name,data in docs.items():write(out/(name+'.json'),data)
    (out/'DiscoveryReport.md').write_text(render(m,hw,f,k,env),encoding='utf-8')
    write(out/'checksums.json',{p.name:ck.file_sha(p) for p in sorted(out.iterdir())})
    return k


def main(argv=None):
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest='cmd',required=True)
    c=sub.add_parser('catalog')
    c.add_argument('action',choices=('verify','index','check-platform'))
    c.add_argument('--knowledge-dir',type=Path,default=DEFAULT)
    c.add_argument('--release')
    c.add_argument('--platform-dir',type=Path)
    d=sub.add_parser('discover')
    for k in ['model-dir','runtime-dir','output']:d.add_argument('--'+k,type=Path,required=True)
    d.add_argument('--mode',choices=['empty','standard','reuse'],default='standard')
    d.add_argument('--knowledge-dir',type=Path,default=DEFAULT)
    d.add_argument('--without-builtin',action='store_true')
    d.add_argument('--installed',action='store_true')
    d.add_argument('--framework',action='append',default=[])
    d.add_argument('--platform-dir',type=Path)
    d.add_argument('--model-name')
    d.add_argument('--precision')
    d.add_argument('--start-script',type=Path)
    g=d.add_mutually_exclusive_group(required=True)
    g.add_argument('--soc',action='append',default=[])
    g.add_argument('--mapping',type=Path,help='saved npu-smi info -m')
    g.add_argument('--probe',action='store_true')
    a=p.parse_args(argv)
    if a.cmd=='discover':r=run(a)
    else:
        import catalog_cli
        r=catalog_cli.main((argv if argv is not None else sys.argv[1:])[1:])
    if argv is not None:return r
    print(encode(r))
