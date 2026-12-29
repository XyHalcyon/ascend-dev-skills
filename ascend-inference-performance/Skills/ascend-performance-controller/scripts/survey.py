"""Environment-only, read from deployment configuration and saved management data."""
from __main__ import ROOT,TOOLS,sys,Path,os,subprocess,packet,need,write,js,event,sha
import importlib.util
def register(sub):
    sub.add_parser('doctor')
    p=sub.add_parser('survey')
    p.add_argument('job',type=Path)
    for arg in ('model-dir','mapping','start-script','kb'):
        p.add_argument('--'+arg,type=Path,required=True)
    p.add_argument('--precision',required=True)
    p.add_argument('--framework',action='append',required=True)
    p.add_argument('--platform-dir',type=Path)
def doctor():
    modules={k:importlib.util.find_spec(k) is not None for k in ('requests','yaml','openpyxl','PIL','docx','lxml')}
    fonts=[os.getenv('ASCEND_FONT') or '', '/System/Library/Fonts/STHeiti Light.ttc','/System/Library/Fonts/PingFang.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc']
    print(js(dict(python=sys.version.split()[0],tools={k:(ROOT/v/'scripts/run.py').is_file() for k,v in TOOLS.items()},
        import_specs=modules,font_candidate=next((f for f in fonts if f and Path(f).is_file()),None),
        scope='static offline preflight only, no runtime import or device probe')))
def run(a):
    folder=a.job;cfg=a.start_script.resolve(strict=True)
    live=getattr(a,'live',False)
    table=folder/'mapping.txt' if live else a.mapping.resolve(strict=True)
    if live:
        import device_access
        raw=device_access.mapping()
        folder.mkdir(parents=True,exist_ok=False)
        table.write_text(raw)
    need(cfg.is_file() and table.is_file(),'expected saved launch script and management mapping')
    for p in (a.kb,a.model_dir,*[Path(x.partition('=')[2]) for x in a.framework]):
        need(not folder.is_relative_to(p.resolve(strict=True)),'separate evidence directory')
    if not live:folder.mkdir(parents=True,exist_ok=False)
    root=folder/'inputs';root.mkdir()
    def invoke(tool,command,*args):
        need((tool,command) in {('S1','discover'),('S1','snapshot'),('S9','resolve'),('S9','verify'),('S9','attest')},'operation unavailable')
        event(folder,'START',tool=tool,command=command)
        r=subprocess.run([sys.executable,'-IB',str(ROOT/TOOLS[tool]/'scripts/run.py'),command,*map(str,args)],
            env=None if live and command=='discover' else dict(os.environ,ASCEND_RT_VISIBLE_DEVICES='',ASCEND_VISIBLE_DEVICES='none'),capture_output=True,text=True)
        need(r.returncode==0,r.stderr[-1000:] or 'command failed');event(folder,'COMPLETE',tool=tool,command=command)
    kb=a.kb.resolve(strict=True);inventory=root/'inventory'
    before=(sha(table),sha(cfg));invoke('S9','verify',kb)
    runtime=getattr(a,'shared_runtime',folder/'runtime')
    mode='reuse' if (runtime/'task.db').is_file() else 'standard'
    invoke('S1','discover','--mode',mode,'--model-dir',a.model_dir.resolve(),'--start-script',cfg,
        *(['--probe'] if live else ['--mapping',table]),'--knowledge-dir',kb,'--precision',a.precision,'--runtime-dir',runtime,'--output',inventory,
        *[s for f in a.framework for s in ('--framework',f)],*(['--platform-dir',a.platform_dir] if a.platform_dir else []))
    invoke('S1','snapshot',inventory,folder/'identity')
    data=packet(inventory)['data'];matched=[];unknown=[]
    for cat,items in [('models',[data['model']]),('hardware',data['hardware'])]:
        for i,x in enumerate(items):
            name=x.get('name')
            if not name or x.get('status')!='full' or len(items)!=1:
                unknown.append([cat,name,x.get('status')]);continue
            dst=root/(cat+str(i))
            invoke('S9','resolve',kb,'--name',name,'--category',cat,'--out',dst,
                *(['--precision',a.precision,'--mapping',table] if cat=='hardware' else []))
            invoke('S9','attest',kb,dst,folder/('checked-'+dst.name),'--inventory',inventory)
            matched.append([cat,name])
    need(before==(sha(table),sha(cfg)),'launch or mapping changed during discovery')
    report=dict(matched=matched,unconfirmed=unknown,capability='management_probe' if live else 'static_only',runtime_executed=False,
        inventory=sha(inventory/'data.json'),launch=before[1],mapping=before[0])
    write(folder/'survey.json',report);print(js(report))
