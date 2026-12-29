"""Read-only inventory. Discover structural evidence, never import customer code."""
import ast,hashlib,json,re,platform,shutil,subprocess,sys,os
from pathlib import Path
from intake import discover,read,write
from integrity import digest,require

FIELDS=set('model_type architectures hidden_size num_hidden_layers num_attention_heads num_key_value_heads intermediate_size torch_dtype dtype vocab_size num_experts num_local_experts n_routed_experts num_experts_per_tok max_position_embeddings kv_lora_rank qk_rope_head_dim num_layers num_frames in_channels sample_size patch_size num_inference_steps sparse_start cache_enabled num_shared_experts'.split())
FEATURES={
 'prefill':r'\bprefill\b|chunked_prefill','decode':r'decode(_latent)?\b','routing':r'moe|routed_experts|topk_expert',
 'cache':r'kv_cache|cache_hit|cache_step|use_cache','sparse':r'block_?sparse|sparse_att|sparse_start',
 'iteration':r'denois|num_inference_steps|timesteps|diffusion_forward','collectives':r'all_?(gather|reduce|to_?all)|reduce_?scatter',
 'encoding':r'encode_latent|vision_encoder|prepare_reference','profiler':r'torch_npu.profiler|start_profile|start_profiling',
 'quantization':r'quantization|quant_method|quant_config','graph':r'torch.compile|graph_mode'}
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for buf in iter(lambda:f.read(1<<20),b''):h.update(buf)
    return h.hexdigest()
def local(root,name):
    p=(root/name).resolve()
    require(p.is_relative_to(root.resolve()),'path outside input directory')
    return p
def configs(root):
    found=[]
    def visit(x,file,pos):
        if not isinstance(x,dict):return
        part={k:t for k,t in x.items() if k in FIELDS and not isinstance(t,dict)}
        if part:found.append(dict(file=file,location=pos,fields=part))
        for k,y in x.items():
            if isinstance(y,dict):visit(y,file,pos+'.'+k)
    for p in sorted(root.rglob('*config.json'),key=lambda p:(len(p.parts),str(p))):
        if p.is_symlink() or not p.is_file() or p.stat().st_size>5000000:continue
        local(root,p)
        try:visit(read(p),str(p.relative_to(root)),'$')
        except (ValueError,UnicodeError):continue
    return found
def evidence(root,opt):
    paths=set();refs={};framework=set();features={};imports=set();settings={}
    for item in opt.get('config_sources',[])+opt.get('model_sources',[]) or ['.']:
        p=local(root,item)
        for q in [p] if p.is_file() else p.rglob('*'):
            if q.suffix.lower() in ('.py','.sh','.patch','.diff','.toml') and not q.is_symlink() and q.is_file() and q.stat().st_size<3000000:paths.add(q)
    for p in sorted(paths):
        rel=str(p.relative_to(root));body=p.read_text(errors='replace')
        names=[]
        if p.suffix=='.py':
            try:tree=ast.parse(body)
            except SyntaxError:tree=None
            for n in ast.walk(tree) if tree else []:
                if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and (not n.name.startswith('_') or n.name=='__call__'):names.append((n.name,n.lineno))
                if isinstance(n,ast.ImportFrom) and n.module:imports.add(n.module.split('.')[0])
                if isinstance(n,ast.Import):imports.update(a.name.split('.')[0] for a in n.names)
        refs[rel]=dict(sha=sha(p),symbols=names[:100])
        for k,regex in FEATURES.items():
            m=re.search(regex,body,re.I)
            if m:features.setdefault(k,[]).append([rel,body.count('\n',0,m.start())+1])
        for k in re.findall(r'(?i)\b(vllm(?:[-_]omni|[-_]ascend)?|sglang|mindie|mindspore|transformers)\b',body):framework.add(k.lower())
        for k,value in re.findall(r'--(tensor-parallel-size|pipeline-parallel-size|data-parallel-size|expert-parallel-size|max-model-len|dtype|quantization|num-inference-steps|sparse-start)[ =]+([\w.-]+)',body):
            settings.setdefault(k,[]).append([value,rel])
    return dict(files=refs,feature_evidence=features,framework_candidates=sorted(framework),imports=sorted(imports),launch_candidates=settings)

def scan(root,opt):
    root=root.resolve()
    native=configs(root);facts=evidence(root,opt)
    caps=discover(root,opt)
    traits={a for x in native for a in x['fields']}
    structural=[]
    if 'vocab_size' in traits or 'max_position_embeddings' in traits:structural.append('generation')
    if traits.intersection({'n_routed_experts','num_local_experts','num_experts','num_experts_per_tok'}):structural.append('expert')
    if 'num_inference_steps' in traits or 'iteration' in facts['feature_evidence']:structural.append('iteration')
    if 'num_frames' in traits or any('vision' in c['location'] or 'audio' in c['location'] for c in native):structural.append('multimodal')
    fields={k:v for item in reversed(native) for k,v in item['fields'].items()}
    hardware=read(root/'hardware.json') if (root/'hardware.json').is_file() else {}
    hw=opt.get('hardware') or {}
    if isinstance(hw,str):hw={'name':hw}
    specs={x['meta'].get('sku') for x in caps}-{None}
    names={hw.get('name'),hardware.get('name')}-{None}
    require(len(names|specs)<=1 or (names|specs)<=set(hardware.get('aliases',[])+[hardware.get('name')]),'conflicting deployment SKUs')
    cards={x['ranks'] for x in caps}|{hardware.get('cards'),hw.get('cards')}
    cards.discard(None);require(len(cards)<=1,'mixed device counts')
    identity=opt.get('model') or fields.get('model_type')
    framework=opt.get('framework')
    if not framework and len(facts['framework_candidates'])==1:framework=facts['framework_candidates'][0]
    return dict(model=identity,structures=structural,components=native,framework=framework,hardware={**hardware,**hw,'cards':next(iter(cards),None),'name':next(iter(names or specs),None)},source_index=facts,captures=caps,
        requested_paths=opt.get('required_paths',[]),limits=['源码中的条件分支需要运行记录确认。']+([] if identity else ['模型身份待确认。']))
def probe():
    data={'host':platform.system(),'machine':platform.machine(),'cpus':os.cpu_count(),'python':platform.python_version()}
    import importlib.metadata as meta
    data['packages']={}
    for p in ('torch','torch-npu','vllm','vllm-ascend','sglang','transformers','mindspore'):
        try:data['packages'][p]=meta.version(p)
        except meta.PackageNotFoundError:pass
    for exe,args in [('npu-smi',['info']),('lscpu',[]),('numactl',['--hardware'])]:
        if shutil.which(exe):
            try:
                r=subprocess.run([exe,*args],capture_output=True,text=True,timeout=12)
                data[exe.replace('-','_')]=dict(output=r.stdout[:32000],code=r.returncode)
            except (OSError,subprocess.TimeoutExpired):data[exe]='unavailable'
    return data
