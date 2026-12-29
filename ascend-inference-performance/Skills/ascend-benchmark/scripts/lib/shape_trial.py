"""Do not guess broadcast, sparse, fused or transposed shapes with ambiguous reductions."""
import re,math
from collections import Counter,defaultdict
def dimensions(inp,out):
    try:
        a,b=[[int(v) for v in f.split(',')] for f in inp.strip('" ').split(';')]
        m,n=map(int,out.strip('" ').split(','))
        if len(a)!=2 or len(b)!=2 or min(*a,*b,m,n)<=0:return
        pairs={k for k in a if sorted([m,k])==sorted(a) and sorted([k,n])==sorted(b)}
        if len(pairs)==1:return m,next(iter(pairs)),n
    except (ValueError,TypeError):pass

def account(counter,rank,row,duration):
    if not re.fullmatch('matmul(?:v[0-9]+)?|gemm',row['Type'],re.I):return
    dims=dimensions(row.get('Input Shapes',''),row.get('Output Shapes',''))
    if not dims:return
    dt=row.get('Input Data Types','').split(';')
    if len(dt)!=2 or dt[0]!=dt[1]:return
    key=(rank,row['Type'],dims,dt[0],row.get('Input Formats',''),row.get('Output Data Types',''))
    counter[key][0]+=1;counter[key][1]+=duration/1e6

def finish(counter,ranks):
    hist=defaultdict(list)
    for (rank,op,dims,dt,layout,output),v in counter.items():hist[op,dims,dt,layout,output].append((rank,*v))
    rows=[]
    for (op,dims,dt,layout,output),calls in hist.items():
        if set(v[0] for v in calls)!=set(ranks):continue
        count=sum(v[1] for v in calls);total=sum(v[2] for v in calls)
        if total<=0:continue
        m,k,n=dims
        rows.append(dict(op=op,dims=dims,dtype=dt,layout=layout,output=output,count=count,ms=total/count,card_ms=total/len(ranks),tflops=2*m*k*n*count/total/1e9,per_rank=sorted(calls)))
    return sorted(rows,key=lambda v:-v['card_ms'])[:6]
