"""Stage database captures as signed-by-digest, movable observations. No runtime imports."""
from __main__ import Path,os,sys,key,sha,read,write,event,name,need,packet,files,lock,TOOLS,ROOT,subprocess,snapshot
import tempfile,zipfile,shutil,json,uuid
def register(sub):
    p=sub.add_parser('prepare')
    p.add_argument('job',type=Path)
    for x in ['capture','sidecar','table','packet','require','geometry']:
        p.add_argument('--'+x,nargs=2,action='append',default=[],metavar=('ALIAS','VALUE'))
    p.add_argument('--expect',type=int);p.add_argument('--jobs',type=int,default=1)
    p=sub.add_parser('pack');p.add_argument('job',type=Path);p.add_argument('file',type=Path)
    p=sub.add_parser('unpack');p.add_argument('job',type=Path);p.add_argument('file',type=Path)
def inputs(a):
    src={};sides={}
    for role in ['capture','table','packet','sidecar']:
        for alias,val in getattr(a,role):
            k=name(alias);p=Path(val).resolve(strict=True)
            need(p!=a.job and p not in a.job.parents and a.job not in p.parents,'separate working directory')
            if role=='sidecar':
                need(k not in sides and p.is_dir(),'bad sidecar');sides[k]=p;continue
            need(k not in src,'duplicate alias')
            src[k]=(role,p)
    captures={k for k,(role,p) in src.items() if role=='capture'}
    need(src and set(sides)<=captures and all(k in captures for k,v in a.require),'invalid or empty input selection')
    aliases=dict(a.geometry)
    need(len(aliases)==len(a.geometry) and set(aliases)<=captures,'unknown or repeated geometry key')
    names={name(aliases.get(k,'device-'+k)) for k in captures}
    need(len(names)==len(captures) and not names.intersection(src),'generated alias conflict')
    return src,sides
def inventory(p):
    relevant={'.db','.sqlite','.sqlite3'}
    rows={}
    for f in sorted(p.rglob('*')):
        if f.is_symlink():raise ValueError('linked capture entry')
        if f.suffix.lower() in relevant or f.name in ('steps.json','intervals.json','communication.json'):
            if f.is_file():rows[str(f.relative_to(p))]=sha(f)
    need(rows,'empty database source')
    return rows
def stage(a):
    src,sides=inputs(a);j=a.job
    need(a.jobs>0 and (a.expect is None or a.expect>0),'invalid worker/rank count')
    s3=ROOT/TOOLS['S3'];script=s3/'scripts/run.py'
    cfg=dict(sources={k:[t,str(p)] for k,(t,p) in src.items()},sidecars={k:str(p) for k,p in sides.items()},
             workers=a.jobs,expect=a.expect,required=a.require,geometry=a.geometry,controller=snapshot(Path(__file__).parent),
             profile=snapshot(s3) if a.capture else None)
    if not j.exists():
        j.mkdir(parents=True);write(j/'plan.json',cfg)
    with lock(j):
        need(read(j/'plan.json')==cfg,'different inputs or software: use a new staging directory')
        out=j/'inputs';out.mkdir(exist_ok=True)
        state=read(j/'stage.json') if (j/'stage.json').exists() else {'steps':{},'sources':{}}
        state['ready']=False;write(j/'stage.json',state)
        def step(label,dst,fn):
            prior=state['steps'].get(label)
            if prior and dst.exists() and snapshot(dst)==prior:
                print('REUSE',label,flush=True);return
            if dst.exists():dst.rename(j/(label+'-old-'+uuid.uuid4().hex))
            loc=j/('temp-'+uuid.uuid4().hex)
            print('START',label,flush=True);event(j,'START',stage=label)
            fn(loc)
            if loc.is_dir():packet(loc)
            dst.parent.mkdir(exist_ok=True);loc.rename(dst)
            state['steps'][label]=snapshot(dst);write(j/'stage.json',state);event(j,'COMPLETE',stage=label)
        def cli(cmd,*args):
            need(cmd in ('extract-depth','measure','coverage','link'),'unsupported entry')
            subprocess.run([sys.executable,'-IB',str(script),cmd,*map(str,args)],check=True,env=dict(os.environ,ASCEND_RT_VISIBLE_DEVICES='',ASCEND_VISIBLE_DEVICES='none'))
        used=[]
        for k,(kind,p) in src.items():
            def fingerprint():
                if kind=='capture':return key([inventory(p),inventory(sides[k]) if k in sides else None])
                if kind=='packet':return key([sha(p/'data.json'),sha(p/'id')])
                return sha(p)
            before=fingerprint()
            need(state['sources'].setdefault(k,before)==before,'changed source '+k+'; start a new staging directory')
            write(j/'stage.json',state)
            if kind=='capture':
                extra=['--raw',sides[k]] if k in sides else []
                expect=['--expect',a.expect] if a.expect else []
                req=[t for label,v in a.require if label==k for t in ('--require',v)]
                step('trace-'+k,out/k,lambda t:cli('extract-depth',p,t,'--jobs',a.jobs,*extra,*expect))
                step('coverage-'+k,j/('coverage-'+k),lambda t:cli('coverage',out/k,t,*expect,*req))
                d=dict(a.geometry).get(k,'device-'+k)
                step('geometry-'+k,out/d,lambda t:cli('measure',sides.get(k,p),t,'--jobs',a.jobs,*expect))
                used+=['--use',k,out/k,'--use',d,out/d]
            elif kind=='packet':
                packet(p)
                def copy(t):
                    t.mkdir()
                    for f in ['data.json','id']:shutil.copyfile(p/f,t/f)
                step('packet-'+k,out/k,copy)
            else:
                need(p.suffix.lower() in ('.csv','.jsonl','.xlsx'),'unsupported sheet')
                step('table-'+k,out/(k+p.suffix),lambda t:shutil.copyfile(p,t))
            need(fingerprint()==before,'source changed while staging '+k)
        if used:
            step('link',j/'link',lambda t:cli('link',t,*used))
            need(not packet(j/'link')['data']['unmatched'],'unmatched captures')
        state.update(ready=True,outputs=files(out));write(j/'stage.json',state);print('READY',out)
def allowed(s):
    x=Path(s);need(not x.is_absolute() and str(x)==s and not any(c in s for c in ('\\',':')),'unsafe name')
    if len(x.parts)==1:
        name(x.stem);need(x.suffix.lower() in ('.csv','.xlsx','.jsonl'),'unexpected table')
    else:
        need(len(x.parts)==2 and x.name in ('data.json','id'),'unexpected file');name(x.parts[0])
def transfer(a):
    j=a.job
    if a.cmd=='prepare':return stage(a)
    if a.cmd=='pack':
        with lock(j):
            state=read(j/'stage.json');d=j/'inputs'
            need(state['ready'] and state['outputs']==files(d),'invalid stage')
            need(not a.file.resolve().is_relative_to(d),'output inside inputs')
            with zipfile.ZipFile(a.file,'x',zipfile.ZIP_DEFLATED) as z:
                z.writestr('index.json',json.dumps(dict(schema='handoff/1',outputs=state['outputs'],sources=state['sources'])))
                for k in state['outputs']:allowed(k);z.write(d/k,k)
        print(sha(a.file));return
    need(not j.exists(),'new destination required')
    with zipfile.ZipFile(a.file) as z, tempfile.TemporaryDirectory(dir=j.parent) as tmp:
        need(sum(i.file_size for i in z.infolist())<=2**31,'oversized handoff')
        m=json.loads(z.read('index.json'))
        need(m['schema']=='handoff/1' and m['outputs'] and sorted(z.namelist())==sorted(list(m['outputs'])+['index.json']),'invalid inventory')
        root=Path(tmp)/'inputs';root.mkdir()
        for k in m['outputs']:
            allowed(k);p=root/k;p.parent.mkdir(exist_ok=True)
            with z.open(k) as src,p.open('xb') as f:shutil.copyfileobj(src,f)
        need(files(root)==m['outputs'],'handoff content mismatch')
        for p in root.iterdir():
            if p.is_dir():packet(p)
        root.rename(j)
    print('VERIFIED',j,sha(a.file))
