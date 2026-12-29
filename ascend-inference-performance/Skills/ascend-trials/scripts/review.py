"""Checked agent notebook. No exec, eval, model lookup or invented report fallback."""
from core import *
import ast,operator,io,zipfile
def walk(node,trail):
    if not trail:return node
    x,*xs=trail
    x=x.replace('~1','/').replace('~0','~')
    if x=='*':return [walk(r,xs) for r in (node.values() if type(node)==dict else node)]
    return walk(node[int(x)] if type(node)==list else node[x],xs)
def find(node,key):
    return walk(node,key.split('/'))
def compare_groups(groups,depth):
    """Take the union of per-window leaders. A path label never excludes an operation."""
    guard(groups and depth>0,'empty comparison')
    chosen={}
    for g in groups:
        guard(g.get('op') and g['compute']>=0,'missing operator evidence')
        for name in sorted(g['op'],key=lambda k:(-g['op'][k],k))[:depth]:
            chosen[name]=None
    out=[]
    for g in groups:
        ops={k:g['op'].get(k,0.) for k in chosen}
        rest=g['compute']-sum(ops.values())
        out.append(dict(selected=ops,remainder=rest,observed=[k for k in chosen if k in g['op']],leading=list(chosen),concurrent=rest<0))
    return out
def show(a):
    d,fp=load(a.book,'ledger');print(fp)
    if a.leaders:
        rows=compare_groups([find(d['records'],k) for k in a.path],a.leaders)
        for k,v in zip(a.path,rows):print(k,encode(v)[:a.limit])
        return
    for k in a.path or ['']:
        v=find(d['records'],k) if k else d['records']
        if a.keys:v=list(v) if isinstance(v,dict) else len(v)
        print(k,encode(v)[:a.limit])
ops={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,ast.Gt:operator.gt,ast.GtE:operator.ge,ast.Lt:operator.lt,ast.LtE:operator.le,ast.Eq:operator.eq,ast.NotEq:operator.ne}
funcs={'min':min,'max':max,'mean':st.fmean,'sum':sum,'abs':abs,'len':len,'median':st.median,'ceil':math.ceil,'all':all,'any':any}
class Notebook:
    def __init__(self,book):
        self.book=book;self.record={};self.names={};self.claims={};self.refs=set()
    def val(self,key):
        root,*tail=key.split('/')
        if root in self.names:
            self.refs.update(self.record[root]['inputs']);return walk(self.names[root],tail)
        r=find(self.book,key);self.refs.add(key)
        return r
    def calc(self,source):
        args={}
        def token(m):
            k='v'+str(len(args));args[k]=self.val(m[1]);return k
        code=re.sub(r'\[([^\]]+)\]',token,source)
        def fold(n):
            if isinstance(n,ast.Name):
                if n.id in args:return args[n.id]
                return self.val(n.id)
            if isinstance(n,ast.Constant) and isinstance(n.value,(int,float,bool)):return n.value
            if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.USub):return -fold(n.operand)
            if isinstance(n,ast.BinOp) and type(n.op) in ops:
                a,b=fold(n.left),fold(n.right)
                guard(all(isinstance(y,(int,float)) for y in (a,b)),'numeric operands only')
                return ops[type(n.op)](a,b)
            if isinstance(n,ast.Compare) and len(n.ops)==1:return ops[type(n.ops[0])](fold(n.left),fold(n.comparators[0]))
            if isinstance(n,ast.BoolOp):return (all if isinstance(n.op,ast.And) else any)([fold(x) for x in n.values])
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and not n.keywords:
                vals=[fold(x) for x in n.args];f=n.func.id
                if f=='close':
                    import checks
                    return checks.close(*vals)
                if f=='num':
                    guard(len(vals)==1 and math.isfinite(float(vals[0])),'invalid number')
                    return float(vals[0])
                if f in ('abs','ceil','len'):return funcs[f](*vals)
                return funcs[f](vals[0] if len(vals)==1 and isinstance(vals[0],list) else vals)
            raise ValueError('disallowed arithmetic')
        out=fold(ast.parse(code,mode='eval').body)
        if isinstance(out,(int,float)):guard(math.isfinite(out),'nonfinite result')
        return out
    def define(self,key,formula):
        self.refs=set()
        guard(key.isidentifier() and key not in self.book,'name collision')
        value=self.calc(formula)
        guard(self.refs,'unbound constant')
        bind(self.names,key,value)
        self.record[key]=dict(expression=formula,inputs=sorted(self.refs))
    def claim(self,p):
        code,grade,test,logic,alternate,scope=p
        self.refs=set()
        guard(grade in ['measured','inference','scenario','open'] and self.calc(test) is True and any(not k.startswith('assumption/') for k in self.refs),'unsubstantiated '+code)
        guard(grade=='scenario' or all(not r.startswith('assumption/') for r in self.refs),'hypothetical premise')
        guard(all(x.strip() for x in [logic,alternate,scope]),'incomplete review')
        bind(self.claims,code,dict(grade=grade,guard=test,evidence=sorted(self.refs),reason=logic,alternative=alternate,limit=scope))
    def fmt(self,s):
        def sub(m):
            exp,_,spec=m.group(1).partition(':')
            v=self.calc(exp)
            guard(len(spec)<12 and all(int(x)<=64 for x in re.findall(r'\d+',spec)),'format')
            shown=format(v,spec)
            if type(v) is float and re.fullmatch(r'-0(?:\.0+)?%?',shown.strip()):
                shown=shown.replace('-','',1)
            return shown
        return re.sub(r'\{([^{}]+)\}',sub,s)
    def resolve(self,x):
        if isinstance(x,str):
            if x.startswith('@'):return self.val(x[1:])
            if x.startswith('='):return self.calc(x[1:])
            return self.fmt(x)
        if isinstance(x,list):return [self.resolve(a) for a in x]
        if isinstance(x,dict):return {k:self.resolve(v) for k,v in x.items()}
        return x
def assemble(book,lines):
    o=Notebook(book);draw=[];seen=set();assumptions={};covered={};pending=[];scope=[];context=None
    def observed():
        return any(not k.startswith('assumption/') for k in o.refs)
    panels={}
    for i,line in enumerate(lines,1):
        if not line.strip():continue
        try:
            cmd,_,rest=line.strip().partition(' ')
            if cmd=='computed':
                name,obj,paths=json.loads(rest)
                bind(o.names,name,obj);o.record[name]=dict(inputs=paths,expression='derived')
                continue
            if cmd=='let':
                k,v=rest.split(' ',1);o.define(k,v);continue
            if cmd=='panel':
                name,depth,*groups=rest.split()
                guard(name.isidentifier() and name not in book,'invalid panel')
                o.refs=set()
                data=compare_groups([o.val(k) for k in groups],int(depth))
                bind(o.names,name,data)
                o.record[name]=dict(expression=line,inputs=sorted(o.refs))
                panels[name]=data
                continue
            if cmd=='assume':
                k,v,base=rest.split(' ',2)
                guard(k.isidentifier() and k not in book and base.strip(),'scenario needs a source')
                bind(o.names,k,float(v));assumptions[k]=base;o.record[k]=dict(expression=v,inputs=['assumption/'+k]);continue
            if cmd=='claim':
                o.claim(rest.split('~'));continue
            if cmd=='cover':
                name,field,k,disposition=rest.split(' ',3)
                row=o.val(name+'/'+field+'/'+k)
                guard(disposition.strip(),'missing explanation')
                covered[name,field,int(k)]=(row['op'],disposition);continue
            if cmd=='use':
                scope=rest.split()
                guard(scope and all(k in o.claims for k in scope),'missing claim')
                seen.update(scope);continue
            if cmd=='check':
                guard(o.calc(rest) is True,'invariant failed');continue
            o.refs=set()
            if cmd=='proposal':
                title,what,qty,base,uncertainty,lim,criterion=rest.split('~')
                guard(scope and all(o.claims[k]['grade']=='scenario' for k in scope),'needs scenario')
                guard(o.calc(criterion) is True and o.refs,'invalid applicability')
                criterion_refs=set(o.refs);o.refs=set()
                x=o.calc(qty)
                guard(observed(),'saving must depend on observed data')
                saving_refs=set(o.refs);o.refs=set()
                b=o.calc(base)
                guard(observed() and not any(k.startswith('assumption/') for k in o.refs),'unmeasured baseline')
                o.refs.update(criterion_refs|saving_refs)
                guard(0<x<=b and uncertainty and lim,'invalid saving')
                guard(context in (None,base),'different denominators must be ranked separately');context=base
                cost,sep,risk=lim.partition('|')
                row=[title,what,f'{x:.2f} 秒（{x/b:.2%}）',uncertainty,lim]
                if sep:
                    guard(cost.strip() and risk.strip(),'incomplete feasibility')
                    row=[title,what,f'{x:.2f} 秒（{x/b:.2%}）\n'+uncertainty,cost,risk]
                guard(not pending or bool(pending[0][-1])==bool(sep),'mixed layouts')
                pending.append((x,row,scope,sorted(o.refs),sep));continue
            if cmd=='priorities':
                guard(pending,'no eligible proposal')
                items=sorted(pending,key=lambda t:-t[0])
                widths=[1.2,1.85,2.2,.68,1.55] if items[0][-1] else [1.25,2.05,1.23,1.65,1.55]
                draw.append(('table',dict(head=rest.split('~'),rows=[q[1] for q in items],width=widths),[k for q in items for k in q[2]],sorted(set(t for q in items for t in q[3]))))
                pending=[];context=None;continue
            if cmd in ['table','plot','grid']:
                r=o.resolve(json.loads(rest))
                if cmd=='plot' and r['type']=='ranking':
                    import association
                    r['caption']=association.rank_caption(r['args'][0],r.get('caption',''))
            elif cmd in ['title','h1','h2','h3','p','note','page']:r=o.fmt(rest)
            else:raise ValueError('unexpected command '+cmd)
            if cmd in ('p','table','grid','plot','note'):
                guard(scope,'bind a claim first')
                if any(k.startswith('assumption/') for k in o.refs):guard(any(o.claims[k]['grade']=='scenario' for k in scope),'missing scenario label')
            draw.append((cmd,r,scope,sorted(o.refs)))
        except Exception as err:raise ValueError(f'line {i}: {line[:96]} -> {err}') from err
    used={k for cmd,_,names,_ in draw if cmd in ('p','table','grid','plot','note') for k in names}
    guard(not pending and used==o.claims.keys() and seen,'unpublished claims')
    for n,t in book.items():
        if 'ranked' in t:
            f='weighted' if 'weighted' in t else 'ranked'
            guard((n,f,0) in covered,'account for leading hotspot in '+n)
    review=dict(assumptions=assumptions,claims=o.claims,expressions=o.record,coverage=[[list(k),v] for k,v in covered.items()])
    if panels:review['panels']=panels
    return draw,review
def prepare(book,raw,strict):
    from publish import compile_plan,audit
    lines,notes=compile_plan(book,raw,strict)
    draw,reasons=assemble(book,lines)
    return draw,reasons,audit(draw,notes,book)
def issue(a):
    book,fp=load(a.book,'ledger')
    raw=sys.stdin.read().splitlines()
    guard(raw and raw[0]=='evidence '+fp,'stale agent review, re-read the ledger')
    strict=a.act!='issue'
    draw,reasons,notes=prepare(book['records'],raw[1:],strict)
    guard(any(t[0]=='title' for t in draw),'title missing')
    if a.act=='lint':
        print(encode(notes['audit']))
        return
    from printout import render
    a.out.mkdir(parents=True,exist_ok=False)
    render(draw,a.out)
    if strict:
        (a.out/'analysis').mkdir()
        for k,v in notes.items():put(a.out/'analysis'/(k+'.json'),v)
    reasons.update(evidence=fp,blocks=draw)
    put(a.out/'review.json',reasons)
    (a.out/'decisions.txt').write_text('\n'.join(raw)+'\n')
    put(a.out/'manifest.json',{str(p.relative_to(a.out)):digest(p) for p in a.out.rglob('*') if p.is_file()})
    print(a.out,len(reasons['claims']),'claims')
def verify(a):
    book,fp=load(a.book,'ledger')
    d=a.out
    files=read(d/'manifest.json')
    guard({'decisions.txt','report.md','review.json','report.docx'}<=files.keys(),'missing manifest items')
    for k,v in files.items():guard(digest(checkpath(d/k,d))==v,'changed output')
    raw=(d/'decisions.txt').read_text().splitlines()
    guard(raw[0]=='evidence '+fp,'evidence mismatch')
    strict='analysis/audit.json' in files
    guard(not a.formal or strict,'formal verification requires publish')
    if strict:
        guard({str(p.relative_to(d)) for p in d.rglob('*') if p.is_file()}==set(files)|{'manifest.json'},'unmanifested files')
    draw,reasons,notes=prepare(book['records'],raw[1:],strict)
    if strict:
        for k,v in notes.items():guard(encode(v)==encode(read(d/'analysis'/(k+'.json'))),'audit drift')
    reasons.update(evidence=fp,blocks=draw)
    guard(encode(reasons)==encode(read(d/'review.json')),'review drift')
    with zipfile.ZipFile(d/'report.docx') as z:
        guard(z.testzip() is None,'invalid document')
        media={hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist() if k.startswith('word/media/')}
        guard(media=={digest(p) for p in d.glob('*.png')},'figure mismatch')
    print('verified',len(draw),len(media))
def parser(sp):
    s=sp.add_parser('show');s.add_argument('book');s.add_argument('path',nargs='*');s.add_argument('--keys',action='store_true');s.add_argument('--limit',type=int,default=900)
    s.add_argument('--leaders',type=int)
    s=sp.add_parser('lint');s.add_argument('book')
    for cmd in ('issue','publish','verify'):
        q=sp.add_parser(cmd);q.add_argument('book');q.add_argument('out',type=Path)
        if cmd=='verify':q.add_argument('--formal',action='store_true')
