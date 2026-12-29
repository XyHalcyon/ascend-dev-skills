from integrity import require
def verify_signatures(files,events,rules,shape_rows=None):
    """Recount literal kernel types inside the worker's exact interval, in ns."""
    import csv
    from profile_data import ns
    from collections import Counter
    import shape_trial
    from collections import defaultdict
    counters=defaultdict(lambda:[0,0.])
    for rank,path in files.items():
        targets=[e for e in events if e.get('rank')==rank and rules.get(e.get('path'),{}).get('counts')]
        for e in targets:
            require(isinstance(e.get('start_ns'),int) and e['start_ns']<e.get('end_ns',0),'worker must give captured path boundaries')
        with path.open(encoding='utf-8-sig') as f:
            rows=csv.DictReader(f);names=rows.fieldnames or []
            unit=next((u for u in ['us','ns','ms'] if f'Start Time({u})' in names and f'Duration({u})' in names),None)
            require(unit and 'Type' in names,'raw worker data missing columns')
            scale=dict(ns=1,us=1000,ms=1000000)[unit];n=0
            for r in rows:
                n+=1
                if not targets:continue
                a=ns(r[f'Start Time({unit})'],scale);b=a+ns(r[f'Duration({unit})'],scale)
                if shape_rows is not None:shape_trial.account(counters,rank,r,b-a)
                for e in targets:
                    if e['start_ns']<=a and b<=e['end_ns']:e.setdefault('_calls',Counter())[r['Type']]+=1
            require(n,'no worker kernels')
        for e in targets:e['counts']=dict(e.pop('_calls',{}))
    if shape_rows is not None:shape_rows.extend(shape_trial.finish(counters,files))
    return events
