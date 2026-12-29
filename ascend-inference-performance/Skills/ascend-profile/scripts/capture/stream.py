"""Existing JSON endpoint adapter. No retries, redirects or response dumps."""
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.parse import urlsplit
from pathlib import Path
import os,json,time
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None
def measure(stream,start,clock=time.monotonic):
    first=last=usage=None;done=False
    for raw in stream:
        if not raw.startswith(b'data:'):continue
        line=raw[5:].strip()
        if line==b'[DONE]':done=True;break
        v=json.loads(line)
        if v.get('error'):raise ValueError('stream failed')
        if v.get('usage'):usage=v['usage']
        for item in v.get('choices',[]):
            delta=item.get('delta',{})
            if delta.get('reasoning_content') or delta.get('content'):
                last=clock()
                if first is None:first=last
    end=clock()
    if not (done and first is not None and usage and usage.get('completion_tokens') and usage.get('prompt_tokens')):
        raise ValueError('missing stream, usage or completion marker')
    return dict(ok=True,start_s=start,first_s=first,last_s=last,end_s=end,seconds=end-start,ttft_s=first-start,
                output_tokens=usage['completion_tokens'],output_units=usage['completion_tokens'],input_tokens=usage['prompt_tokens'])
if __name__=='__main__':
    import sys
    q=json.load(sys.stdin);url=q['target'];payload=q['payload']
    if q['phase']!='benchmark' or q['action'] not in ('warmup','request') or payload.get('n',1)!=1:raise ValueError('benchmark only')
    if urlsplit(url).scheme!='https' and urlsplit(url).hostname not in ('localhost','127.0.0.1','::1'):raise ValueError('HTTPS required')
    if urlsplit(url).username or urlsplit(url).query:raise ValueError('no credentials in URL')
    payload.update(stream=True,stream_options={'include_usage':True})
    headers={'Content-Type':'application/json','Accept':'text/event-stream'}
    if os.getenv('PERF_TOKEN'):headers['Authorization']='Bearer '+os.environ['PERF_TOKEN']
    req=Request(url,json.dumps(payload).encode(),headers)
    opener=build_opener(NoRedirect(),ProxyHandler({}))
    start=time.monotonic()
    with opener.open(req,timeout=q['timeout']) as response:sample=measure(response,start)
    print(json.dumps(dict(**sample,target=url,quality=True)))
