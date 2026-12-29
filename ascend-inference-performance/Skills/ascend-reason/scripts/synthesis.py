"""Build a single auditable dossier with request models and experiment feedback."""
from core import *
import contract,latency
def register(sp,cli):
    p=sp.add_parser('semantics');p.add_argument('pool');p.add_argument('out');cli['semantics']=propose
    p=sp.add_parser('synthesis');p.add_argument('book');p.add_argument('out')
    p.add_argument('--markdown',action='store_true')
    for k in ['feedback','review','model']:p.add_argument('--'+k)
    cli['synthesis']=synthesize
    p=sp.add_parser('synthesis-check');p.add_argument('output');cli['synthesis-check']=verify
def propose(a):
    from roofcalc import workload
    d,h=load(a.pool,'ledger');options=[]
    for alias,r in d['records'].items():
        if 'ranked' not in r:continue
        for row in r['ranked']:
            op=row['op'];shapes=sorted(r['shapes'].get(op,[]),key=lambda x:-x['ms_per_card'])
            if not shapes:continue
            options_for=[]
            for mode in ('gemm','dense','batched','grouped_query'):
                try:workload(shapes[0],mode)
                except (ValueError,KeyError,TypeError,IndexError):continue
                options_for.append(mode)
            if options_for or row['share']>=0.01:
                options.append(dict(trace=alias,op=op,modes=options_for,share=row['share'],shape=shapes[0]['shape'],kernels=shapes[0]['kernels'],n=len(shapes)))
    freeze(a.out,'observation',dict(options=options),dict(pool=h))
def assemble(book,feedback=None,model=None):
    d,h=load(book,'observation');facts=dict(d['facts']);latency.paths(facts);sources={'book':h}
    if feedback:
        obj,b=contract.packet(feedback,'observation');r=obj['data']
        guard(r['stage']=='reassessment' and obj['sources']['book']==h,'stale reassessment')
        sources['feedback']=b
        for k,x in r['items'].items():
            guard(set(x['refs'])<=facts.keys(),'feedback evidence missing')
            bind(facts,'feedback.'+k,x)
    if model:
        spec=read(model);guard(spec['book']==h,'stale model')
        sources['model']=digest(model)
        for k,z in spec['scenarios'].items():
            r=facts[z['request']];guard('service_ms' in r and z['basis'].strip(),'request source required')
            p=z['phase'];guard(p in r['phase_ms'],'use same request phase')
            rate=z['reduction'];extra=z['overhead_ms']
            guard(0<=rate<=1 and 0<=extra and math.isfinite(extra),'invalid sensitivity')
            saved=rate*r['phase_ms'][p]-extra
            bind(facts,'sensitivity.'+k,dict(**z,net_ms=saved,conditional_request_reduction=saved/r['service_ms'],method=r['method'],scope='conditional only'))
    return facts,sources
def synthesize(a):
    f,src=assemble(a.book,a.feedback,a.model)
    if not a.review:
        freeze(a.out,'observation',dict(facts=f),src);return
    import portable_report
    x=read(a.review);guard(x['bindings']==src,'review binding changed')
    portable_report.check(f,x)
    if a.markdown:publication=portable_report
    else:import publication
    publication.publish(Path(a.out),f,x)
    verify(type('Check',(),dict(output=a.out)))
def verify(a):
    import zipfile
    p=Path(a.output);idx=read(p/'index.json')
    guard(len({'report.docx','report.md'}&set(idx))==1 and all(Path(k).name==k and not (p/k).is_symlink() and digest(p/k)==v for k,v in idx.items()) and {'review.json','facts.json','references.json'}<=set(idx),'changed report')
    if 'report.docx' in idx:
        with zipfile.ZipFile(p/'report.docx') as z:guard(z.testzip()==None,'invalid document')
    else:guard((p/'report.md').read_text().strip(),'empty field report')
    facts=read(p/'facts.json')
    guard(all(r and set(r)<=set(facts) for r in read(p/'references.json')),'broken reference')
    print('verified',len(idx),'artifacts')
