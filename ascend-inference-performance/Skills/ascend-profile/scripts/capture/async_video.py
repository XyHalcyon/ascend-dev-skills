import subprocess,time,sys,traceback,json,re,os,hashlib
from pathlib import Path
from scope import sha
import requests
from contextlib import ExitStack
from datetime import datetime,timezone
import mimetypes
q=json.load(sys.stdin)
out=Path(q['output']); action=q['action']; url=q['target']
session=requests.Session(); session.trust_env=False
session.max_redirects=0
def stamp(): return datetime.now(timezone.utc).isoformat()
def log(**kw):
    with (out/'client.jsonl').open('a') as f:f.write(json.dumps(dict(t=stamp(),action=action,**kw),ensure_ascii=False)+'\n')
def video():
    payload=q['payload']
    isprof=q['phase']=='profile'
    key=q['case_id'];scenario=payload['scenario'];steps=payload['steps'];duration=payload['duration']
    refs=[Path(r['path']) for r in payload['refs']]
    for f,r in zip(refs,payload['refs']):
        if sha(f)!=r['sha256']:raise ValueError('asset changed')
    data=payload['fields'].copy();prompt=payload['prompt'];data.update(seconds=str(duration),num_inference_steps=str(steps))
    if isinstance(data.get('extra_params'),dict):data['extra_params']=json.dumps(data['extra_params'])
    session.get(url+'/health',timeout=12).raise_for_status()
    log(event='submit',id=key,scenario=scenario,duration=duration,steps=steps,refs=[str(r) for r in refs],prompt_hash=hashlib.sha256(prompt.encode()).hexdigest())
    start=time.monotonic()
    with ExitStack() as stack:
        files=[('prompt',(None,prompt))]+[('input_references',(r.name,stack.enter_context(r.open('rb')),mimetypes.guess_type(r.name)[0])) for r in refs]
        r=session.post(url+'/v1/videos',data=data,files=files,timeout=150)
    if r.status_code>=400:log(event='post_error',status=r.status_code,detail=r.text[:480])
    r.raise_for_status()
    ident=r.json()['id']
    if not re.fullmatch('[a-zA-Z0-9_-]+',ident):raise ValueError('invalid response ID')
    log(event='queued',id=key,video=ident)
    path=url+'/v1/videos/'+ident
    while time.monotonic()-start<q['timeout']-40:
        time.sleep(1.5); r=session.get(path,timeout=45)
        if r.status_code>=400:log(event='poll_error',status=r.status_code,detail=r.text[:480])
        r.raise_for_status();m=r.json()
        if m['status'] in ['failed','error','cancelled','canceled']: raise ValueError(str(m.get('error'))[:450])
        if m['status']=='completed':break
    else:raise TimeoutError(ident)
    wall=time.monotonic()-start
    meta={k:v for k,v in m.items() if 'prompt' not in k and 'url' not in k and len(str(v))<1200}
    log(event='completed',meta=meta,wall=wall)
    seconds=float(m['inference_time_s'])
    with session.get(path+'/content',timeout=80,stream=True) as response:
        response.raise_for_status()
        tmp=out/(ident+'.mp4')
        with tmp.open('wb') as f:
            for block in response.iter_content(1024**2):f.write(block)
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-of','json','-show_entries','stream=codec_type,width,height,nb_frames,avg_frame_rate,duration:format=duration',str(tmp)]))
    tmp.unlink()
    log(event='output',ffprobe=info)
    v=next(s for s in info['streams'] if s['codec_type']=='video')
    if not (v['width']==int(data['width']) and v['height']==int(data['height']) and abs(float(v['duration'])-duration)<0.5 and (not payload.get('audio') or any(s['codec_type']=='audio' for s in info['streams']))):raise ValueError('invalid generated media')
    session.get(url+'/health',timeout=10).raise_for_status()
    result=dict(ok=True,target=url,seconds=seconds,memory_mb=m.get('peak_memory_mb'),request_id=ident,healthy=True,quality=True,observed=dict(case=key,scenario=scenario,duration=duration,frames=int(v['nb_frames']),steps_requested=steps,wall_s=wall))
    duration_s=float(v['duration'])
    from fractions import Fraction
    fps=float(Fraction(v['avg_frame_rate'])) if v.get('avg_frame_rate') else None
    if ('fps' in data and (not fps or abs(fps-float(data['fps']))>.2)) or int(v['nb_frames'])<=0:raise ValueError('frame rate or frame count mismatch')
    result['observed'].update(actual_duration=duration_s,fps=fps,width=int(v['width']),height=int(v['height']),audio=any(s['codec_type']=='audio' for s in info['streams']))
    if isinstance(m.get('compiling'),bool):result['compiling']=m['compiling']
    if m.get('num_inference_steps') is not None:
        if int(m['num_inference_steps'])!=int(steps):raise ValueError('server step count differs from request')
        result['observed']['steps_reported']=int(m['num_inference_steps'])
    if isinstance(m.get('stage_durations'),dict):
        from service_metrics import normalize
        raw=m['stage_durations']; spans=normalize(raw)
        result['observed']['stage_durations_raw']=raw
        if spans['unresolved']:result['observed']['stage_units_unresolved']=spans['unresolved']
        if spans['seconds']:result['stages_s']=spans['seconds']
    if isprof:result['defer_to_raw_trace']=True
    log(event='passed',sample=result)
    return result
try:
    if action in ('start','stop'):
        from live import switch
        ans=switch(q)
    else:ans=video()
    print(json.dumps(ans))
except BaseException:
    log(event='exception',detail=traceback.format_exc()[-1100:]);raise
