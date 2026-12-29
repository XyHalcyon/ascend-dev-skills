"""Portable evidence envelopes. No network access or implicit knowledge lookup."""
import json,hashlib,os,re
from pathlib import Path
from integrity import require,digest,encode
from io_data import read
VERSION='ascend.evidence/1'
KINDS={'S1':'inventory','S2':'benchmark','S3':'profile','S4':'analysis','S5':'experiment','S9':'knowledge'}
REQUIRED={'S1':['model','knowledge','hardware'],'S2':['versions','rows','service'],'S3':['profiles','cfg','inventory'],'S4':['findings','gaps'],'S5':['status','results'],'S9':['counts','pending']}
UNITS={'seconds':'s','*_s':'s','*_ms':'ms','*_ns':'ns','share':'fraction','*_GBs':'GB/s','peaks':'TFLOP/s'}
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for part in iter(lambda:f.read(1048576),b''):h.update(part)
    return h.hexdigest()
def write(f,data):
    Path(f).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def new(out,*inputs):
    out=Path(out).resolve()
    require(not out.is_relative_to(Path(__file__).resolve().parents[2]),'output inside installed skill')
    for src in inputs:
        if src:require(not out.is_relative_to(Path(src).resolve()),'output inside input')
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    return out
def validate(obj,expected=None):
    require(set(obj)=={'schema','producer','kind','measurement_id','units','sources','payload','sha256'},'invalid evidence fields')
    body={k:v for k,v in obj.items() if k!='sha256'}
    require(obj.get('sha256')==digest(body),'evidence hash mismatch')
    key=body.get('producer')
    require(key in KINDS and obj['kind']==KINDS[key] and (not expected or key==expected),'wrong evidence kind')
    require(obj['schema']==VERSION and obj['units']==UNITS,'version or unit mismatch')
    require(isinstance(obj['measurement_id'],str) and obj['measurement_id'].strip(),'measurement identity required')
    require(isinstance(obj['sources'],dict) and obj['sources'] and all(isinstance(h,str) and re.fullmatch('[0-9a-f]{64}',h) for h in obj['sources'].values()),'missing source fingerprint')
    require(type(obj['payload'])==dict and all(k in obj['payload'] for k in REQUIRED[key]),'incomplete payload')
    payload=obj['payload']
    if key in ('S2','S3'):
        vs=(payload if key=='S2' else payload['cfg'])['versions']
        require(isinstance(vs,list) and vs and all(isinstance(x,str) and x for x in vs) and len(set(vs))==len(vs),'bad version identifiers')
    if key=='S2':
        require(isinstance(payload['rows'],list) and (payload['rows'] or payload.get('streams')),'missing formal samples')
        require(all(r.get('version') in vs and type(r.get('seconds')) in (float,int) and r['seconds']>0 for r in payload['rows']),'invalid service measurement')
    if key=='S3':
        require(payload['profiles'] and all(p['window_ms']>0 and p['ranks'] for p in payload['profiles']),'empty device capture')
    if key=='S9':
        require(set(payload)<={'counts','pending','revisions','submitted'} and
                isinstance(payload['counts'],dict) and set(payload['counts'])=={'models','hardware'} and
                all(type(n) is int and n>=0 for n in [*payload['counts'].values(),payload['pending'],payload.get('revisions',0)]) and
                isinstance(payload.get('submitted',[]),list) and all(type(i) is int and i>0 for i in payload.get('submitted',[])),
                'expected model and chip counts only')
    if key=='S5':
        require(payload['status'] in ('design','review','observed'),'invalid experiment state')
        if payload['status']=='observed':
            require(payload['results'] and all(r['pairs']>=2 and r['grade'] in ('request','local','conditional') and (r['grade']!='local' or r['saved_s'] is None) for r in payload['results']),'invalid result boundary')
    return obj
def load(path,expected=None):
    p=Path(path)
    return validate(read(p/'result.json' if p.is_dir() else p),expected)
def table(headers,rows):
    def line(xs):
        return '| '+' | '.join(str(x if x is not None else '—').replace('|','／').replace('\n',' ') for x in xs)+' |'
    return '\n'.join([line(headers),line(['---']*len(headers))]+[line(row) for row in rows])
def docx(md,path):
    try:
        from docx import Document
        from docx.shared import Pt,RGBColor
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
    except ImportError:return
    d=Document();style=d.styles['Normal'];style.font.size=Pt(10);style.font.name='Calibri'
    style.element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
    t=None
    for line in md.splitlines():
        if line.startswith('|'):
            if re.fullmatch(r'[|\s:-]+',line):continue
            vals=[x.strip() for x in line.strip().strip('|').split('|')]
            header=t is None
            if header:t=d.add_table(rows=0,cols=len(vals));t.style='Table Grid'
            row=t.add_row()
            if header:row._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
            for cell,x in zip(row.cells,vals):
                fill=OxmlElement('w:shd');fill.set(qn('w:fill'),'163C62' if header else ('EFF5FA' if len(t.rows)%2==0 else 'FFFFFF'));cell._tc.get_or_add_tcPr().append(fill)
                run=cell.paragraphs[0].add_run(x);run.font.size=Pt(9)
                if header:run.bold=True;run.font.color.rgb=RGBColor.from_string('FFFFFF')
            continue
        t=None
        if line.startswith('#'):d.add_heading(line.lstrip('# '),min(3,len(line)-len(line.lstrip('#'))))
        elif line.strip():d.add_paragraph(line.replace('**','').replace(chr(96),''))
    d.save(path)
def publish(out,key,payload,sources,md,measurement=None,word=True):
    obj=dict(schema=VERSION,producer=key,kind=KINDS[key],measurement_id=measurement or digest(sources),units=UNITS,sources=sources,payload=payload)
    obj['sha256']=digest(obj)
    validate(obj)
    (out/'report.md').write_text(md.strip()+'\n',encoding='utf-8')
    if word and not (out/'report.docx').exists():docx(md,out/'report.docx')
    write(out/'result.json',obj)
    import contract
    contract.write(out,contract.legacy(obj))
    files={p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file() and p.name!='manifest.json'}
    write(out/'manifest.json',files)
    return {'skill':key,'output':str(out),'measurement_id':obj['measurement_id'],'files':list(files)}
def audit(path):
    p=Path(path);obj=load(p)
    import contract
    contract.packet(p)
    files=read(p/'manifest.json')
    require({'report.md','result.json'}<=set(files),'incomplete manifest')
    for n,v in files.items():
        require((p/n).resolve().parent==p.resolve() and sha(p/n)==v,'output changed '+n)
    return {'producer':obj['producer'],'verified':True,'files':len(files)}
def f(value,fmt='.3f'):return '—' if value is None else format(value,fmt)
