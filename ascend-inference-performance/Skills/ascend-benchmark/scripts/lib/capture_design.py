"""Preflight only. Turn inventory and requests into falsifiable coverage criteria."""
import importlib.util, math, re
from pathlib import Path
from integrity import require
from scope import sha,local
from collection_policy import nested

def literal_prompt(root,src,bind):
    """Read one literal heredoc. Never source or evaluate a test file."""
    file=local(root,src['file'])
    name=src['block']
    require(re.fullmatch(r'[\w.-]+',name) and file.is_file() and file.stat().st_size<8388608,'invalid prompt source')
    bind[str(file)]=sha(file)
    lines=file.read_text(encoding='utf-8-sig').splitlines()
    hits=[];i=0
    while i<len(lines):
        m=re.fullmatch(r"""\s*cat\s*>\s*([^<>\s]+)\s*<<\s*'([a-zA-Z_]\w*)'\s*""",lines[i])
        i+=1
        if not m:continue
        j=lines.index(m[2],i)
        if m[1].strip('"\'').split('/')[-1]==name:hits.append('\n'.join(lines[i:j]))
        i=j+1
    require(len(hits)==1 and hits[0].strip(),'expected exactly one quoted literal prompt block')
    return hits[0]

def capabilities():
    # Static surface check, without importing torch or initializing any device.
    spec=importlib.util.find_spec('torch_npu')
    if not spec or not spec.submodule_search_locations:return {}
    root=Path(next(iter(spec.submodule_search_locations)))/'profiler'
    files=[f for f in root.glob('*.py') if not f.is_symlink() and f.stat().st_size<2000000]
    raw=b'\n'.join(f.read_bytes() for f in files)
    return dict(files={p.name:sha(p) for p in sorted(files)},symbols=[k for k in (
        'Level1','PipeUtilization','AiCoreNone','ExportType.Db','ExportType.Text','_ExperimentalConfig') if k.encode() in raw])

def settings(purpose,platform):
    require(purpose in ('timeline','pipeline'),'unsupported capture goal')
    metric='PipeUtilization' if purpose=='pipeline' else 'AiCoreNone'
    needed=['Level1',metric,'ExportType.Db','ExportType.Text','_ExperimentalConfig']
    missing=[s for s in needed if s not in platform.get('symbols',[])]
    return dict(level='Level1',metric=metric,record_shapes=True,with_stack=False,profile_memory=False,
        export=['Text','Db'],window='whole_request',purpose=purpose,unverified_symbols=missing,
        rationale=['逐卡对齐主机步标记与设备核，分析计算和通信重叠。','保留输入形状区分同类算子的主干与辅助计算。', 
          '需分析热点算子的流水线活跃度，采集流水线指标。' if purpose=='pipeline' else '仅分析时间线，不采集流水线计数器。',
          '关闭调用栈和内存事件，降低额外开销。'])

def active_sparse(flags):
    return [v for k,v in nested(flags) if k=='block_sparse' and isinstance(v,dict) and
            v.get('enabled',True) and v.get('sparsity',1)!=0]

def architecture(model,protocol):
    observed=model.get('observed',{})
    candidates=[]
    for file,groups in observed.items():
        for group,data in groups.items():
            if group not in ('$','text_config') or not isinstance(data,dict):continue
            kind=str(data.get('_class_name',''))+' '+str(data.get('architectures',''))
            if protocol=='async_video' and re.search('text[_-]?encoder|tokenizer|vae|vision[_-]?encoder',file+' '+kind,re.I):continue
            for k in ('num_layers','num_hidden_layers','depth','n_layer','n_layers'):
                if type(data.get(k)) is int and data[k]>0:
                    candidates.append(dict(file=file,section=group,field=k,depth=data[k]))
    return candidates

def design(job,svc,identity,model,goal,case,ranks,env,cap,hook,anchor):
    flags=identity['launch'].get('flags',{})
    video=job['protocol']=='async_video'
    opts={**job.get('capture',{}),**svc.get('capture',{})}
    prefer=job['budgets']['profile'].get('prefer',3)
    require(type(prefer)==int and prefer>=1,'invalid preferred instances')
    problems=[];notes=[]
    params=settings(opts.get('purpose','pipeline' if video else 'timeline'),cap)
    if env['origin']=='npu-smi' and params['unverified_symbols']:
        problems.append('未能从本地采集组件核实 '+', '.join(params['unverified_symbols']))
    if len(ranks)>1 and 'collectives' not in goal['essential']:
        goal['conditional'].append('collectives')
    if 'collectives' in goal['essential'] and len(ranks)<2:problems.append('实际卡数与并行配置不符')
    defs=architecture(model,job['protocol'])
    signatures=opts.get('signatures',{})
    if video:
        depths={c['depth'] for c in defs}
        if len(depths)>1:problems.append('多个模型深度候选，需明确主干配置')
        elif depths:goal['depth']=next(iter(depths))
        if not goal.get('depth') or not goal.get('steps'):problems.append('缺少主干结构或请求步数')
        if hook.get('ambiguous'):problems.append('采集入口未能唯一识别')
        if not goal.get('cache_enabled') and any(k in flags for k in ('cache-config','enable-cache-dit-summary')):
            notes.append('检测到缓存相关字段，未确认开启缓存，禁止从步号推断命中。')
        sparse=active_sparse(flags)
        if not sparse:
            goal.update(routes=['iteration'],configured_switch=None)
            goal['essential']=[n for n in goal['essential'] if n!='transition' and not n.endswith('/full')]+['iteration/full']
            goal['conditional']=[n for n in goal['conditional'] if not n.endswith('/cache')]+(['iteration/cache'] if goal['cache_enabled'] else [])
        else:
            if len(sparse)!=1:problems.append('存在多组稀疏策略，需要明确实际执行的分支')
            switch=sparse[0].get('start_step')
            ratio=sparse[0].get('sparsity')
            if ratio is not None and (type(ratio) not in (int,float) or not 0<ratio<=1):problems.append('稀疏率无效')
            if type(switch)!=int or switch<0:problems.append('无法确定稀疏切换条件')
            elif switch==0:
                problems.append('从起始步启用稀疏策略，需单独核实是否存在稠密阶段')
            elif switch>=goal['steps']:
                problems.append('请求步数未跨过 start_step，无法覆盖切换后的完整步。须确认更长的输入或采集目标')
            else:
                goal['candidate_slots']={'dense':switch,'sparse':goal['steps']-switch}
                if min(goal['candidate_slots'].values())<prefer:notes.append('候选步数不足以支持建议样本量，禁止用缓存步凑数。')
                notes.append('切换位置由配置推测，实际路径以逐卡算子类型、形状、调用次数和缓存记录为准。')
        if signatures:
            require(set(signatures)==set(goal['routes']),'one signature per route required')
            for rule in signatures.values():
                require(isinstance(rule,dict) and set(rule)<={'type','shape','calls'} and isinstance(rule.get('type'),str)
                    and rule['type'].strip() and ('shape' not in rule or isinstance(rule['shape'],str))
                    and type(rule.get('calls',1))==int and rule.get('calls',1)>0,'invalid kernel signature')
            require(len({(v['type'],v.get('shape')) for v in signatures.values()})==len(signatures),'duplicate route signatures')
        notes.append('保留完整请求，记录输入、每一步及输出边界。首尾只有粗粒度时间窗，无法单独证明各编码或解码子阶段耗时。')
        if goal.get('cache_enabled'):notes.append('缓存取决于输入和运行状态，未命中按未覆盖报告，不自动补采。')
    else:
        p=case['payload']
        goal['decode_limit']=p.get('max_completion_tokens',p.get('max_tokens'))
        if goal['decode_limit'] is not None and goal['decode_limit']<=1:problems.append('生成长度不足以观察首个 token 之后的解码')
        notes.append('从入队到末 token，分别记录预填充、首 token 和后续解码。生成上限不能作为实际输出长度。')
        if 'experts' in goal['essential']:notes.append('按层及设备记录路由、专家负载和跨卡交换，不能由专家数推断实际负载。')
    evidence={}
    for path in goal['essential']+goal['conditional']:
        if '/' in path and video:
            proof='逐卡同一步标记、主干核类型、形状及调用次数'+('，与同一请求缓存日志交叉核对' if goal['cache_enabled'] else '')
        else:
            proof={'transition':'相邻步主干核变化，按实际首次切换定位','collectives':'逐卡集合通信与计算区间取交集',
                   'reference':'参考文件摘要与请求记录，单独编码时长另需阶段标记','input':'首个步标记之前的设备窗口',
                   'output':'末步之后的设备窗口与输出校验','decode':'解码入口和出口事件，缺失时仅保留粗粒度窗口'}.get(path,'服务端请求标识、对应阶段事件与逐卡设备记录')
        evidence[path]=dict(proof=proof,condition='conditional' if path in goal['conditional'] else 'required')
    est=opts.get('estimate_s')
    time_budget=None
    if est:
        require(set(est)=={'startup','warmup','capture','export'} and all(type(x) in (float,int) and math.isfinite(x) and x>0 for x in est.values()),'invalid scheduling assumptions')
        a=dict(est);basis='排期假设，未经实测'
        if anchor.get('count'):
            a['warmup']=anchor['exact_median_s'];basis='预热参考同部署同输入中位数，其余为排期假设'
        w=job['warmup']['profile']
        times=[a['startup']+a['capture']+a['export']+a['warmup']*w[key] for key in ('min_runs','max_runs')]
        time_budget=dict(basis=basis,seconds=a,range_s=times)
        b=job['budgets']['profile']
        if a['startup']>b['startup'] or max(a['warmup'],a['capture'])>b['timeout'] or times[1]-a['startup']>b['seconds']:
            problems.append('排期假设超过现有时间预算')
    return dict(candidate_only=True,parameters=params,proof=evidence,signatures=signatures,
        model_sources=defs,sparse_config=active_sparse(flags),cache_config=flags.get('cache-config',{}),
        hardware=sorted(identity['knowledge']['hardware']),ranks=ranks,notes=notes,blockers=problems,
        estimate=time_budget,entry=hook,inventory_origin=env['origin'])

def describe(plan):
    out=['','## 采集参数和执行依据',''];times=[]
    for key,item in plan.get('capture_design',{}).items():
        p=item['parameters'];g=plan['requirements'][key]
        out+=['### '+key,'',f"设备 {'、'.join(item['hardware'])}，逻辑卡数 {len(item['ranks'])}。以下均为待核验路径。", 
            f"{p['level']}，{p['metric']}，记录输入形状，关闭调用栈及内存事件，导出 Text 和 DB。", ' '.join(p['rationale'])]
        if item['model_sources']:out+=['主干深度候选 '+'、'.join(str(x['depth'])+' 层（'+x['file']+'）' for x in item['model_sources'])+'。']
        if g.get('candidate_slots'):
            z=g['candidate_slots']
            out+=[f"按 start_step={g['configured_switch']} 估算，稠密段 {z['dense']} 个、稀疏段 {z['sparse']} 个候选步，包含可能的缓存步。"]
        if item['sparse_config']:out+=['稀疏配置 '+str(item['sparse_config'])]
        if item['cache_config']:out+=['缓存配置 '+str(item['cache_config'])]
        out+=[*item['notes'],'','| 目标 | 类型 | 验收依据 |','|---|---|---|']
        for path,rule in item['proof'].items():
            out.append('| '+path+' | '+('条件' if rule['condition']=='conditional' else '目标')+' | '+rule['proof']+' |')
        if item['estimate']:
            e=item['estimate'];a=e['seconds'];lo,hi=e['range_s'];times.append((lo,hi))
            out+=['',f"预计 {lo/60:g}～{hi/60:g} 分钟。{e['basis']}。启动 {a['startup']:g} 秒，每次预热 {a['warmup']:g} 秒，正式采集 {a['capture']:g} 秒，导出与校验 {a['export']:g} 秒。"]
        out+=['']
    if times and len(times)==len(plan['selected']):
        a,b=map(sum,zip(*times));out+=[f'串行排期共约 {a/60:g}～{b/60:g} 分钟，未计异常等待。','']
    return out
