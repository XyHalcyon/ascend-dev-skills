"""Audit raw time coverage and per-rank execution paths without assuming a model."""
from core import *
def inspect(data,expect=None,required=()):
    rows=data['series']
    guard(rows and (not expect or len(rows)==expect),'rank count mismatch')
    ranks={};common=None;seqs=set();missing={};partial=[]
    for s in rows:
        r=s['rank'];seq=[];prev=None;tot=[0.,0.,0.]
        for part in s['parts']:
            a,b=part['bounds'];values=part['parts']
            guard(a<b and (prev is None or prev==a),'noncontiguous or overlapping rank windows')
            guard(len(values)==3 and all(math.isfinite(v) and v>=-1e-6 for v in values),'invalid component')
            guard(abs(sum(values)-(b-a)/1e6)<.005,'time is not conserved')
            prev=b;seq.append(part['label']);tot=[v+x for v,x in zip(tot,values)]
        guard(seq,'empty capture')
        ev=s.get('phases',{});seqs.add(tuple(seq))
        if ev.get('method') in ('window','inferred') or (ev.get('method')=='verified_capture' and not ev.get('confirmed')):partial.append(r)
        common=set(seq) if common is None else common.intersection(seq)
        bind(ranks,str(r),dict(counts=dict(Counter(seq)),segments=len(seq),verified_steps=s.get('checked'),method=ev.get('method'),confirmed=ev.get('confirmed'),components_ms=tot,total_ms=sum(tot)))
        diff=set(required)-set(seq)
        if diff:missing[str(r)]=sorted(diff)
    return dict(ranks=ranks,common_paths=sorted(common),sequence_groups=len(seqs),unconfirmed=partial,missing=missing,complete=not missing,scope='observed windows only')
def run(a):
    d,h=load(a.source,'observation');r=inspect(d,a.expect,a.require)
    freeze(a.out,'observation',{'coverage':r},dict(trace=h))
    guard(r['complete'],'requested paths absent on some ranks: '+encode(r['missing']))
def register(sp,cli):
    p=sp.add_parser('coverage');p.add_argument('source');p.add_argument('out')
    p.add_argument('--require',action='append',default=[]);p.add_argument('--expect',type=int)
    cli['coverage']=run
