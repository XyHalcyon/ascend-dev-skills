"""Offline dependency graph, using public skill CLIs only."""
from __main__ import name,packet,read,write,proposal,key,need,sha
from pathlib import Path
from collections import defaultdict

def uses(entries):return [x for a,p in entries.items() for x in ('--use',a,p)]
def pick(p):
    if p.is_file() and p.suffix.lower() in ('.csv','.xlsx','.jsonl'):return 'sheet'
    if not p.is_dir():return None
    if (p/'data.json').is_file() or (p/'id').is_file():
        x=packet(p);v=x['data'];k=x['kind']
        if k=='observation':
            for f,t in [('series','trace'),('resolution','knowledge'),('roofline','roof')]:
                if f in v:return t
        if k in ('inventory','device','service','trial'):return k
        raise ValueError('unknown packet '+k)
    if (p/'knowledge_match.json').is_file():return 'inventory'
    if any(p.rglob('*.db')) or any(p.rglob('*.sqlite*')):return 'raw'
def dispatch(flow):
    c=flow.c;s=flow.s;call=flow.call;agent=flow.agent
    enabled=lambda w:'all' in c['tasks'] or w in c['tasks'] or 'analysis' in c['tasks']
    pool=defaultdict(dict);scope={};hw={};exps={};environ=[];versions=set()
    inventories=[]
    for p in sorted(flow.inputs.iterdir()):
        try:
            typ=pick(p)
            if not typ:continue
            alias=name(p.stem if p.is_file() else p.name)
            need(not any(alias in d for d in pool.values()),'alias collision')
            pool[typ][alias]=p
        except (KeyError,ValueError,OSError,TypeError,AttributeError) as e:flow.issue(p.name,e)
    def add(k,p):
        if p:
            need(k not in scope or scope[k]==p,'duplicate input alias '+k)
            scope[k]=p
    if enabled('environment'):
        kb=Path(c['kb']) if c['kb'] else None
        registry=call('registry','S9','verify',[kb],False) if kb else None
        for k,p in pool['inventory'].items():
            out=call('env-'+k,'S1','snapshot',[p,'@OUT'])
            if out:
                add(k,out);info=packet(out)['data']['environment_summary']
                if packet(out)['data']['scope']=='inventory':inventories.extend(['--inventory',p])
                if info.get('pack',{}).get('id'):versions.add(info['pack']['id'])
                if isinstance(info.get('hardware'),dict):environ.extend(info['hardware'])
        for k,p in pool['knowledge'].items():
            v=packet(p)['data'];r=v['resolution'];cat=r['category']
            if kb:
                if not registry:continue
                q=call('resolve-'+k,'S9','attest',[kb,p,'@OUT',*inventories])
                if not q:continue
                now=packet(q)['data']
                if now.get('registry_id')!=v.get('registry_id') or now['resolution'].get('identity')!=r.get('identity'):
                    flow.issue(k,'registry conflict');continue
            if versions and versions!={v.get('registry_id')}:
                flow.issue(k,'mixed registry revision');continue
            add(k,p)
            if cat=='hardware':
                norm=lambda t:''.join(str(t).lower().split())
                if r.get('status')!='matched' or (environ and {norm(t) for t in environ}!={norm(r.get('identity'))}):
                    flow.issue(k,'hardware identity unresolved');continue
                hw[k]=p
        if len(hw)>1:
            flow.issue('hardware','separate execution environments before selecting a denominator');hw.clear()
    if enabled('benchmark'):
        exports={}
        for k,p in pool['sheet'].items():
            v=call('bench-'+k,'S2','analyze',[p,'@OUT','--measurement',k])
            if v:exports[k]=v
        for k,p in pool['service'].items():
            args=[p,'@OUT',*inventories]
            if len(exports)==1 and len(pool['service'])==1:args+=['--compare',next(iter(exports.values()))]
            audit=call('verify-'+k,'S2','reconcile-offline',args)
            if audit:add(k,p);add('reconcile-'+k,audit)
        if not pool['service']:
            for k,p in exports.items():add(k,p)
        elif len(exports)>1 or (exports and len(pool['service'])>1):flow.issue('benchmark','ambiguous workbook mapping, using packets only')
    if enabled('profile'):
        for k,p in pool['raw'].items():
            for cmd,kind in [('extract-depth','trace'),('measure','device')]:
                out=call(kind+'-'+k,'S3',cmd,[p,'@OUT','--jobs','1'])
                if out:pool[kind][kind+'-'+k]=out
        geo=pool['device'];tr=pool['trace']
        if tr or geo:
            link=call('lineage','S3','link',['@OUT']+uses({**tr,**geo}))
            if link:
                add('lineage',link)
                record=packet(link)['data']
                if geo and tr and record['unmatched']:
                    flow.issue('lineage','unmatched sources; geometry excluded from combined claims')
                    geo={k:p for k,p in geo.items() if k in record['links'].values()}
            else:geo={}
        if tr:
            for k,p in tr.items():
                covered=call('coverage-'+k,'S3','coverage',[p,'@OUT'])
                if not covered:continue
                add('coverage-'+k,covered)
                if call('index-'+k,'S3','depth-index',['@OUT','--use',k,p]):add(k,p)
        if enabled('analysis') and geo:
            book=call('ledger','S4','pool',['@OUT']+uses({**geo,**hw}))
            if book:
                opts=call('candidates','S4','semantics',[book,'@OUT'])
                if opts and hw:
                    decision=agent/'operations.json'
                    if not decision.exists():
                        flow.todo('Read candidates/data.json, write agent/operations.json with candidate digest and semantic selections');return
                    z=read(decision);need(z['candidates']==sha(opts/'data.json'),'stale operator selection')
                    options=packet(opts)['data']['options'];args=[book,'@OUT','--hardware',next(iter(hw)),'--top',str(z.get('top',3))]
                    need(isinstance(z.get('reason'),str) and z['reason'].strip(),'explain operator semantics')
                    if c['rated_only']:args+=['--rated-only']
                    for t,op,mode in z['select']:
                        need(any(i['trace']==t and i['op']==op and mode in i['modes'] for i in options),'selection outside candidates')
                        args+=['--'+mode,t,op]
                    if z['select']:add('roof',call('roof','S4','roofline',args))
                elif not hw:flow.todo('No compatible hardware record; report device metrics only') if not tr else None
    if not enabled('analysis'):
        if not flow.results:flow.issue('scope','no compatible inputs for requested task')
        return
    if not pool['device'] and not pool['raw']:
        for k,p in pool['roof'].items():add(k,p)
    for k,p in pool['trial'].items():
        exps[k]=p
        if 'events' in packet(p)['data'].get('rows',{}):add(k,p)
    if not scope:
        flow.todo('Supply supported observations, or propose a separately authorized acquisition');return
    if not any(pool.get(k) for k in ('trace','service','trial','sheet','roof','raw','device')):
        flow.todo('Environment only. Propose benchmark and profiling separately or supply observations.');return
    # An approved supplement belongs to the audit. Changing the baseline would invalidate its design.
    more=agent/'trials'
    if more.exists():
        for p in sorted(more.iterdir()):
            need(p.is_dir() and packet(p)['kind']=='trial' and p.name not in exps,'bad supplement packet')
            exps[name(p.name)]=p
    b=call('book','S4','space',['@OUT']+uses(scope))
    if not b:return
    facts=packet(b)['data']['facts']
    if not any(set(v)&{'service_s','sequence','ideal_gap_ms','variants'} for v in facts.values()):
        flow.todo('No usable timing data. Supply service, timeline, operator or experiment observations.');return
    gaps=None
    if any(set(v)&{'label','service_s','ideal_gap_ms','collective','dispatch_ms','top'} for v in facts.values()):
        gaps=call('gaps','S4','gaps',[b,'@OUT'])
    feedback=None
    design=agent/'design.json';judgment=agent/'judgment.json'
    need(not (design.exists() and (agent/'skip.json').exists()),'choose either design.json or skip.json')
    need(not judgment.exists() or design.exists(),'judgment without design')
    if design.exists() and not gaps:flow.issue('design','no compatible gaps for experiment')
    if gaps and design.exists():
        plan=call('plan','S5','trial-plan',[gaps,design,'@OUT'])
        if plan:
            audit=call('audit','S5','trial-audit',[plan,'@OUT']+[v for p in exps.values() for v in ['--trial',p]])
            if audit:
                for k,v in packet(audit)['data']['results'].items():
                    if v['status']=='pending' and v['design']['mode']=='propose':
                        flow.active_gates.add('trial-'+name(k))
                        proposal(flow.job,s,'trial-'+name(k),'experiment',dict(digest=sha(plan/'data.json'),design_sha=sha(design),design=v['design']))
                args=[b,audit,'@OUT']
                if judgment.exists():args+=['--judgment',judgment]
                else:flow.todo('Review audit; supply agent/judgment.json for final assessment')
                feedback=call('assessment','S4','reassess',args)
    elif gaps and exps and not (agent/'skip.json').exists():
        flow.todo('Supply agent/design.json to review trials, or skip.json with evidence-based reason')
    if (agent/'skip.json').exists():need(read(agent/'skip.json')['reason'].strip(),'empty skip justification')
    args=[b,'@OUT']
    if feedback:args+=['--feedback',feedback]
    if (agent/'model.json').exists():args+=['--model',agent/'model.json']
    dossier=call('dossier','S4','synthesis',args)
    if dossier:
        if design.exists() and (not feedback or not judgment.exists()):return
        if exps and gaps and not design.exists() and not (agent/'skip.json').exists():return
        review=agent/'review.json'
        if review.exists():
            report=call('report','S4','synthesis',args+['--review',review]+(['--markdown'] if c.get('markdown') else []))
            if report:call('verify','S4','synthesis-check',[report],False)
        else:flow.todo('Review dossier and write agent/review.json. Do not reuse an old review.')
