import math
from profile_data import check
def val(x,zero=False):
    y=float(x)
    check(math.isfinite(y) and (y>=0 if zero else y>0),f'invalid measurement {x}')
    return y

def ratio(a,b): return 1-b/a
