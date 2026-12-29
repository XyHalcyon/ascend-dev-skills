"""Controlled device event experiments on observed dense 2-D geometries."""
from core import *
from roofcalc import dimensions,workload
import subprocess,os

def propose(book,trace,op,top):
    ledger,fp=load(book,'ledger')
    guard(1<=top<=8 and ledger['inputs'][trace]['kind']=='device','select a device trace and 1-8 groups')
    selected=[];skips=[]
    for r in sorted(ledger['records'][trace]['shapes'][op],key=lambda x:-x['ms_per_card']):
        try:
            precision,work,size=workload(r,'gemm')
            guard(precision in ('FP16','BF16','FP32'),'unsupported input')
            (m,k),(u,v)=dimensions(r['shape'])
            n=dimensions(r['outputs'][0]['shape'])[0][1]
            guard(k!=n and m*n*k>0,'orientation ambiguous')
            guard(all(str(t).strip().upper() in ('ND','FORMAT_ND') for t in r['layout'].split(';')),'physical layout unsupported')
            selected.append(dict(m=m,k=k,n=n,precision=precision,bytes=size,flops=work,source_shape=r['shape'],
                observed_ms=r['avg_ms'],calls=r['calls'],orientation='NK' if u==n else 'KN'))
            if len(selected)>=top:break
        except (ValueError,IndexError,KeyError,TypeError) as exc:skips.append(str(exc))
    guard(selected,'no eligible 2-D shapes '+str(skips[:3]))
    return dict(source=fp,trace=trace,operator=op,groups=selected,skips=skips,program=digest(__file__),
        scope='synthetic tensors, device event time, not verified kernel replay or service savings',
        variants=['transpose_view','contiguous'],copy='weight_transpose_into_preallocated',copy_scope='read original N x K weight and materialize K x N, allocation excluded',
        warmups=4,paired_iterations=12,seed=42)

def run(a):
    plan=propose(a.book,a.trace,a.operator,a.top)
    key=hashlib.sha256(encode(plan).encode()).hexdigest()
    if not a.approve:print(encode(dict(plan_id=key,plan=plan)));return
    guard(a.approve==key and a.confirmation and a.out and not Path(a.out).exists(),'new destination, authorization and exact plan required')
    smi=subprocess.check_output(['npu-smi','info'],text=True,timeout=20)
    ids=set(re.findall(r'^\|\s*(\d+)\s+\S+\s*\|\s*OK\s',smi,re.M))
    free=set(re.findall(r'No running processes found in NPU\s+(\d+)',smi))
    guard(ids and ids==free and 'Process id' in smi and not re.search(r'^\|\s*\d+\s+\d+\s*\|\s*\d+',smi,re.M),'NPU occupancy unknown or busy')
    import torch,torch_npu
    dev=torch.device('npu:0')
    torch.npu.set_device(dev)
    torch.manual_seed(plan['seed'])
    def timed(fn):
        start=torch.npu.Event(enable_timing=True);end=torch.npu.Event(enable_timing=True)
        start.record();fn();end.record();end.synchronize()
        value=float(start.elapsed_time(end))
        guard(math.isfinite(value) and value>0,'invalid elapsed time')
        return value
    def one(g):
        m,n,k=g['m'],g['n'],g['k']
        dt={'BF16':torch.bfloat16,'FP16':torch.float16,'FP32':torch.float32}[g['precision']]
        guard(6*g['bytes']<torch.npu.mem_get_info()[0],'insufficient free memory')
        x=torch.randn(m,k,dtype=dt,device=dev)
        w=torch.randn(n,k,dtype=dt,device=dev)
        wc=w.t().contiguous()
        y=torch.empty(m,n,dtype=dt,device=dev);z=torch.empty_like(y)
        buf=torch.empty_like(wc)
        jobs=dict(transpose_view=lambda:torch.mm(x,w.t(),out=y),contiguous=lambda:torch.mm(x,wc,out=z),copy=lambda:buf.copy_(w.t()))
        for _ in range(plan['warmups']):
            for fn in jobs.values():fn()
        torch.npu.synchronize()
        timings={k:[] for k in jobs}
        for i in range(plan['paired_iterations']):
            for name in list(jobs)[::(-1 if i%2 else 1)]:timings[name].append(timed(jobs[name]))
        guard(torch.equal(wc,buf),'weight materialization mismatch')
        valid=bool(torch.isfinite(y).all() and torch.isfinite(z).all() and torch.allclose(y,z,atol=.02,rtol=.02))
        guard(valid,'layout changed outputs')
        return [dict(**g,variant=name,check=valid if name!='copy' else True,device_ms=st.median(t),
            sample_count=len(t),raw_ms=t,scope=plan['scope'],**(dict(logical_GBs=2*w.numel()*w.element_size()/st.median(t)/1e6)
            if name=='copy' else dict(effective_T=g['flops']/st.median(t)/1e9))) for name,t in timings.items()]
    with torch.inference_mode():
        result=[r for g in plan['groups'] for r in one(g)]
    freeze(a.out,'trial',dict(rows={'events':result},query=plan,approval=key,confirmation=a.confirmation,
          environment=dict(torch=str(torch.__version__),torch_npu=str(torch_npu.__version__),device=torch.npu.get_device_name(0))),
          dict(ledger=plan['source'],program=plan['program']))

def parser(sp):
    p=sp.add_parser('replay',help='propose or run controlled matrix layout and copy experiments')
    p.add_argument('book');p.add_argument('trace');p.add_argument('operator')
    p.add_argument('--top',type=int,default=2)
    p.add_argument('--out');p.add_argument('--approve');p.add_argument('--confirmation')
