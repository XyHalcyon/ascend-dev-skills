"""Single-phase, reviewed S1 -> S2/S3 collection. Planning does not start a service."""
import argparse,ast,csv,json,os,re,shutil,sys,time,subprocess,platform,contextlib
from pathlib import Path
from collections import Counter
from urllib.parse import urlsplit
import collection_policy as policy
import collection_audit
import capture_design
from integrity import require,digest,utc
from task_state import TaskState
from scope import local,sha
from intake import read,write
import discovery,framework_scan,catalog,live,planner,runner
CORE=Path(__file__).resolve().parent
SAFE=re.compile(r'[\w-][\w.-]{0,115}')
def checked(x):
    require(isinstance(x,str) and SAFE.fullmatch(x),'unsafe identifier')
    return x
def absolute(root,n):
    return (root/n).resolve(strict=True)
def load_s1(p):
    if (p/'data.json').exists() or (p/'result.json').exists():
        import contract
        packet,_=contract.packet(p,'inventory')
        require(packet['sources']['inventory_files']==sha(p/'checksums.json'),'inventory provenance mismatch')
    checks=read(p/'checksums.json')
    for name,h in checks.items():require(sha(local(p,checked(name)))==h,'S1 digest mismatch '+name)
    require(all(k+'.json' in checks for k in ['discovery','model_architecture','environment','framework_changes','execution_paths']),'incomplete inventory')
    d=read(p/'discovery.json');m=read(p/'model_architecture.json')
    require(d['source']=='static' and 'conflict' not in (d['knowledge']['static'],m['status']),'resolve identity conflict before planning')
    return d,m,read(p/'framework_changes.json')

def suggest_hooks(fw,paths):
    """Find a unique observable loop and NPU profiler wrapper. Do not import inspected packages."""
    loops=[];wrappers=[]
    for component,meta in fw.items():
        root=Path(meta['root'])
        if not root.is_dir():continue
        for p in sorted(root.rglob('*.py')):
            if p.is_symlink():continue
            module='.'.join((root.name,*p.relative_to(root).with_suffix('').parts))
            raw=p.read_bytes()
            if b'step_profiler' not in raw and b'_create_profiler' not in raw:continue
            try:tree=ast.parse(raw)
            except (SyntaxError,ValueError):continue
            for node in tree.body:
                if isinstance(node,ast.FunctionDef) and any(a.arg=='step_profiler' for a in node.args.args+node.args.kwonlyargs):
                    if any(isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=='step_profiler' for x in ast.walk(node)):
                        loops.append((module,node.name,component+'/'+p.relative_to(root).as_posix()))
                if isinstance(node,ast.ClassDef) and 'npu' in module.lower() and b'_profiler_kwargs' in raw and any(getattr(x,'name',None)=='_create_profiler' for x in node.body):
                    wrappers.append((module,node.name))
    targeted=[q for q in loops if q[2] in paths.get('candidates',[])]
    loops=targeted or loops
    if len(loops)!=1 or len(wrappers)!=1:return dict(ambiguous=True,loops=loops,wrappers=wrappers)
    return dict(MODULE=loops[0][0],FUNCTION=loops[0][1],PROFILER_MODULE=wrappers[0][0],PROFILER_CLASS=wrappers[0][1],append_profiler=True)

def manifest(job,root,phase,bind):
    """Media inputs are read from the user's manifest. Routes are job data, never in program logic."""
    key='benchmark' if phase=='benchmark' else 'profile'
    source=job.get(key)
    origin='provided'
    if not source and phase=='profile':
        source=job.get('benchmark');origin='benchmark_candidates'
    data=[];assets={}
    if source:
        f=absolute(root,source);bind[str(f)]=sha(f)
        if job['protocol']=='async_video':
            obj=read(f); require(isinstance(obj.get('samples'),list),'expected media manifest')
            if 'sample_count' in obj.get('sample_set',{}):require(len(obj['samples'])==int(obj['sample_set']['sample_count']),'manifest count mismatch')
            for a in obj.get('assets',[]):
                path=local(f.parent,a['file'])
                h=sha(path);require(not a.get('sha256') or a['sha256']==h,'input media checksum')
                require(a['key'] not in assets,'duplicate asset ID')
                assets[a['key']]=dict(path=str(path),sha256=h)
                bind[str(path)]=h
            for row in obj['samples']:
                caseid=str(row.get('id') or (row.get('description','').split() or [row.get('key','')])[0])
                checked(caseid)
                links=sorted(row.get('assets',[]),key=lambda x:x.get('order',0))
                if len(links)>1:require(len({v['order'] for v in links})==len(links),'ambiguous media order')
                media=[assets[x['asset_id']] for x in links]
                if 'prompt_source' in row:
                    require('prompt' not in row,'ambiguous prompt')
                    row['prompt']=capture_design.literal_prompt(f.parent,row['prompt_source'],bind)
                length=int(row['output_seconds']);require(length>0 and row['prompt'].strip(),'missing duration or prompt')
                data.append(dict(id=caseid,scenario=row['scenario'],workload=str(length)+'s',
                    payload=dict(prompt=row['prompt'],duration=length,refs=media,negative_prompt=row.get('negative_prompt'))))
        else:data=planner.load_cases(f.parent,{'source':f.name},'source')
    elif job['protocol']=='async_video':
        data=planner.construct(root,job,{'structures':[],'components':[]});origin='constructed'
    else:
        config=job.copy()
        if not config.get('served_model'):config['served_model']=job.get('fields',{}).get('model')
        models=[read(absolute(root,svc['s1'])/'model_architecture.json') for svc in job['services'].values()]
        env={'structures':['generation'],'components':[dict(fields=policy.fields(x.get('knowledge',{}).get('snapshot',{}).get('facts',{}))) for x in models]}
        data=planner.construct(root,config,env);origin='constructed'
    require(data,'missing cases or validated request template')
    for row in data:
        name=row.get('scenario',row.get('stratum','default'))
        options=[k for k,v in job['services'].items() if name in v.get('scenarios',[]) or v.get('default') and len(job['services'])==1]
        require(len(options)==1,'ambiguous or missing route '+name)
        svc=job['services'][options[0]]
        row.update(service=checked(options[0]),scenario=name,origin=origin)
        checked(str(row['id']))
        p=row['payload']
        if job['protocol']=='async_video':
            steps=int(svc.get('steps',job['steps']))
            settings={**job['fields'],**svc.get('fields',{}),**svc.get('overrides',{}).get(name,{})}
            for field in job.get('required_fields',[])+svc.get('required_fields',[])+svc.get('required_by_scenario',{}).get(name,[]):
                require(isinstance(field,str) and settings.get(field) not in (None,''),'missing request field '+str(field)+' for '+name)
            require(steps>0 and all(int(settings[k])>0 for k in ['fps','width','height']),'invalid video configuration')
            if p.pop('negative_prompt',None):raise ValueError('explicit negative prompt mapping required')
            p.update(fields=settings,steps=steps,audio=job.get('audio',False),scenario=name)
            for ref in p['refs']:
                file=Path(ref['path']);require(file.is_absolute() and sha(file)==ref['sha256'],'unverified media template')
                bind[str(file)]=ref['sha256']
            row['expected']=dict(duration=p['duration'],steps_requested=steps)
        else:
            require(p.get('model') and ('messages' in p if job['protocol']=='chat' else 'prompt' in p),'invalid stream payload')
    require(len(set(c['id'] for c in data))==len(data),'duplicate request IDs')
    return data,origin

def release_signature():
    root=CORE.parents[1]
    return digest({str(p.relative_to(root)):sha(p) for p in sorted(root.rglob('*.py')) if '__pycache__' not in p.parts})
def public(case):
    x=policy.features(case);p=case['payload']
    return dict(**x,id=case['id'],origin=case['origin'],selected_for=case.get('selected_for'),
                request_sha=digest(p),steps=p.get('steps'),fields=p.get('fields'),identical_bench_samples=case.get('anchor_count'),paths=case.get('paths',[]))
def script_context(job,root,service,bind):
    svc=job['services'][service]
    folder=absolute(root,svc['s1'])
    d,m,fw=load_s1(folder);bind[str(folder/'checksums.json')]=sha(folder/'checksums.json')
    for filename,checksum in read(folder/'checksums.json').items():
        bind[str(local(folder,checked(filename)))]=checksum
    script=absolute(root,svc['start_script']) if svc.get('start_script') else None
    if script:
        bind[str(script)]=sha(script)
        require(d.get('launch',{}).get('sha256')==sha(script),'script differs from S1')
    u=urlsplit(svc['target'])
    require(u.scheme in ('http','https') and u.hostname in ('127.0.0.1','::1','localhost') and u.port and not u.username and not u.query,'loopback service required')
    env=read(folder/'environment.json')
    ranks=svc.get('ranks',job.get('ranks'))
    if not ranks:
        size=d['launch'].get('flags',{}).get('num-gpus')
        require(type(size)==int and size>0,'specify logical ranks for the deployment')
        ranks=list(range(size))
    require(sorted(ranks)==list(range(len(ranks))) and ranks,'expected contiguous logical rank map')
    if env['origin']=='npu-smi':require(len(ranks)<=len(env['devices']),'insufficient visible devices')
    return folder,d,m,fw,script,ranks

def prepare(spec,phase,raw):
    job=read(spec);root=spec.parent;bind={str(spec):sha(spec)}
    require(not raw.is_relative_to(CORE.parents[1]),'run outside program directory')
    require(job['protocol'] in ('chat','completion','async_video') and phase in ('benchmark','profile'),'invalid phase or protocol')
    require(job.get('concurrency',1)==1,'this driver supports sequential workload only')
    require(job.get('repeats',1)>0 and all(isinstance(x,int) for x in [job.get('repeats',1)]),'invalid repeat count')
    for group in [job.get('fields',{}),*job['services'].values()]:
        require(not any(k.lower() in {'api_key','authorization','secret','password','token'} for k,_ in policy.nested(group)),'use environment for secrets')
    allcases,origin=manifest(job,root,phase,bind)
    hint=[]
    if phase=='benchmark' and job.get('profile') and job.get('limit'):
        profiles,_=manifest(job,root,'profile',bind)
        hint=[(x['service'],x['scenario'],x.get('workload')) for x in profiles]
    if phase=='benchmark':
        chosen=policy.choose(allcases,job.get('limit'),job.get('include',[]),hint)
    elif origin=='provided':
        chosen=[dict(c,selected_for='用户指定的采集输入') for c in allcases]
    else:chosen,_=policy.representative(allcases,[])
    capture_specs={};cap=None
    runs=[];goals={};blockers=[];svc_info={};job_specs={}
    prior=None;original=None;references={};audit=None
    if phase=='benchmark' and set(c['service'] for c in allcases)!=set(c['service'] for c in chosen):
        blockers.append('数量不足以覆盖所有用户服务，请调整用例限制或显式缩小范围')
    continuation=None
    if job.get('remaining_from'):
        require(phase=='benchmark','remainder applies only to performance jobs')
        chosen,continuation=collection_audit.outstanding(absolute(root,job['remaining_from']),chosen,bind,job)
    if phase=='profile' and job.get('benchmark_handoff'):
        h=absolute(root,job['benchmark_handoff']);bind[str(h)]=sha(h)
        prior=read(h)
        require(prior['stage']=='benchmark' and prior['valid'],'need a valid benchmark handoff')
        if h.parent.name=='execution' and (h.parent.parent/'plan.json').is_file():
            benchmark=h.parent.parent
            require(h.name=='handoff.json','expected current benchmark handoff')
            audit,prior,original=collection_audit.bundle(benchmark,bind)
    elif phase=='profile' and not job.get('authorization_basis'):blockers.append('需提供性能阶段交接记录，或注明独立采集的依据')
    if phase=='profile' and job['protocol']!='async_video':
        blockers.append('流式接口需要已核实的 Worker 采集控制及逐卡证据，不能用客户端计时代替')
    for service in sorted(set(c['service'] for c in chosen)):
        svc=job['services'][service]
        folder,d,m,fw,script,ranks=script_context(job,root,service,bind)
        if not fw or any(x.get('parse_errors') for x in fw.values()):blockers.append(service+' 缺少完整的框架扫描')
        extra={k:os.getenv(k) for k in svc.get('path_environment',[])}
        for k,v in extra.items():
            if v:require(Path(v).is_absolute() and Path(v).is_dir(),'invalid service dependency '+k)
        deployment=dict(model=d.get('model'),variant=d.get('variant'),config=d.get('model_files'),script=d['launch'].get('sha256'),
            versions={k:dict(version=v.get('version'),commit=v.get('commit')) for k,v in fw.items()},
            ranks=ranks,target=svc['target'],path_environment=extra)
        svc_info[service]=deployment
        apps=[c for c in chosen if c['service']==service]
        for c in apps:
            if prior:
                anchor=collection_audit.anchors(c,deployment,prior,original)
                if audit and anchor['deployment_matched']:
                    runtime=[]
                    for item in audit['cases']:
                        if item['service']!=c['service']:continue
                        for row in item['formal']:
                            flags=row.get('step_summary') or {}
                            if flags.get('scope')=='runtime_log_only' and flags.get('executed'):
                                runtime.append(dict(case=item['case'],steps=flags['executed'],cached=flags['cache_count']))
                    if runtime:anchor['observed_loops']=runtime
                references[c['id']]=anchor
                c['anchor_count']=anchor['count']
            goals[c['id']]=policy.goals(d,m,c,job['protocol'])
            if c['payload'].get('fields',{}).get('extra_params',{}).get('task'):
                tasks=[v for k,v in policy.fields(m.get('knowledge',{}).get('snapshot',{}).get('facts',{})).items() if k=='tasks']
                if tasks:require(c['payload']['fields']['extra_params']['task'] in tasks[0],'wrong task for partition')
        for i,group in enumerate([[c] for c in apps] if phase=='profile' else [apps]):
            key=service+'-'+str(i+1)
            b=job['budgets'][phase]
            r=dict(identity=dict(model=d.get('model') or 'unresolved',framework=list(fw), hardware=dict(name=','.join(d['knowledge']['hardware']),cards=len(ranks))),
                version=job.get('version',digest(deployment)[:12]),target=svc['target'],ranks=ranks,
                protocol=job['protocol'],phases=[phase],budget={x:b[x] for x in ('seconds','timeout','disk_mb','reserve_mb')},
                startup_timeout=b['startup'],warmup=job['warmup'][phase],repeats=job.get('repeats',1))
            if script:r['start_script']=str(script)
            if phase=='profile':
                if cap is None:cap=capture_design.capabilities()
                if not script:blockers.append('需单独的采集服务')
                paths=read(folder/'execution_paths.json')
                hook=suggest_hooks(fw,paths) if job['protocol']=='async_video' else {}
                c=group[0];goal=goals[c['id']]
                design=capture_design.design(job,svc,d,m,goal,c,ranks,read(folder/'environment.json'),cap,hook,references.get(c['id'],{}))
                capture_specs[c['id']]=design
                blockers.extend(service+' · '+problem for problem in design['blockers'])
                tags=[n for n in goal['essential'] if '/' in n]
                if not tags:tags=goal['essential']
                c['paths']=tags
                r.update(hook=hook,required_paths=tags,path_rules={n:{'min':1,'prefer':b.get('prefer',3)} for n in tags},
                    markers=dict(auto=True,export_workers=b.get('export_workers',1),settings=design['parameters'],signatures=design['signatures'],depth=goal.get('depth'),steps=goal.get('steps'),routes=goal.get('routes'),
                                 check_cache=goal.get('cache_enabled'),input='input',output='decode'),
                    window_retries=0)
            r[phase+'_cases']=group
            f=raw/(key+'.json');write(f,r);job_specs[key]=sha(f)
            if not blockers:
                obj=live.design(f);plan=obj['plan']
                runs.append(dict(key=key,service=service,design=digest(obj),cases=[c['id'] for c in group],
                     ids=[t['id'] for t in plan['tasks']],max_requests=plan['max_requests'],
                     warmup=plan['warmup'],startup=b['startup'],limits=r['budget'],
                     observation=r.get('hook'),markers=r.get('markers'),prefer=b.get('prefer',3)))
    counts=Counter(c['scenario'] for c in allcases)
    summary=dict(inputs=len(allcases),selected=len(chosen),scenarios=dict(counts),
        uncovered_scenarios=sorted(set(counts)-{c['scenario'] for c in chosen}),formal_requests=len(chosen)*(job.get('repeats',1) if phase=='benchmark' else 1))
    return dict(schema=1,phase=phase,source=str(spec),code=release_signature(),bindings=bind,deployments=svc_info,
        services=runs,jobs=job_specs,summary=summary,selected=[public(c) for c in chosen],requirements=goals,
        benchmark_references=references,continuation=continuation,
        **(dict(capture_design=capture_specs,profiler_check=cap) if phase=='profile' else {}),
        blockers=blockers,concurrency=1,scope=job.get('purpose',''),runtime=str((root/job['runtime']).resolve()),
        data=dict(loaded=origin,profile_level='off' if phase=='benchmark' else 'L1',window='whole_request' if phase=='profile' else None))


def review(plan,phase):
    label='性能测试' if phase=='benchmark' else 'Profiling'
    s=plan['summary'];text=[f'# {label}确认单','',f"输入 {s['inputs']} 例，选取 {s['selected']} 例。共 {s['formal_requests']} 次正式请求，并发 1。",plan['scope'],'']
    if plan.get('continuation'):
        text+=['已完成并排除 '+', '.join(plan['continuation']['completed'])+'。只执行未启动的服务。','']
    if plan['blockers']:text+=['**方案暂不可执行**',*plan['blockers'],'']
    else:text+=['**待用户明确确认。仅授权本阶段，其他阶段须另行确认。**','']
    text+=['| 服务 | 样本 | 场景 | 规模 | 参考数 | 请求步数 | 选择依据 |','|---|---|---|---|---:|---:|---|']
    for c in plan['selected']:
        text.append('| '+' | '.join(str(c[k]) for k in ('service','id','scenario','size','refs','steps','selected_for'))+' |')
    text+=['','## 服务和预算','']
    for n,b in plan['deployments'].items():
        text.append(f"- {n} · {b['variant']} · {b['target']} · {len(b['ranks'])} 个计划逻辑卡号。")
    for r in plan['services']:
        b=r['limits'];w=r['warmup']
        text.append(f"- {r['key']} 最多 {r['max_requests']} 次请求（含预热），预热 {w['min_runs']}～{w['max_runs']} 次。启动上限 {r['startup']} 秒，作业上限 {b['seconds']} 秒，单次上限 {b['timeout']} 秒，磁盘预算 {b['disk_mb']} MB。")
    if plan['services']:
        text+=['','每次启动服务后独立预热。']
        for r in plan['services']:
            w=r['warmup']
            text.append(f"- {r['key']} · 最近 {w['window']} 次耗时的极差除以中位数不超过 {w['relative_spread']:.0%}，且输出校验通过。预热耗尽仍未稳定时停止。")
        if len(plan['services'])>1:
            text.append('服务串行运行。独占设备时，在切换服务前最多等待 90 秒释放设备。无法确认空闲则停止。')
    if phase=='profile':
        for q in plan['selected']:
            a=plan.get('benchmark_references',{}).get(q['id'],{})
            if a.get('count'):
                text.append(f"- {q['id']} · 相同部署及请求的基线 {a['count']} 条，中位耗时 {a['exact_median_s']:.2f} 秒。")
            else:
                text.append(f"- {q['id']} · 无相同部署和输入的基线。采集结果仅用于路径和阶段分析，不能推算采集开销。")
                for b in a.get('comparisons',[])[:3]:
                    size=f" {b['duration']}s" if b['duration'] is not None else ''
                    text.append(f"  - 同服务流程记录 {b['case']} · {b['scenario']}{size} · {b['seconds']:.2f} 秒，仅供安排采集。")
            for obs in a.get('observed_loops',[])[:3]:
                text.append(f"  - {obs['case']} 的服务日志记录 {obs['steps']} 步，其中缓存 {obs['cached']} 步。具体命中位置随输入变化，保留完整请求观察。")
        text+=capture_design.describe(plan)
        for r in plan['services']:
            for case in r['cases']:
                g=plan['requirements'][case]
                text.append(f"- {case} · {g['steps']} 步。每条必需的完整执行路径至少覆盖 1 个全卡对齐实例，建议达到 {r.get('prefer',3)} 个。")

    if plan['selected'] and plan['selected'][0].get('fields'):
        text+=['','## 请求参数','']
        for svc in plan['deployments']:
            vals={json.dumps(c['fields'],ensure_ascii=False,sort_keys=True) for c in plan['selected'] if c['service']==svc}
            for value in sorted(vals):text.append('- '+svc+' '+value)
    if phase=='benchmark':text+=['','正式请求关闭 Profiler，预热、失败、异常和调试请求单独记录。']
    else:text+=['','采集使用单独的服务和独立预热。覆盖不足时保留原始记录，不自动增加请求。']
    text+=['','## 逐项覆盖目标','']
    for name,g in plan['requirements'].items():text.append('- '+name+' · 关键路径 '+'、'.join(g['essential'])+'。条件路径 '+'、'.join(g['conditional']))
    text+=['','参数、文件摘要和范围见同目录 plan.json。出现资源冲突、超时、数据质量错误或身份变化时停止。']
    return '\n'.join(text)+'\n'

def make(spec,phase,dest):
    os.umask(0o077)
    dest.mkdir(mode=0o700,parents=True,exist_ok=False)
    raw=dest/'private';raw.mkdir()
    obj=prepare(spec,phase,raw)
    obj['directory']=str(dest)
    obj['created_utc']=utc()
    obj['plan_id']=digest(obj)
    write(dest/'plan.json',obj)
    (dest/'Review.md').write_text(review(obj,phase))
    return {k:obj[k] for k in ('phase','summary','blockers','plan_id')}

def system_guard(spec,plan):
    envs=[]
    job=read(spec);root=spec.parent
    if plan.get('profiler_check') is not None:
        require(plan['profiler_check']==capture_design.capabilities(),'profiler installation changed')
    checked_roots=set()
    for svc in plan['deployments']:
        cfg=job['services'][svc]
        folder,d,m,fw,s,ranks=script_context(job,root,svc,{})
        env=read(folder/'environment.json');envs.append(env)
        if cfg.get('model_dir'):
            mp=Path(cfg['model_dir'])
            for rel,fp in m['files'].items():require(sha(local(mp,rel))==fp,'model changed')
            if 'components' in m:require(catalog.components(mp,m['knowledge']['snapshot'])==m['components'],'model components changed')
        if env['origin']=='npu-smi':
            require(cfg.get('model_dir'),'provide model root for revalidation')
            require(plan['deployments'][svc]['path_environment']=={k:os.getenv(k) for k in cfg.get('path_environment',[])},'changed runtime dependencies')
        if env['origin']=='npu-smi' and job.get('check_s1_snapshot'):
            source_key='scan/'+digest({key:v['root'] for key,v in fw.items()})
            if source_key not in checked_roots:
                require((Path(plan['runtime'])/'task.db').is_file(),'no current S1 runtime')
                from contextlib import closing
                import sqlite3
                class Reader:
                    def get(self,c,k):
                        return self.db.execute('SELECT * FROM current WHERE category=? AND key=?',(c,k)).fetchone()
                with closing(sqlite3.connect((Path(plan['runtime'])/'task.db').as_uri()+'?mode=ro',uri=True)) as conn:
                    db=Reader()
                    db.db=conn;conn.row_factory=sqlite3.Row
                    snap=framework_scan.cache_read(db,source_key)
                require(bool(snap),'missing S1 framework source snapshot')
                actual={}
                for pkg,meta in fw.items():
                    base=Path(meta['root'])
                    require(snap['components'][pkg]['commit']==meta['commit'],'incompatible S1 snapshot')
                    for p in base.rglob('*'):
                        if p.suffix not in ('.py','.yaml','.yml','.json','.toml','.cpp','.cc','.h','.hpp','.c') or p.is_symlink() or not p.is_file():continue
                        rel=p.relative_to(base)
                        if any(t in {'.git','.venv','__pycache__','build','node_modules'} for t in rel.parts):continue
                        actual[pkg+'/'+rel.as_posix()]=sha(p)
                require(actual=={k:x['sha'] for k,x in snap['files'].items()},'deployed framework files changed since S1')
                checked_roots.add(source_key)
        for name,meta in fw.items():
            r=Path(meta['root'])
            if r.exists():require(all(framework_scan.identity(name,r)[k]==meta[k] for k in ['root','version','commit']),'framework identity changed')
            else:raise ValueError('framework no longer present')
        if job['protocol']=='async_video':require(shutil.which('ffprobe'),'ffprobe missing')
        import importlib.util
        require(importlib.util.find_spec('requests'),'requests missing')
    if any(x['origin']=='npu-smi' for x in envs):
        physical=discovery.environment(True,[],True)
        from device_map import parse_map
        mapping=parse_map(discovery.command('npu-smi','info','-m')) if any(x.get('device_mapping') for x in envs) else None
        for env in envs:
            require(env.get('mapping_status')!='unresolved','unresolved device mapping')
            if env.get('device_mapping'):
                require(env['device_mapping']['rows']==mapping['rows'],'logical device mapping changed')
            require(env['origin']=='npu-smi' and env.get('physical_inventory',env['devices'])==physical['devices'] and env.get('driver')==physical.get('driver'),'device state changed')
        require(all(q['health']=='OK' for q in physical['devices']),'unhealthy device')
        if job.get('exclusive'):
            smi=discovery.command('npu-smi','info')
            state=discovery.occupancy(smi)
            require(state['devices']==physical['devices'] and state['exclusive_ready'],'NPU occupancy unknown or busy')
    return True

def inspect_plan(path):
    # Never starts a service, contacts an inference endpoint or issues an approval.
    p=read(path/'plan.json')
    identity=p.pop('plan_id')
    require(digest(p)==identity and p['directory']==str(path),'changed document')
    require(p['code']==release_signature(),'new program revision')
    require(all(sha(Path(k))==v for k,v in p['bindings'].items()),'modified input')
    require(not (path/'decision.json').exists(),'plan consumed')
    require(not p['blockers'] and p['services'],'blocked draft')
    system_guard(Path(p['source']),p)
    ports=set()
    for proto in ['tcp','tcp6']:
        proc=Path('/proc/net')/proto
        if proc.is_file():
            for line in proc.read_text().splitlines()[1:]:
                fields=line.split()
                if len(fields)>3 and fields[3]=='0A':ports.add(int(fields[1].split(':')[-1],16))
    for q in p['services']:
        src=path/'private'/(q['key']+'.json')
        require(sha(src)==p['jobs'][q['key']] and digest(live.design(src))==q['design'],'review invalidated')
        spec=read(src)
        if spec.get('start_script'):require(urlsplit(spec['target']).port not in ports,'target port occupied')
    usage=shutil.disk_usage(path)
    need=sum(q['limits']['disk_mb'] for q in p['services'])+max(q['limits']['reserve_mb'] for q in p['services'])
    require(usage.free/1e6>need,'insufficient disk')
    return dict(plan_id=identity,status='awaiting_user_confirmation',phase=p['phase'],file_checks=len(p['bindings']),
        checked_services=len(p['services']),available_GiB=round(usage.free/2**30,1),required_GiB=round(need*1e6/2**30,1),formal=p['summary']['formal_requests'],
        maximum_requests=sum(q['max_requests'] for q in p['services']))

def authorize(path,phase,approval,confirmation):
    path=path.resolve()
    p=read(path/'plan.json')
    ident=p.pop('plan_id')
    require(ident==digest(p)==approval and phase==p['phase'] and p['directory']==str(path),'stale approval, wrong stage or modified plan')
    require(not p['blockers'] and p['services'],'blocked or empty plan')
    require(confirmation.strip() and confirmation!=ident and len(confirmation)<=300,'explicit user confirmation reference required')
    require(sha(path/'Review.md')==__import__('hashlib').sha256(review(p,phase).encode()).hexdigest(),'review changed')
    require(p['code']==release_signature(),'Skill changed')
    for k,h in p['bindings'].items():require(sha(Path(k))==h,'input changed, request fresh approval')
    for name,hashval in p['jobs'].items():
        src=path/'private'/(checked(name)+'.json')
        require(sha(src)==hashval,'job changed')
        spec=live.design(src)
        require(all(t['phase']==phase for t in spec['plan']['tasks']),'mixed task types')
        expected=next(q for q in p['services'] if q['key']==name)
        require(digest(spec)==expected['design'],'binding changed')
    require(not (path/'decision.json').exists(),'approval already used')
    p['plan_id']=ident
    return p

def checkpoint(p,batch,records):
    """Keep resumable benchmark snapshots in this job's state directory only."""
    db=TaskState(p['runtime'])
    try:
        with db.transaction():
            src='collection/'+p['plan_id']+'/'+batch
            ctx=dict(phase=p['phase'],plan=p['plan_id'],batch=batch,services=p['deployments'])
            ids=[db.put('benchmarks',src+'/'+row['case']+'/'+str(row['replicate']),dict(row,context=ctx),src)
                 for row in records]
        return dict(revisions=ids,active=db.verify())
    finally:db.close()

def finalize(plan,run):
    """Publish each finished job independently. Failed jobs never publish partial measurements."""
    import path_evidence
    allrows=[];evidence={};updates={};approved=[]
    for q in plan['services']:
        name=q['key'];stage=run/name;folder=stage/'run'
        if not (stage/'complete.json').is_file():continue
        events=[json.loads(s) for s in (folder/'execution.jsonl').read_text().splitlines()]
        raw=read(stage/'plan.json');tally=Counter();rows=[]
        require({e['task'] for e in events if e['status']=='complete'}==set(range(len(raw['tasks']))),'incomplete execution')
        for event in events:
            if event['status']!='request':continue
            i=event['task'];entry=raw['tasks'][i];s=event['sample']
            tally[i]+=1
            item=dict(case=entry['id'],service=q['service'],scenario=entry.get('scenario'),replicate=tally[i],
                      version=raw['version'],measurement=plan['phase'],input_digest=digest(entry['payload']),
                      scope='service_reported' if 'duration' in entry['payload'] else 'stream_client',
                      seconds=s['seconds'],memory_mb=s.get('memory_mb'),observed=s.get('observed',{}),
                      metrics={k:s[k] for k in ('input_tokens','output_tokens','ttft_s','request_id','stages_s') if k in s})
            rows.append(item)
        require(all(tally[i]==t['repeats'] for i,t in enumerate(raw['tasks'])),'formal count mismatch')
        if plan['phase']=='profile':
            quality=path_evidence.audit(folder/'accepted'/'profile-0',raw,plan['requirements'][q['cases'][0]])
        else:quality=dict(verified=True,paths='not measured',count=len(rows))
        if plan['phase']=='benchmark':updates[name]=checkpoint(plan,name,rows)
        evidence[name]=quality
        if quality['verified']:approved.append(name)
        allrows.extend(rows)
    valid=len(approved)==len(plan['services'])
    doc=dict(plan=plan['plan_id'],stage=plan['phase'],valid=valid,approved=approved,quality=evidence,
             rows=allrows,task_updates=updates)
    write(run/'handoff.json',doc)
    if plan['phase']=='benchmark':
        with (run/'results.csv').open('w',newline='',encoding='utf-8-sig') as h:
            w=csv.DictWriter(h,fieldnames=['case','scenario','service','version','replicate','seconds','memory_mb','scope'],extrasaction='ignore')
            w.writeheader();w.writerows(allrows)
    lines=['# 采集交接','',f"阶段 {plan['phase']}。质量通过的作业 {len(approved)}/{len(plan['services'])}，已完成作业的正式记录共 {len(allrows)} 条。"]
    if not valid:lines.append('存在未通过的作业。后续分析仅允许使用 approved 中的记录，其他部分先检查缺失证据。')
    lines.append('详细证据及测量边界见 handoff.json。Profiling 请求与预热不可计作性能基线。')
    (run/'CollectionReport.md').write_text('\n\n'.join(lines)+'\n')
    return dict(valid=valid,approved=approved,records=len(allrows))

def execute(path,phase,approval,confirmation):
    os.umask(0o077)
    p=authorize(path,phase,approval,confirmation)
    inspect_plan(path)
    source=Path(p['source'])
    run=path/'execution'
    require(not run.exists(),'new plan required')
    db=TaskState(p['runtime'])
    try:db.verify()
    finally:db.close()
    with (path/'decision.json').open('x') as f:
        json.dump(dict(phase=phase,plan=approval,reference=confirmation,time=utc()),f)
    if p.get('continuation'):
        base=Path(p['continuation']['benchmark'])
        earlier=collection_audit.audit(base,allow_partial=True)
        require(earlier['partial'] and earlier['plan']==p['continuation']['plan'],'prior run changed')
        with (base/'continuation.json').open('x') as f:
            json.dump(dict(plan=approval,path=str(path)),f)
    run.mkdir(mode=0o700)
    try:
        for index,q in enumerate(p['services']):
            name=q['key'];spec=path/'private'/(name+'.json')
            require(sha(spec)==p['jobs'][name],'changed job')
            system_guard(source,p)
            disk=shutil.disk_usage(run).free/1e6
            require(disk>q['limits']['reserve_mb']+q['limits']['disk_mb'],'insufficient free disk')
            result=live.command('deploy',spec,[str(run/name),q['design']])
            write(run/name/'complete.json',result)
            config=read(source)
            service=config['services'][q['service']]
            if config.get('exclusive') and service.get('start_script'):
                env=read(absolute(source.parent,service['s1'])/'environment.json')
                if env['origin']=='npu-smi':
                    expected={d['id'] for d in env.get('physical_inventory',env['devices'])}
                    collection_audit.wait_free(lambda:discovery.command('npu-smi','info'),expected)
                    write(run/name/'released.json',dict(physical=sorted(expected),time=utc()))
    except BaseException as e:
        write(run/'failure.json',dict(reason=str(e)[:320],time=utc(),automatic_retry=False))
        raise
    finally:summary=finalize(p,run)
    require(summary['valid'],'some evidence was not accepted')
    return summary

def recover(root,key,out,workers):
    """Recheck a stopped profile without starting a model or submitting a request."""
    import path_evidence
    p=read(root/'plan.json');identity=p.pop('plan_id')
    require(p['phase']=='profile' and digest(p)==identity and p['directory']==str(root),'invalid plan')
    job=next(x for x in p['services'] if x['key']==checked(key))
    raw=root/'private'/(key+'.json')
    require(sha(raw)==p['jobs'][key],'changed task')
    cfg=read(raw);folder=root/'execution'/key
    lifecycle=[json.loads(line) for line in (folder/'lifecycle.jsonl').read_text().splitlines()]
    stopped=lifecycle[-1]['event']=='launcher_exited'
    log=folder/'service.log'
    offset=read(folder/'trace/log-offset.json')['bytes']
    with log.open('rb') as f:
        f.seek(offset)
        stopped_ok=b'POST /stop_profile HTTP/1.1" 200' in f.read()
    require(stopped_ok,'no successful stop acknowledgement')
    journal=[json.loads(line) for line in (folder/'run/execution.jsonl').read_text().splitlines()]
    require(sum(v['status']=='request' and v['sample'].get('quality') is True for v in journal)==1 and
            any(v['status']=='stop_requested' for v in journal),'no completed profiled request')
    require(not out.is_relative_to(root),'write outside original plan')
    out.mkdir(parents=True,exist_ok=False)
    ranks=cfg['ranks'];target=cfg['profile_cases'][0]
    opts=dict(cfg['markers'],export_workers=workers)
    q=dict(output=str(out),ranks=ranks,requested_paths=target['paths'],timeout=1800)
    # Preserve active exporter and raw capture. DB/text regeneration only uses isolated copies.
    trace=folder/'trace'
    snapshots=out.with_name(out.name+'-snapshot');snapshots.mkdir()
    shutil.copy2(trace/'log-offset.json',snapshots/'log-offset.json')
    for rank in ranks:
        source=trace/f'diffusion_rank{rank}'
        require(source.resolve().is_relative_to(trace.resolve()),'invalid rank source')
        children=list(source.glob('*_ascend_pt'))
        require(len(children)==1 and not children[0].is_symlink(),'expected one source per rank')
        folder_in=children[0]
        dst=snapshots/source.name/folder_in.name
        dst.mkdir(parents=True)
        def copy_file(src,dest):
            require(not Path(src).is_symlink(),'unexpected link in capture')
            shutil.copy2(src,dest)
            require(sha(Path(src))==sha(Path(dest)),'capture changed during snapshot')
        ready=list(folder_in.glob('ASCEND_PROFILER_OUTPUT/ascend_pytorch_profiler_*.db'))
        if stopped and len(ready)==1 and ready[0].with_name('kernel_details.csv').is_file():
            for f in (ready[0],ready[0].with_name('kernel_details.csv')):copy_file(f,dst/f.name)
        else:
            for f in folder_in.glob('profiler*.json'):copy_file(f,dst/f.name)
            for part in [folder_in/'FRAMEWORK',*folder_in.glob('PROF_*')]:
                require(part.is_dir() and not part.is_symlink(),'capture not available')
                shutil.copytree(part,dst/part.name,copy_function=copy_file,ignore=shutil.ignore_patterns('mindstudio_profiler_log','mindstudio_profiler_output','analyze','sqlite','summary','timeline','*.db'))
    live.export_window(q,snapshots,log,opts,{})
    quality=path_evidence.audit(out,dict(ranks=ranks,tasks=[target],path_rules=cfg['path_rules']),p['requirements'][target['id']])
    write(out/'quality.json',dict(plan=identity,case=target['id'],service=key,quality=quality))
    return dict(verified=quality['verified'],issues=quality['issues'],ranks=ranks)

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='act',required=True)
    sub.add_parser('devices')
    g=sub.add_parser('plan')
    g.add_argument('spec',type=Path);g.add_argument('output',type=Path)
    a=sub.add_parser('recover');a.add_argument('path',type=Path);a.add_argument('job');a.add_argument('out',type=Path);a.add_argument('--workers',type=int,default=1)
    a=sub.add_parser('inspect');a.add_argument('path',type=Path)
    a=sub.add_parser('audit');a.add_argument('path',type=Path);a.add_argument('--completed-only',action='store_true')
    a=sub.add_parser('status');a.add_argument('path',type=Path)
    a=sub.add_parser('summary');a.add_argument('path',type=Path)
    a=sub.add_parser('reconcile');a.add_argument('path',type=Path)
    a.add_argument('--runtime-dir',type=Path,required=True);a.add_argument('--plan-id',required=True)
    e=sub.add_parser('run')
    e.add_argument('path',type=Path);e.add_argument('--approve',required=True)
    e.add_argument('--user-confirmation',required=True)
    for t in [g,e]:t.add_argument('--phase',choices=['benchmark','profile'],required=True)
    supp=sub.add_parser('supplement');supp.add_argument('input',type=Path)
    a=sub.add_parser('window');a.add_argument('trace',type=Path)
    c=parser.parse_args(sys.argv[2:])
    if c.act=='devices':res=discovery.occupancy(discovery.command('npu-smi','info'))
    elif c.act=='plan':res=make(c.spec.resolve(),c.phase,c.output.resolve())
    elif c.act=='recover':res=recover(c.path.resolve(),c.job,c.out.resolve(),c.workers)
    elif c.act=='inspect':res=inspect_plan(c.path.resolve())
    elif c.act=='audit':res=collection_audit.audit(c.path.resolve(),allow_partial=c.completed_only)
    elif c.act=='status':res=collection_audit.status(c.path.resolve())
    elif c.act=='summary':res=collection_audit.bundle(c.path.resolve(),{})[0]
    elif c.act=='reconcile':res=collection_audit.reconcile(c.path.resolve(),c.runtime_dir.resolve(),c.plan_id)
    elif c.act=='run':res=execute(c.path.resolve(),c.phase,c.approve,c.user_confirmation)
    elif c.act=='supplement':
        import path_evidence
        res=path_evidence.supplemental(**read(c.input))
    else:res=policy.recommend(**read(c.trace))
    print(json.dumps(res,ensure_ascii=False))
