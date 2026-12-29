"""Within-rank, within-iteration contrasts and clock-offset-robust group statistics."""
import bisect
from core import *

class Coincidence:
    def __init__(self,tasks):
        grouped=defaultdict(list)
        for t in tasks:grouped[t['kind']].append((t['start'],t['end']))
        self.index={}
        self.cells=defaultdict(lambda:[0,0.,0,0.,0.])
        for k,v in grouped.items():
            latest=None;start=[];stop=[]
            for l,h in sorted(v):
                if not stop or l>latest:start.append(l);stop.append(h)
                else:stop[-1]=max(stop[-1],h)
                latest=stop[-1]
            self.index[k]=(start,stop)
    def record(self,step,signature,x,y):
        for kind,(starts,stops) in self.index.items():
            ix=bisect.bisect_right(stops,x)
            active=0
            while ix<len(starts) and starts[ix]<y:
                active+=min(stops[ix],y)-max(starts[ix],x)
                ix+=1
            t=self.cells[step,signature,kind]
            off=2 if active else 0
            t[off]+=1;t[off+1]+=(y-x)/1e6;t[4]+=active/1e6
    def export(self):
        return [[i,list(key),family,*vals] for (i,key,family),vals in sorted(self.cells.items()) if vals[0] and vals[2]]

def summarize(rows):
    result=defaultdict(list)
    for r in rows:
        for step,obj in enumerate(r['steps']):
            for rec in obj.get('concurrent',[]):
                key,k,n0,t0,n1,t1,t=rec
                result[k,tuple(key)].append((n0,t0,n1,t1,t))
    out=[]
    for (k,key),samples in result.items():
        n0,t0,n1,t1,active=map(sum,zip(*samples))
        deltas=[v/b-u/a for a,u,b,v,o in samples]
        out.append(dict(family=k,op=key[0],signature=list(key),cells=len(samples),
          no_overlap_calls=n0,overlap_calls=n1,separate_ms=t0/n0,concurrent_ms=t1/n1,
          paired_mean_ms=st.fmean(deltas),paired_median_ms=st.median(deltas),paired_positive=sum(d>0 for d in deltas),
          concurrent_share=active/t1,matched_mass_ms=t0+t1))
    return sorted(out,key=lambda z:-z['matched_mass_ms'])

def offsets(data,maps):
    """Report observations, never a calibrated offset or a causal delay."""
    if len(data)<2 or not all(x.get('host_id_digest') for x in data) or len({x['host_id_digest'] for x in data})!=1:return
    grouped=defaultdict(list)
    for key in sorted(set.intersection(*(set(m) for m in maps))):
        if key[-1]!=len(data):continue
        rows=[m[key] for m in maps]
        i,k=rows[0][:2]
        if not all(t[:2]==(i,k) for t in rows):continue
        xs=[a for _,_,a,b in rows];ys=[b for _,_,a,b in rows]
        grouped[i,k].append(([x-min(xs) for x in xs],max(ys)-min(ys)))
    for (i,k),pairs in grouped.items():
        starts,ends=zip(*pairs)
        means=[st.fmean(seq) for seq in zip(*starts)]
        residuals=[[x-y for x,y in zip(a,means)] for a in starts]
        centered=st.fmean(max(z)-min(z) for z in residuals)/1e6
        for row in data:
            f=row['steps'][i]['families'][k]
            f.update(observed_start_range_ms=st.fmean(max(z) for z in starts)/1e6,
                observed_end_range_ms=st.fmean(ends)/1e6,centered_range_ms=centered,
                offset_samples=len(pairs),complete_coverage=int(len(pairs)==f['n'] and not f['clipped_calls']))


def rank_unit(panels):
    return 's' if max(row['ms'] for a,b,rows in panels for row in rows)>=1000 else 'ms'

def rank_caption(panels,text):
    unit=rank_unit(panels)
    guard(not re.search(r'分母|计算并集|并集时间|设备计算并集|设备总时',text),'ranking denominator is generated; omit denominator in supplied caption')
    guard(not re.search(r'(?<![0-9])(?:毫秒|秒|(?<![A-Za-z])(?:ms|s)(?![A-Za-z]))',text),'ranking caption: omit the time unit, generated from the plotted range')
    return text.rstrip('。')+'。图内时间单位为'+('秒' if unit=='s' else '毫秒')+'。'
