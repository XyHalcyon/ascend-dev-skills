"""Read framework code as data. Cache only structural summaries, never source or credentials."""
import ast,hashlib,importlib.metadata as metadata,importlib.util as iu,json,re,shlex,sys,subprocess,zlib
from collections import Counter,defaultdict
from pathlib import Path
from catalog import file_sha
from integrity import digest,require
COMPONENTS={'vllm':'vllm','vllm-ascend':'vllm_ascend','vllm-omni':'vllm_omni'}
ROLES={
'请求入口':r'create_(chat_completion|completion|video|image)|api_server|serve_http|add_api_route',
'调度':r'\bschedule\b|schedule_step|add_request|dispatch_request|scheduler_step',
'模型加载':r'load_(model|weights)|get_model|initialize_model',
'模型执行':r'execute_model|diffusion_forward|model_runner|forward_step|^forward$',
'并行组':r'init_distributed|initialize_model_parallel|get_(tp|pp|ep|sp)_group',
'缓存':r'kv_cache|cache_hit|cache_step|cache_dit|cache_backend',
'专家路由':r'moe|routed_experts|topk_expert|dispatch_expert',
'阶段转换':r'prefill|decode_step|denois|diffusion_step|timestep|step_index',
'通信':r'all_?(gather|reduce|to_?all)|reduce_?scatter|broadcast',
'注意力':r'flash_att|flashattention|sparse_att|attention_forward|fused_infer_attention',
'算子实现':r'torch_npu\.|torch\.ops\.|custom_op|npu_',
'编码解码':r'encode_(video|image|audio)|decode_(video|image|audio)|vae\.(encode|decode)',
'性能接口':r'start_profile|stop_profile|start_profiling|stop_profiling|step_profiler'}
MATCH=[(k,re.compile(v,re.I)) for k,v in ROLES.items()]
FLAGS=set('omni num-gpus usp ring text-encoder-tp-size enable-submodule-offload kv-offload-config kv-isolate vae-parallel-mode vae-use-tiling vae-patch-parallel-size diffusion-attention-config cache-backend cache-config tensor-parallel-size pipeline-parallel-size data-parallel-size expert-parallel-size enable-expert-parallel enable-prefix-caching enable-chunked-prefill enforce-eager max-model-len max-num-seqs max-num-batched-tokens quantization dtype kv-cache-dtype block-size gpu-memory-utilization speculative-config compilation-config distributed-executor-backend enable-cache-dit-summary attention-backend'.split())
SAFE_KEYS=set('mode kv_refresh_interval kv_host_quantization cache_dit_policy max_refresh_interval default backend block_sparse sparsity start_step Fn_compute_blocks Bn_compute_blocks max_warmup_steps residual_diff_threshold max_continuous_cached_steps enable_taylorseer num_speculative_tokens method level'.split())
def filtered(v):
    if isinstance(v,dict):return {k:filtered(x) for k,x in v.items() if k in SAFE_KEYS}
    if isinstance(v,(int,float,bool)) or v is None:return v
    return v if isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_:+.-]{1,80}',v) else 'unresolved'
def launch(path):
    if not path:return {}
    flags={};env={};notes=[]
    raw=path.read_text(errors='replace')
    for k,v in re.findall(r'(?m)^\s*(?:export +)?(HCCL_CONNECT_TIMEOUT|MINDIE_SD_FA_TYPE|VLLM_OMNI_PARALLEL_AAC|ASCEND_RT_VISIBLE_DEVICES|PYTORCH_NPU_ALLOC_CONF)\s*=\s*(\S+)',raw):
        env[k]=filtered(v.strip('\'"'))
    try:tokens=shlex.split(raw.replace('\\\n',' '),comments=True)
    except ValueError:tokens=[];notes.append('shell syntax unresolved')
    for i,t in enumerate(tokens):
        if not t.startswith('--'):continue
        k,sep,v=t[2:].partition('=')
        if k not in FLAGS:continue
        if not sep:v=tokens[i+1] if i+1<len(tokens) and not tokens[i+1].startswith('-') else True
        if isinstance(v,str):
            try:v=json.loads(v)
            except ValueError:pass
        if k in flags and flags[k]!=filtered(v):notes.append('multiple candidates '+k)
        flags[k]=filtered(v)
    return dict(file=path.name,sha256=file_sha(path),flags=flags,environment=env,notes=notes,
                scope='脚本静态配置候选，变量、条件分支和后续覆盖需运行记录确认')
def resolve(roots,auto):
    targets={}
    if auto:
        for dist,mod in COMPONENTS.items():
            try:s=iu.find_spec(mod)
            except (ImportError,ValueError):continue
            if s and s.origin:targets[dist]=Path(s.origin).parent.resolve()
    for s in roots:
        dist,sep,p=s.partition('=')
        require(sep and dist in COMPONENTS and p,'unsupported framework root')
        root=Path(p).resolve(strict=True);name=COMPONENTS[dist]
        targets[dist]=root/name if (root/name/'__init__.py').is_file() else root
    return targets

def identity(dist,root):
    version=None;commit=None
    try:
        s=iu.find_spec(COMPONENTS[dist])
        if s and s.origin and Path(s.origin).parent.resolve()==root:version=metadata.version(dist)
    except (metadata.PackageNotFoundError,ValueError,ImportError):pass
    for d in (root,root.parent):
        if (d/'.git').exists():
            try:
                r=subprocess.run(['git','-C',str(d),'rev-parse','--verify','HEAD'],capture_output=True,text=True,timeout=6)
                if r.returncode==0 and re.fullmatch('[0-9a-f]{40,64}',r.stdout.strip()):commit=r.stdout.strip()
            except (OSError,subprocess.TimeoutExpired):pass
            break
    return dict(component=dist,version=version,commit=commit,root=str(root))

def analyze_file(raw,mod,package):
    try:tree=ast.parse(raw)
    except (SyntaxError,ValueError,UnicodeError,RecursionError) as e:return {'error':type(e).__name__}
    imports=set();stack=[];calls=[];guards=[];roles=defaultdict(list);counts=Counter();classes=[]
    def mark(token,ln,fn):
        for role,pat in MATCH:
            if pat.search(token):
                counts[role]+=1
                if len(roles[role])<6:roles[role].append([ln,fn,token[:130]])
    class Visit(ast.NodeVisitor):
        def visit_Import(self,n):
            imports.update(a.name for a in n.names)
        def visit_ImportFrom(self,n):
            name=n.module or ''
            if n.level:
                try:name=iu.resolve_name('.'*n.level+name,package)
                except (ValueError,ImportError):return
            imports.add(name);imports.update(name+'.'+a.name for a in n.names)
        def visit_ClassDef(self,n):
            classes.append([n.lineno,n.name]);stack.append(n.name);self.generic_visit(n);stack.pop()
        def visit_FunctionDef(self,n):
            stack.append(n.name);mark(n.name,n.lineno,'.'.join(stack))
            if any(a.arg=='step_profiler' for a in n.args.args):mark('step_profiler',n.lineno,'.'.join(stack))
            self.generic_visit(n);stack.pop()
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_Call(self,n):
            if isinstance(n.func,(ast.Name,ast.Attribute)):
                p=n.func;parts=[]
                while isinstance(p,ast.Attribute):parts.append(p.attr);p=p.value
                if isinstance(p,ast.Name):parts.append(p.id)
                ref='.'.join(reversed(parts))[:160]
                if ref:
                    fn='.'.join(stack) or '<module>'
                    mark(ref,n.lineno,fn)
                    if stack:calls.append([n.lineno,fn,ref])
            self.generic_visit(n)
        def visit_If(self,n):
            names=sorted({p.id if isinstance(p,ast.Name) else p.attr for p in ast.walk(n.test) if isinstance(p,(ast.Name,ast.Attribute))})
            if names:guards.append([n.lineno,'.'.join(stack),names[:16]])
            self.generic_visit(n)
    try:Visit().visit(tree)
    except RecursionError:return dict(error='RecursionError')
    return dict(classes=classes,imports=sorted(imports),role_counts=dict(counts),roles=dict(roles),calls=calls,guards=guards)

def cache_read(db,key):
    row=db.get('frameworks',key)
    if row:
        body=json.loads(row['body'])
        require(digest(body)==row['sha'],'changed knowledge record')
        r=db.db.execute('SELECT content FROM artifacts WHERE sha=?',(body['artifact'],)).fetchone()
        require(r and hashlib.sha256(r[0]).hexdigest()==body['artifact'],'cache digest mismatch')
        return json.loads(zlib.decompress(r[0]))
    return None

def reverse_closure(old,new,changes):
    inverse=defaultdict(set)
    for files in [old,new]:
        mods={v['mod']:k for k,v in files.items() if 'mod' in v}
        for k,v in files.items():
            for imp in v.get('imports',[]):
                if imp in mods:inverse[mods[imp]].add(k)
    impacted=set(changes);queue=list(changes)
    while queue:
        for parent in inverse[queue.pop()]-impacted:
            impacted.add(parent);queue.append(parent)
    return sorted(impacted)

def scan_frameworks(db,roots,script,refs,reuse):
    launch_info=launch(script)
    if not roots:return dict(status='miss',reason='no supported framework selected',launch=launch_info,components={},parsed=0,reused=0),{},None
    ids={k:identity(k,d) for k,d in roots.items()}
    site='scan/'+digest({k:v['root'] for k,v in ids.items()})
    parser=digest([file_sha(Path(__file__)),sys.version_info[:2]])
    prev=cache_read(db,site) if reuse else None
    old=prev['files'] if prev and prev['parser']==parser else {}
    files={};changed=[];n=0;reused=0
    for dist,root in sorted(roots.items()):
        require(root.is_dir(),'missing package')
        for p in sorted(root.rglob('*')):
            if p.suffix not in ('.py','.yaml','.yml','.json','.toml','.cpp','.cc','.h','.hpp','.c') or p.is_symlink() or not p.is_file():continue
            rel=p.relative_to(root)
            if any(t in {'.git','.venv','__pycache__','build','node_modules'} for t in rel.parts):continue
            k=dist+'/'+rel.as_posix()
            sha=file_sha(p)
            if k in old and old[k]['sha']==sha:
                files[k]=old[k]
                if p.suffix=='.py':reused+=1
                continue
            changed.append(k);row=files[k]=dict(sha=sha)
            if p.suffix!='.py':continue
            mod=COMPONENTS[dist]+'.'+'.'.join(rel.with_suffix('').parts)
            pkg=mod.removesuffix('.__init__') if p.name=='__init__.py' else mod.rpartition('.')[0]
            if p.name=='__init__.py':mod=pkg
            raw=p.read_bytes();require(hashlib.sha256(raw).hexdigest()==sha,'source changed during scan')
            row.update(mod=mod,**analyze_file(raw,mod,pkg));n+=1
    deleted=sorted(set(old)-set(files))
    affected=reverse_closure(old,files,changed+deleted)
    bad=[p for p,r in files.items() if 'error' in r]
    require(all(any(f.startswith(d+'/') and f.endswith('.py') for f in files) for d in roots),'empty framework tree')
    patterns={re.sub('[^a-z0-9]','',k.lower()) for k in refs if len(k)>3}
    patterns.discard('')
    def selected(p):
        key=re.sub('[^a-z0-9]','',p.lower())
        return any(t in key for t in patterns) or any(re.sub('[^a-z0-9]','',name.lower()) in patterns for ln,name in files[p].get('classes',[]))
    focused=sorted(p for p in files if selected(p) and 'mod' in files[p])
    roles=defaultdict(list);totals=Counter()
    for p in sorted(files,key=lambda p:(p not in focused,p)):
        v=files[p]
        totals.update(v.get('role_counts',{}))
        for role,examples in v.get('roles',{}).items():
            for line,fn,ref in examples:
                if len(roles[role])<12:roles[role].append(dict(path=p,line=line,caller=fn,call=ref))
    changes={}
    for dist,ident in ids.items():
        was=prev and prev['components'].get(dist)
        pick=lambda ks:[k for k in ks if k.startswith(dist+'/')]
        added=[k for k in pick(changed) if k not in old]
        modified=[k for k in pick(changed) if k in old]
        size=len([k for k in files if k.startswith(dist+'/') and k.endswith('.py')])
        parsed=len([k for k in added+modified if k.endswith('.py')])
        state='miss' if not was else ('partial' if was!=ident or added or modified or pick(deleted) or pick(bad) or pick(affected) else 'full')
        changes[dist]=dict(status=state,**ident,python_files=size,parsed=parsed,reused=size-parsed,added=added,modified=modified,
            removed=pick(deleted),affected=pick(affected),parse_errors=pick(bad))
    snapshot=dict(parser=parser,components=ids,files=files,launch=launch_info,focus=sorted(patterns))
    updated=bool(prev and prev['launch']!=launch_info)
    ref_changed=bool(prev and prev.get('focus')!=sorted(patterns))
    state='miss' if not prev else ('partial' if ref_changed or updated or bad or any(i['status']!='full' for i in changes.values()) else 'full')
    focus={p:{k:v for k,v in files[p].items() if k in ('roles','guards','calls','classes','sha')} for p in focused}
    return dict(status=state,model_context_changed=ref_changed,components=changes,launch=launch_info,launch_changed=updated,parsed=n,reused=reused,errors=bad,
                scope='静态源码和启动配置，动态分派、运行分支与二进制内核需另行验证',
                symbols_by_role=dict(totals),examples_by_role=dict(roles),model_candidates=focused,
                model_source_details=focus),snapshot,site

