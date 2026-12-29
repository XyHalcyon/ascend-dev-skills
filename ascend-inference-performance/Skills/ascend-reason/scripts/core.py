"""Append-only outputs and verified observations. No implicit discovery of old runs."""
import hashlib, json, math, sys, re, statistics as st
from pathlib import Path
from collections import defaultdict,Counter
def guard(ok,msg):
    if not ok:raise ValueError(msg)
def digest(p):
    with Path(p).open('rb') as f:
        if hasattr(hashlib,'file_digest'):return hashlib.file_digest(f,'sha256').hexdigest()
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
        return h.hexdigest()
def encode(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
def read(p):return json.loads(Path(p).read_text())
def put(p,x):Path(p).write_text(encode(x)+'\n')
def freeze(out,kind,data,sources,*,quiet=False):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    import contract
    tag=contract.write(out,contract.envelope(kind,data,sources))
    if not quiet:print(out,tag)
def load(p,kind=None):
    import contract
    d,fp=contract.packet(p,kind)
    return d['data'],fp
def checkpath(file,root):
    guard(file.resolve().is_relative_to(Path(root).resolve()) and file.is_file(),'invalid input')
    return file
def bind(tab,key,val):
    guard(key not in tab,'repeated fact '+str(key))
    if val is not None:tab[key]=val
def agg(items):
    rows=list(items)
    guard(rows,'empty sample')
    v=sorted(rows)
    return dict(n=len(v),avg=st.fmean(v),median=st.median(v),p95=v[math.ceil(.95*len(v))-1],lo=v[0],hi=v[-1],sum=sum(v))
