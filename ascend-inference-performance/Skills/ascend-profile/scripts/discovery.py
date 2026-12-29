"""Find time landmarks without a dictionary of models, layer names or rank counts."""
from core import *
from contextlib import closing
from intervals import collect,connect,union,length
import bisect

def survey(a):
    from trace import files,tables
    fs=files(a.src)
    if a.every:
        guard(a.rank is None,'choose --every or --rank')
        from argparse import Namespace
        for rank in fs:survey(Namespace(**{**vars(a),'rank':rank,'every':False}))
        return
    rank=a.rank if a.rank is not None else min(fs)
    print('available ranks',list(fs),'sample',rank,'ms from device start')
    with closing(connect(fs[rank][0])) as c:
        t=tables(c)
        lo,hi=c.execute("select min(startNs),max(endNs) from OVERLAP_ANALYSIS").fetchone()
        ms=lambda x:round((x-lo)/1e6,3)
        print('window',ms(hi),'PMU', 'TASK_PMU_INFO' in t)
        machines=set()
        for db,*_ in fs.values():
            with closing(connect(db)) as other:
                if 'HOST_INFO' in tables(other):
                    machines.add(tuple(other.execute('select * from HOST_INFO')))
                else:machines.add(())
        print('shared host metadata',len(machines)==1 and () not in machines,'verify clocks before alignment')
        if 'PYTORCH_API' not in t:
            print('no host markers; measure window only');return
        if a.prefix_ms:
            from intervals import prefix_tasks
            print('pre-device host spans, seconds not included in device window. ms relative to device start')
            for r in prefix_tasks(c,lo-round(a.prefix_ms*1e6),lo,a.limit):
                print(round(r['start_ms']-a.prefix_ms,3),round(r['ms'],3),r['symbol'])
            return
        minimum=a.minimum_ms*1e6 if a.minimum_ms else (hi-lo)/max(1,a.resolution)
        # Filter by longest occurrence, then restore short occurrences of the same name.
        q="""WITH big AS (SELECT name FROM PYTORCH_API WHERE cast(startNs as integer)<? AND cast(endNs as integer)>? AND endNs-startNs>=? GROUP BY name)
        SELECT value,cast(startNs as integer),cast(endNs as integer) FROM PYTORCH_API a JOIN big b USING(name) JOIN STRING_IDS s ON a.name=s.id
        WHERE cast(startNs as integer)<? AND cast(endNs as integer)>? ORDER BY 2"""
        events=defaultdict(list)
        for k,l,r in c.execute(q,(hi,lo,minimum,hi,lo)):
            if k and r>l:events[k].append((l,r))
        singles=[];loops=[];overlaps=[]
        for k,seq in events.items():
            total=sum(r-l for l,r in seq); spans=union(seq)
            cov=length(spans,lo,hi)/(hi-lo)
            item=(cov,k)
            if len(seq)==1:singles.append(item)
            elif sum(r-l for l,r in spans)<total:overlaps.append(item)
            else:loops.append(item)
        for kind,items in [('single',singles),('repeat',loops),('nested or concurrent',overlaps)]:
            print(kind,'device coverage, occurrences, first start, last end, host min/max, symbol')
            shown=set()
            for cov,key in sorted(items,reverse=True):
                seq=events[key];sig=(len(seq),ms(seq[0][0]),ms(seq[-1][1]))
                if not a.find and (sig in shown or len(shown)>=a.limit):continue
                if a.find and a.find.casefold() not in key.casefold():continue
                shown.add(sig)
                v=[(r-l)/1e6 for l,r in seq]
                print(f'{cov:.1%}',*sig,round(min(v),3),round(max(v),3),key)
        if not a.cycle:return
        def select(term):
            hits=[k for k in events if k.endswith(term)]
            guard(len(hits)==1,f'expected a unique suffix for {term}, got {hits[:5]}. Lower --minimum-ms if needed')
            return events[hits[0]]
        seq=select(a.cycle[0])
        end=hi if a.cycle[1]=='end' else select(a.cycle[1])[0][0]
        bounds=[l for l,r in seq]+[end]
        guard(all(l<r for l,r in zip(bounds,bounds[1:])),'invalid order')
        print('starts ms',list(map(ms,bounds)),'host span ms',[round((r-l)/1e6,3) for l,r in seq])
        def bucket(seq):
            counts=[0]*(len(bounds)-1)
            for ts in seq:
                j=bisect.bisect_right(bounds,ts)-1
                if 0<=j<len(counts):counts[j]+=1
            return counts
        def features(pairs):
            signatures=defaultdict(list)
            for k,arr in pairs:
                cnt=tuple(bucket(arr))
                if any(cnt):signatures[cnt].append(k)
            for v in sorted(signatures,key=lambda x:(len(set(x))==1,-max(x),x))[:a.limit]:
                print(list(v),signatures[v][:3])
        print('host signatures (number of starts in each period)')
        features((k,[l for l,r in arr]) for k,arr in events.items())
        if 'COMMUNICATION_OP' in t:
            grouped=defaultdict(list)
            for r in collect(c,[]):grouped[(r['kind'],r['group'])].append(r['start'])
            print('collectives: kind group counts per interval, gcd and first/last offsets in first interval')
            for k,arr in sorted(grouped.items(),key=lambda p:-len(p[1])):
                cnt=bucket(arr);offset=[ms(l)-ms(bounds[0]) for l in arr if bounds[0]<=l<bounds[1]]
                print(*k,cnt,math.gcd(*cnt),[round(x,3) for x in offset[:1]+offset[-1:]])
        print('kernel signatures by total duration (start assignment)')
        times=Counter();by=defaultdict(list)
        for k,l,r in c.execute('select value,startNs,endNs from COMPUTE_TASK_INFO join TASK using(globalTaskId) join STRING_IDS on opType=id where startNs>=? and startNs<? and endNs>startNs',(bounds[0],end)):
            times[k]+=r-l;by[k].append(l)
        for k,v in times.most_common(a.limit):print(k,round(v/1e6,3),bucket(by[k]))

def parser(sp):
    p=sp.add_parser('discover');p.add_argument('src',type=Path);p.add_argument('--rank',type=int);p.add_argument('--every',action='store_true')
    p.add_argument('--prefix-ms',type=float);p.add_argument('--resolution',type=int,default=10000);p.add_argument('--minimum-ms',type=float)
    p.add_argument('--limit',type=int,default=25);p.add_argument('--cycle',nargs=2);p.add_argument('--find')
