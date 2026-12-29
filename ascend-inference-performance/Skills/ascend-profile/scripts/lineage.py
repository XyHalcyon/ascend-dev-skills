"""Link device-shape and phase records by full membership and database fingerprints."""
from core import *
import contract
def run(a):
    used={};traces={};links={};claimed=set()
    for name,path in a.use:
        obj,h=contract.packet(path);d=obj['data'];bind(used,name,h)
        if obj['kind']=='device':
            rows=d['ranks'];ids=sorted(x['rank'] for x in rows)
            dbs=sorted(v for k,v in obj['sources'].items() if k.lower().endswith(('.db','.sqlite','.sqlite3')))
            typ='geometry'
        else:
            rows=d['series'];ids=sorted(x['rank'] for x in rows);typ='timeline'
            dbs=sorted(x['refs']['database'] for x in rows)
            guard(all(obj['sources'].get(str(x['rank'])+'/database')==x['refs']['database'] for x in rows),'rank source mismatch')
        guard(ids and len(set(ids))==len(ids)==len(set(dbs))==len(dbs),'ambiguous participants or databases')
        guard(all(re.fullmatch('[a-f0-9]{64}',v) for v in dbs),'invalid database digest')
        signature=hashlib.sha256(encode([ids,dbs]).encode()).hexdigest()
        guard((signature,typ) not in claimed,'duplicate capture type')
        claimed.add((signature,typ))
        traces[name]=dict(ranks=ids,signature=signature,kind=typ)
    for k,v in traces.items():
        if v['kind']=='timeline':
            links[k]=next((j for j,u in traces.items() if u['kind']=='geometry' and u['signature']==v['signature']),None)
    freeze(a.out,'observation',dict(traces=traces,links=links,unmatched=[j for j in traces if j not in links.values() and not links.get(j)]),used)
def register(sp,cli):
    p=sp.add_parser('link');p.add_argument('out');p.add_argument('--use',action='append',nargs=2,required=True);cli['link']=run
