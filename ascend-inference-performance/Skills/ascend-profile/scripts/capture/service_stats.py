import statistics as st,math
from collections import defaultdict
from numeric import val,ratio,check
def service(rows,versions):
    records=defaultdict(dict)
    for row in rows:
        v=row['version']
        check(v in versions,'unexpected version')
        key=(row['scenario'],row['case'],row['workload'],row.get('replicate',''))
        check(v not in records[key],f'duplicate {key}, include replicate number')
        records[key][v]=dict(**{k:row[k] for k in ('basic_s','challenge_s','source','source_row','sheet') if k in row},seconds=val(row['seconds']),memory_mb=val(row['memory_mb'],True) if row.get('memory_mb') else None)
    check(len(versions)>0 and len(set(versions))==len(versions),'unique versions required')
    groups=defaultdict(list)
    cases=[]
    for (name,case,work,rep),r in records.items():
        check(set(r)==set(versions),f'unpaired request {name}/{case}/{work}')
        groups[name].append(r)
        cases.append(dict(scenario=name,case=case+('#'+rep if rep else ''),workload=work,values=r))
    def agg(rs):
        def one(v):
            secs=[r[v]['seconds'] for r in rs]
            mem=[r[v]['memory_mb'] for r in rs]
            return dict(quantiles={str(a):sorted(secs)[math.ceil(len(secs)*a)-1] for a in (.5,.9,.95,.99) if len(secs)>=round(1/(1-a))},
                        targets={k:sum(r[v]['seconds']<=float(r[v][k]) for r in rs) for k in ('basic_s','challenge_s') if all(k in r[v] for r in rs)},
                        mean_s=st.mean(secs),total_s=sum(secs),median_s=st.median(secs),
                        mean_mb=st.mean(mem) if None not in mem else None)
        by={v:one(v) for v in versions}
        out=dict(n=len(rs),by=by)
        out['vs_baseline']={v:ratio(by[versions[0]]['total_s'],by[v]['total_s']) for v in versions[1:]}
        if len(versions)==2:
            a,b=versions
            out.update(drop=ratio(by[a]['total_s'],by[b]['total_s']),wins=sum(r[b]['seconds']<r[a]['seconds'] for r in rs))
        return out
    return dict(versions=versions,cases=cases,groups={k:agg(rs) for k,rs in groups.items()},overall=agg(list(records.values())) if records else None)
