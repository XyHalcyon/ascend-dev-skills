"""Unit-aware server metrics and optional cache evidence for a sequential video endpoint."""

import json,math,re
from integrity import require

def normalize(raw):
    """Never guess a unit for bare keys, and never add potentially nested spans."""
    scales={'ns':1e-9,'us':1e-6,'ms':1e-3,'s':1.0}
    seconds={}; unresolved=[];duplicates=set()
    for key,value in raw.items():
        name,_,unit=key.rpartition('_')
        if (not name or unit not in scales or type(value) not in (float,int)
            or not math.isfinite(value) or value<0):
            unresolved.append(key);continue
        if name in seconds or name in duplicates:
            seconds.pop(name,None);duplicates.add(name)
            continue
        seconds[name]=value*scales[unit]
    return dict(seconds=seconds,unresolved=sorted(unresolved+list(duplicates)))

def cache_summary(text,expected=None):
    """Parse a single request window. A runtime summary is not device-level proof."""
    flags=re.findall(r'Cache Steps:\s*(\d+),\s*(\[[^\]\n]*\])',text)
    steps={int(v) for v in re.findall(r'Executed Steps:\s*(\d+)',text)}
    if not flags:return None
    require(len(steps)<=1,'conflicting executed step counts')
    total=next(iter(steps),None)
    require(not expected or not total or expected==total,'executed step count does not match request')
    paths=[]
    for n,body in flags:
        indices=json.loads(body)
        require(all(type(x)==int and 0<=x and (not (total or expected) or x<(total or expected)) for x in indices)
                and len(indices)==int(n) and len(set(indices))==len(indices),'invalid cache list')
        paths.append(tuple(sorted(indices)))
    require(len(set(paths))==1,'different cache sequences within request')
    return dict(executed=total,cache_count=len(paths[0]),non_cache_count=total-len(paths[0]) if total else None,
                cache_indices=list(paths[0]),scope='runtime_log_only')

def video_events(log,events):
    """Match each POST to its status polls and ID. Never assign warmup flags by timestamp proximity."""
    if not log.is_file():return {}
    expected=[e['sample'].get('request_id') for e in events if e['status'] in ('warmup','request')]
    if not expected or None in expected or len(set(expected))!=len(expected):return {}
    windows=[]
    with log.open(errors='replace') as f:
        for line in f:
            if re.search(r'"POST /v1/videos HTTP/[\d.]+" 2\d\d\b',line):
                windows.append((set(),[]))
            if not windows:continue
            ids,summaries=windows[-1]
            ids.update(re.findall(r'"GET /v1/videos/([a-zA-Z0-9_-]+)(?:/content)? HTTP/',line))
            if 'Cache Steps:' in line or 'Executed Steps:' in line:summaries.append(line)
    if len(windows)!=len(expected) or any(ids!={rid} for rid,(ids,_) in zip(expected,windows)):return {}
    rows={}
    for rid,(_,summaries) in zip(expected,windows):
        try:rows[rid]=cache_summary('\n'.join(summaries))
        except ValueError:rows[rid]={'scope':'conflicting_runtime_log'}
    return rows
