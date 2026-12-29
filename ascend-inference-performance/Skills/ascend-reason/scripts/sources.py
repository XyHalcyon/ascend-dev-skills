import depth
import argparse,csv,tarfile,fnmatch,io,ast
from core import *
def stream(path,accept,reject):
    def eligible(k):
        return any(fnmatch.fnmatchcase(k,x) for x in accept) and not any(fnmatch.fnmatchcase(k,x) for x in reject)
    if path.is_dir():
        for p in sorted(path.rglob('*')):
            if p.is_file() and eligible(k:=str(p.relative_to(path))):
                guard(p.stat().st_size<=64*2**20,'oversized '+k)
                yield k,checkpath(p,path).read_bytes()
    elif tarfile.is_tarfile(path):
        with tarfile.open(path,'r:*') as pack:
            for m in pack:
                k=m.name.removeprefix('./')
                if not m.isfile() or not eligible(k):continue
                guard(m.size<=64*2**20 and '..' not in Path(k).parts and not k.startswith('/'),'invalid member')
                yield k,pack.extractfile(m).read()
    else:
        guard(eligible(path.name),'select input explicitly')
        yield path.name,path.read_bytes()
def decode(k,x):
    s=x.decode('utf-8-sig')
    if k.endswith('.jsonl'):return [json.loads(a) for a in s.splitlines() if a.strip()]
    if k.endswith('.json'):
        o=json.loads(s);return o if isinstance(o,list) else [o]
    if k.endswith('.csv'):return list(csv.DictReader(io.StringIO(s)))
    return [dict(text=a) for a in s.splitlines() if a.strip()]
def openrows(args):
    rows={};refs={}
    for k,x in sorted(stream(args.input,args.pick,args.skip)):
        guard(k not in rows,'duplicate name')
        rows[k]=decode(k,x)
        refs[k]=hashlib.sha256(x).hexdigest()
    guard(rows,'no matches');return rows,refs

UNITS={'ns':1e-9,'us':1e-6,'ms':1e-3,'s':1.0}
def stamp(t):
    if isinstance(t,str) and t.isdigit():return int(t)
    guard(type(t) in (int,float) and math.isfinite(t),'invalid timestamp')
    return t
def fields(p):
    p.add_argument('input',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--pick',action='append',required=True)
    p.add_argument('--skip',action='append',default=[])
    p.add_argument('--field',nargs=2,action='append',default=[],metavar=('ROLE','COLUMN'))
    p.add_argument('--unit',choices=UNITS,required=True)
def mapped(a,required,optional):
    fields=dict(a.field)
    guard(len(fields)==len(a.field) and not (set(fields)-set(required+optional)),'invalid/duplicate field')
    docs,hashes=openrows(a)
    def get(x,k):
        for bit in fields.get(k,k).split('/'):x=x[bit]
        return x
    records=[]
    for file,rows in docs.items():
        for j,x in enumerate(rows):
            try:
                r={k:get(x,k) for k in required+optional if k in required or k in fields or k in x}
                guard(all(r[k] not in (None,'') for k in required),'missing required value')
            except Exception as exc:raise ValueError(f'{file} record {j+1}: {exc}') from exc
            records.append(r)
    guard(records,'empty input')
    return records,hashes
def emit(a,result,hashes):
    result['query']={k:v for k,v in vars(a).items() if k not in ('input','out')}
    freeze(a.out,'observation',result,hashes)
def quantiles(seq):
    v=sorted(seq)
    return dict(**agg(v),p99=v[math.ceil(.99*len(v))-1])
