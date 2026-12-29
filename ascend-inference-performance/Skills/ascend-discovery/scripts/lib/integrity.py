import hashlib,json
from datetime import datetime,timezone
def encode(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
def digest(obj):return hashlib.sha256(encode(obj).encode()).hexdigest()
def utc():return datetime.now(timezone.utc).isoformat(timespec='microseconds')
def require(ok,msg):
    if not ok:raise ValueError(msg)

def merge(a,b):
    """Extend known facts without silently substituting existing values."""
    if isinstance(a,dict) and isinstance(b,dict):
        out=dict(a);conflict=False
        for k,v in b.items():
            if k not in out:out[k]=v
            else:
                out[k],diff=merge(out[k],v);conflict|=diff
        return out,conflict
    return b,a!=b

