"""Read ONLY named platform facts. A logical CANN target is not a board rating."""
import hashlib,json,re,sys
from pathlib import Path

FIELDS={
    'version': 'SoC_version Short_SoC_version AIC_version NpuArch',
    'SoCInfo': 'cube_core_cnt vector_core_cnt ai_core_cnt ai_cpu_cnt memory_size l2_size support_bf16 cube_vector_combine',
    'AICoreSpec':'cube_freq cube_m_size cube_n_size cube_k_size l0_a_size l0_b_size l0_c_size l1_size ub_size ubblock_size',
    'DtypeMKN':'Default DT_FLOAT16 DT_BF16 DT_INT8 DT_INT4 DT_FLOAT DT_FLOAT8_E4M3FN'
}
def parse_ini(f):
    raw=f.read_bytes()
    section=None
    result={}
    for s in raw.decode('utf-8-sig',errors='replace').splitlines():
        s=s.strip()
        if s.startswith('['):section=s.strip('[]')
        elif section in FIELDS and '=' in s:
            k,v=[p.strip() for p in s.split('=',1)]
            if k in FIELDS[section].split() and v:
                r=result.setdefault(section,{})
                value=int(v) if v.isdecimal() else v
                if k in r and r[k]!=value:raise ValueError('ambiguous platform field '+k)
                r[k]=value
    if result.get('version',{}).get('SoC_version','').casefold()!=f.stem.casefold():
        raise ValueError('SoC version mismatch '+f.name)
    return dict(file=f.name,sha256=hashlib.sha256(raw).hexdigest(),fields=result)

def inventory(root,patterns):
    files=sorted({p for pat in patterns for p in root.glob(pat) if p.is_file() and not p.is_symlink() and p.parent==root and p.suffix=='.ini'})
    if not files:raise ValueError('no platform sources')
    return [parse_ini(f) for f in files]
if __name__=='__main__':
    root=Path(sys.argv[1]).resolve(strict=True)
    with open(sys.argv[2],'x') as out:json.dump(inventory(root,sys.argv[3:]),out,sort_keys=True)

