"""Method dispatch is determined by evidence shape; methods never manufacture judgments."""
from core import *

METHODS={
 'inventory':(('discovery','parallel_strategy','inference_pipeline'),'Use observed identities and planned paths to check coverage. Static branches do not prove runtime execution.'),
 'client':(('client_records',),'Inspect client boundaries. Do not infer individual token intervals from stream chunks.'),
 'boundary':(('window','event_graph','schedule','stream_summary','cases','overall','local_paths'),'Declare the population, real clock edges, gaps, overlap and missing intervals.'),
 'heterogeneity':(('local_paths','event_graph','schedule','routing','signatures'),'Test workload and rank equivalence before averaging or replaying paths.'),
 'recurrence':(('iterations','cases','weighting'),'Recount observed branch sequences, transitions and work before extrapolating.'),
 'shared':(('schedule','binding','stream_summary','slo'),'Split queue, shared execution, delivery, output rate and goodput.'),
 'imbalance':(('routing','spread','loads','barriers'),'Compare unit cost and work at the last necessary predecessor.'),
 'synchrony':(('mesh','traffic','collectives','barriers','spread'),'Test group identity, clock skew, volume, overlap and other candidate causes.'),
 'ceiling':(('ranked','loads','weighted','shapes','resolution','roofline'),'Select dominant measured shapes. Review precision, bytes, replay controls and denominators.'),
 'pairing':(('identity','trial_screen','screen','cohorts','rows_by_work','local_difference'),'Inspect exclusion, confounding, opposite signs, repetitions and cold starts.'),
 'transfer':(('delta','scenario','trial_screen','binding','cases','overall','weighted'),'Close one request scope. Test critical transmission, overlap, costs and sign reversals.')
}
def plan(book):
    items={k:v for k,v in book.items() if isinstance(v,dict)}
    signals={key:[k for k,v in items.items() if key in v] for keys,_ in METHODS.values() for key in keys}
    applicable={m:dict(evidence={s:signals[s] for s in keys if signals[s]},check=text) for m,(keys,text) in METHODS.items() if any(signals[s] for s in keys)}
    sync=any(d.get('count',0)>1 for d in items.values() if 'window' in d)
    graph=bool(signals['window'] or signals['event_graph'] or signals['schedule'] or signals['local_paths'])
    devices=bool(signals['window'] or signals['event_graph'] or signals['routing'] or signals['local_paths'])
    role=any(len(d.get('local_paths',{}))>1 for d in items.values())
    axes=set()
    if graph or signals['stream_summary']:axes.add('framework')
    if devices:axes.add('operator')
    if sync or role or signals['mesh'] or signals['traffic']:axes.add('communication')
    if signals['cases'] or signals['trial_screen'] or signals['rows_by_work']:axes.add('experiment')
    combined=bool((devices and (signals['overall'] or signals['stream_summary'] or signals['cases'] or signals['trial_screen'])) or signals['binding'])
    blocks=[]
    if signals['schedule'] and signals['stream_summary'] and not signals['binding']:blocks.append('unlinked clocks or outputs: no request attribution')
    if combined and not (signals['binding'] or signals['cases']):blocks.append('no automatic service-to-device identity: analyze independently')
    return dict(methods=applicable,axes=sorted(axes),graph=graph,joint=combined,
                direct_budget_required=bool(signals['binding'] or (signals['window'] and signals['cases'])),
                warnings=blocks)
def guide(a):
    raw,key=load(a.book,'ledger')
    print(key)
    hardware={k:{key:v['resolution'].get(key) for key in ('identity','status','selected_precision','analysis_capabilities','roofline_basis','performance_conflicts')} for k,v in raw['records'].items() if isinstance(v,dict) and v.get('resolution',{}).get('category')=='hardware'}
    print(json.dumps(dict(plan(raw['records']),hardware=hardware,relationships=raw.get('relationships',{}),context_check=raw.get('context_check',{})),ensure_ascii=False,indent=2))
def enforce(plan,notes):
    axes={x['axis'] for x in notes['hypotheses'].values()}
    guard(not (set(plan['axes'])-axes),'missing judgment '+str(sorted(set(plan['axes'])-axes)))
    guard(not plan['graph'] or notes['execution_graph'],'missing execution graph')
    if plan['joint']:
        guard(notes['performance_model'] or (not plan['direct_budget_required'] and notes['unavailable'].get('budget')),'missing time budget or explicit unjoinable scopes')
    for k,d in notes['impact'].items():
        r=d['result']
        guard(r['base']>0 and r['net']<=r['base']+1e-7 and math.isfinite(r['share']),'invalid net transfer')
        guard(r['mode']!='transfer' or r['occurrences']>=1,'observed difference needs at least one effective event')
def audit(book,notes):
    results={};bands=notes['sensitivity']
    for k,v in notes['impact'].items():
        z=v['result'];scope=v['formula'].split('~')[2]
        low=[x['result'] for x in bands.values() if x['origin']==k]
        # Ideal transmission is only one endpoint. Include zero without imposing probabilities.
        results[k]=dict(baseline=scope,mechanism=z['mode'],conditional=True,full_pass_no_cost=z['pass_through']==1 and z['extra_seconds']==0,
          zero_pass_s=-z['extra_seconds'],one_pass_s=z['local']-z['extra_seconds'],break_even=z['break_even'],
          supported_inputs=v['refs'],stress_tests=len(low),reversal_in_band=any(t['min_s']<0<t['max_s'] for t in low),
          interpretation='unit elasticity' if z['mode']=='slope' else 'ideal ceiling' if z['mode']=='ceiling' else 'conditional projection')
    denominators={}
    for x in notes['performance_model']:
        roots=sorted(set(y.split('/')[0] for y in x['refs']))
        parts=sorted(set(y.split('/')[0] for p in x['parts'].values() for y in p['refs']))
        denominators[x['name']]=dict(total_sources=roots,part_sources=parts,scope_review=roots!=parts,closed=True)
    return dict(methods=plan(book),budgets=denominators,projections=results,
      note='Identity, cause, representativeness, proposed intervention and the critical path need independent review.')
