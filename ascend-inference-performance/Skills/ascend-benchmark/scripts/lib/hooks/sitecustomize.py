"""Only active for a dedicated profiling service. Nothing written into the model package."""
import os,sys,importlib.machinery as machinery,contextlib,time,json,functools
from pathlib import Path
TRACE=os.getenv('VERIFY_CAPTURE')
MODEL=os.getenv('PERF_MODULE')
FUNC=os.getenv('PERF_FUNCTION')
PROF=os.getenv('PERF_PROFILER_MODULE')
class Observe(machinery.SourceFileLoader):
    def exec_module(self,module):
        super().exec_module(module)
        if module.__name__==MODEL:
            fn=getattr(module,FUNC)
            @functools.wraps(fn)
            def measured(*args,**kw):
                import torch
                rank=int(torch.distributed.get_rank() if torch.distributed.is_initialized() else torch.npu.current_device())
                marks=[]
                original=kw.get('step_profiler')
                @contextlib.contextmanager
                def mark(idx):
                    a=time.time_ns()
                    try:
                        with torch.profiler.record_function('verify_model_step_'+str(idx)), (original(idx) if original else contextlib.nullcontext()):
                            yield
                    finally:
                        marks.append([int(idx),a,time.time_ns()])
                kw['step_profiler']=mark
                val=fn(*args,**kw)
                with open(Path(TRACE)/f'path-{rank}.jsonl','a') as f:
                    f.write(json.dumps(dict(rank=rank,pid=os.getpid(),spans=marks))+'\n')
                return val
            setattr(module,FUNC,measured)
        if module.__name__==PROF:
            cls=getattr(module,os.environ['PERF_PROFILER_CLASS'])
            fn0=cls._create_profiler
            @functools.wraps(fn0)
            def create(self,*args,**kw):
                import torch_npu
                pr=torch_npu.profiler
                settings=json.loads(os.environ['PERF_MARKERS']).get('settings',{})
                metric=settings.get('metric','PipeUtilization')
                if metric not in ('PipeUtilization','AiCoreNone'):raise ValueError('invalid profiling counter')
                cfg=pr._ExperimentalConfig(export_type=[pr.ExportType.Text,pr.ExportType.Db],profiler_level=pr.ProfilerLevel.Level1,aic_metrics=getattr(pr.AiCMetrics,metric),data_simplification=True)
                self._profiler_kwargs.update(experimental_config=cfg,profile_memory=False,record_shapes=True,with_stack=False)
                return fn0(self,*args,**kw)
            cls._create_profiler=create
class Finder:
    @classmethod
    def find_spec(cls,fullname,path=None,target=None):
        if fullname not in (MODEL,PROF):return
        spec=machinery.PathFinder.find_spec(fullname,path)
        if spec and isinstance(spec.loader,machinery.SourceFileLoader):
            spec.loader=Observe(fullname,spec.origin)
            return spec
if TRACE:sys.meta_path.insert(0,Finder)
