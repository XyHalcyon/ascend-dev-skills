"""Read management IDs verbatim. No implied rank, ordinal or resource scaling."""
from core import guard,re,hashlib,Counter

def parse_map(raw):
    cols=None;rows=[];seen=set();physical=set();logic=set()
    for line in raw.splitlines():
        t=' '.join(line.replace('|',' ').split())
        if not t or re.fullmatch(r'[-+= ]+',t):continue
        if re.match('NPU ID ',t,re.I):
            cols=re.findall(r'NPU ID|Chip (?:Logic ID|Phy[- ]ID|ID|Name)',t,re.I)
            guard(' '.join(cols).lower()==t.lower(),'unsupported mapping columns')
            cols=[c.lower().replace('-',' ') for c in cols]
            guard(len(set(cols))==len(cols) and {'npu id','chip id','chip logic id','chip name'}<=set(cols) and cols[-1]=='chip name','unsupported mapping header')
            continue
        if cols is None:continue
        parts=t.split(None,len(cols)-1)
        guard(len(parts)==len(cols),'truncated mapping')
        r=dict(zip(cols,parts))
        if r['chip logic id']=='-' and r['chip name'].casefold() in ('mcu','cpu','d-mcu'):continue
        guard(all(re.fullmatch('[0-9]+',v) for k,v in r.items() if k!='chip name'),'unresolved device ID')
        key=(int(r['npu id']),int(r['chip id']));lid=int(r['chip logic id'])
        guard(key not in seen and lid not in logic,'ambiguous physical or logical mapping')
        seen.add(key);logic.add(lid)
        row=dict(npu_id=key[0],chip_id=key[1],chip_logic_id=lid,chip_name=r['chip name'])
        if 'chip phy id' in r:
            pid=int(r['chip phy id'])
            guard(pid not in physical,'duplicate physical ID')
            physical.add(pid);row['chip_phy_id']=pid
        rows.append(row)
    guard(rows,'no compute devices in mapping')
    return dict(rows=rows,npu_count=len({n for n,c in seen}),logical_count=len(rows),
        sha256=hashlib.sha256(raw.encode()).hexdigest(),scope='management_view_only')

def binding(mapping,x,logical_id=None):
    norm=lambda s:re.sub(r'\s+','',s).casefold()
    names={norm(s) for s in [x['name'],*x.get('aliases',[])]}
    rows=[r for r in mapping['rows'] if logical_id is None or r['chip_logic_id']==logical_id]
    ok=bool(rows) and all(norm(r['chip_name']) in names for r in rows)
    count=Counter(r['npu_id'] for r in mapping['rows'])
    expected=x.get('performance',{}).get('mapping',{}).get('bare_metal_devices_per_npu')
    coverage='unknown'
    if expected and rows:
        sizes={count[r['npu_id']] for r in rows}
        if max(sizes)>expected:ok=False;coverage='conflict'
        else:coverage='partial' if min(sizes)<expected else 'expected_count'
    return dict(status='matched' if ok else 'unresolved',devices=rows,coverage=coverage,
                sha256=mapping['sha256'],rank_map=None,aggregate_allowed=False)
