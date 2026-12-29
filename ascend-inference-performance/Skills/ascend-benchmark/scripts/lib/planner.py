"""Select representative cases and state what would count as path evidence."""
import csv, json, re, statistics as st
from pathlib import Path
from itertools import product
from scope import local,sha
from intake import read
from integrity import digest,require

def load_cases(root,job,k):
    path=job.get(k)
    if not path:return []
    if isinstance(path,list):rows=path
    else:
        p=local(root,path)
        if p.suffix=='.jsonl':rows=[json.loads(x) for x in p.read_text().splitlines() if x.strip()]
        elif p.suffix=='.csv':
            with p.open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
        elif p.suffix in ('.yaml','.yml'):
            import yaml
            rows=yaml.safe_load(p.read_text())
        elif p.suffix=='.xlsx':
            import openpyxl
            workbook=openpyxl.load_workbook(p,read_only=True,data_only=True)
            try:
                data=workbook.active.values;head=next(data);rows=[dict(zip(head,row)) for row in data if any(row)]
            finally:workbook.close()
        else:rows=read(p)
    require(isinstance(rows,list),'case inputs must be records')
    out=[]
    for i,row in enumerate(rows):
        r=dict(row)
        if isinstance(r.get('paths'),str):r['paths']=r['paths'].split('|')
        if isinstance(r.get('payload'),str):r['payload']=json.loads(r['payload'])
        if 'payload' not in r and 'payload_file' in r:r['payload']=read(local(root,r.pop('payload_file')))
        require(isinstance(r.get('payload'),dict),'provide payload JSON column or payload_file')
        r.setdefault('id',k+'-'+str(i));r.update(id=str(r['id']),origin='provided')
        out.append(r)
    require(len(set(x['id'] for x in out))==len(out),'duplicate case id')
    return out

def construct(root,job,env):
    """Use the live request schema. Vary a selected field, not a full Cartesian grid."""
    template=job.get('template')
    if isinstance(template,str):template=read(local(root,template))
    if not template:
        for name in ('example_request.json','request.json','examples/request.json'):
            if (root/name).is_file():template=read(local(root,name));break
    grid=job.get('axes',{})
    if template is None and 'generation' in env['structures'] and job.get('protocol') in ('chat','completion') and job.get('served_model'):
        key='messages' if job['protocol']=='chat' else 'prompt'
        seed='请简述一次会议的准备工作。'
        template={'model':job['served_model'],key:[{'role':'user','content':seed}] if key=='messages' else seed,'max_tokens':job.get('max_tokens',32)}
        if not grid:
            limit=min((int(z['fields']['max_position_embeddings']) for z in env['components'] if z['fields'].get('max_position_embeddings')),default=0)
            if limit>256:
                grid={key:[seed*6 if key=='prompt' else [{'role':'user','content':seed*6}]],'max_tokens':[min(128,limit//4)]}
    if not isinstance(template,dict) or not template:return []
    samples=[('typical',template)]
    for key,values in grid.items():
        require(key in template and isinstance(values,list),'invalid variable for the selected API')
        for j,value in enumerate(values):
            if value!=template[key]:samples.append((key+str(j),{**template,key:value}))
    return [dict(id='generated-'+name,origin='constructed',payload=p,paths=job.get('case_paths',{}).get(name,[]),stratum=name,
                 purpose='探测已知接口与输入规模，实际工作量以输出记录为准') for name,p in samples]

def select(cases,targets):
    """Retain one typical request per stratum, then cover missing paths and flagged tails."""
    by={}
    for c in cases:by.setdefault(c.get('stratum',c.get('scenario','default')),[]).append(c)
    chosen=[]
    for group in by.values():
        seconds=[float(r['seconds']) for r in group if r.get('seconds')]
        med=st.median(seconds) if seconds else 0
        chosen.append(min(group,key=lambda x:abs(float(x.get('seconds') or 0)-med)))
    todo=set(targets).difference(*(c.get('paths',[]) for c in chosen))
    for c in cases:
        if c.get('primary') or c.get('boundary') or c.get('outlier'):
            if c not in chosen:chosen.append(c)
            todo.difference_update(c.get('paths',[]))
    while todo and cases:
        best=max(cases,key=lambda c:len(todo.intersection(c.get('paths',[]))))
        if not todo.intersection(best.get('paths',[])):break
        chosen.append(best);todo.difference_update(best['paths'])
    return [dict(x,origin='selected/'+x['origin'],benchmark_id=x['id']) for x in chosen]

def path_check(events,required,rank_set,rules=None):
    """Require a single complete instance per path on all of its expected ranks."""
    rules=rules or {};complete={};gaps={};by={}
    for e in events:
        require(type(e.get('rank')) is int,'missing rank')
        key=(e.get('path'),e.get('instance'))
        if e.get('complete') is not True or key[1] is None:continue
        rule=rules.get(key[0],{})
        if any(e.get('counts',{}).get(op)!=n for op,n in rule.get('counts',{}).items()):continue
        if any(e.get(field)!=value for field,value in rule.get('attributes',{}).items()):continue
        by.setdefault(key,set()).add(e['rank'])
    for path in required:
        rule=rules.get(path,{})
        expected=set(rule.get('ranks',rank_set)); require(expected and expected<=set(rank_set),'invalid rank set')
        require(type(rule.get('min',1)) is int and rule.get('min',1)>0,'invalid path minimum')
        ids=[i for (p,i),r in by.items() if p==path and expected<=r]
        if len(ids)>=int(rule.get('min',1)):complete[path]=ids
        else:gaps[path]='缺少满足调用签名且覆盖目标卡的完整实例'
    return dict(complete=complete,missing=gaps,verified=bool(required) and not gaps)

def needs_warmup(task,policy,ready):
    phase=task['phase']
    if phase!='benchmark':
        ready.clear()
        return phase!='cold'
    if policy.get('benchmark_scope','case')=='case':
        return True
    key=digest([task.get('warmup_group'),task.get('cache_policy')])
    first=key not in ready
    ready.add(key)
    return first

def make_plan(root,job,env):
    b=load_cases(root,job,'benchmark_cases')
    p=load_cases(root,job,'profile_cases')
    x=load_cases(root,job,'experiments')
    goals=job.get('required_paths',[])
    if not b and 'benchmark' in job.get('phases',['benchmark','profile']):b=construct(root,job,env)
    if not p and 'profile' in job.get('phases',['benchmark','profile']):
        p=select(b or construct(root,job,env),goals)
    stages=job.get('phases',['benchmark','profile']+(['experiment'] if x else []))
    tasks=[];missing=[]
    for phase in stages:
        group={'benchmark':b,'profile':p,'experiment':x,'cold':load_cases(root,job,'cold_cases')}[phase]
        if not group:missing.append(phase+' 用例或已核实的接口模板')
        for item in group:
            case={k:item[k] for k in ('id','origin','payload','scenario','workload','paths','purpose','benchmark_id','expected','window','warmup_payload','cache_policy','stratum','cold_proof','hypothesis','control') if k in item}
            if phase=='benchmark' and 'warmup_group' in item:
                case['warmup_group']=item['warmup_group']
            if not item['payload']:missing.append('空请求 '+item['id'])
            if phase=='profile' and not case.get('paths'):case['paths']=goals
            if phase=='profile' and not case.get('paths'):missing.append('待覆盖路径 '+item['id'])
            if phase=='experiment' and not (item.get('hypothesis') and item.get('control')):missing.append('实验假设及控制变量')
            if phase=='cold' and not case.get('cold_proof'):missing.append('冷启动条件')
            case.update(phase=phase,repeats=1 if phase in ('profile','cold') else int(item.get('repeats',job.get('repeats',1))))
            require(case['repeats']>0,'positive repeats required')
            tasks.append(case)
    if 'profile' in stages:
        gaps=set(goals).difference(*(t.get('paths',[]) for t in tasks if t['phase']=='profile'))
        if gaps:missing.append('尚未安排路径 '+'、'.join(sorted(gaps)))
    policy=dict(min_runs=2,max_runs=5,window=2,relative_spread=.1,benchmark_scope='service')
    policy.update(job.get('warmup',{}))
    require(policy['benchmark_scope'] in ('service','case'),'invalid benchmark warmup scope')
    require(2<=policy['window']<=policy['min_runs']<=policy['max_runs'] and 0<=policy['relative_spread']<1,'invalid warmup policy')
    budget=job.get('budget',{})
    ranks=job.get('ranks') or list(range(env['hardware'].get('cards') or 0))
    if not ranks:missing.append('设备范围')
    elif sorted(ranks)!=list(range(len(ranks))):missing.append('请将设备映射为从 0 开始的连续逻辑卡号')
    for path,rule in job.get('path_rules',{}).items():
        require(all(isinstance(c,int) and c>0 for c in rule.get('counts',{}).values()),'positive signature count required')
    if not job.get('target'):missing.append('服务身份')
    if not job.get('adapter_sha256'):missing.append('批准的适配器摘要')
    if any(budget.get(k,0)<=0 for k in ('seconds','disk_mb','timeout')):missing.append('时间、存储及超时预算')
    estimate=job.get('estimate_seconds')
    require(0<=int(job.get('window_retries',0))<=10,'invalid retries')
    ready=set()
    n=sum(t['repeats']+(int(job.get('window_retries',0)) if t['phase']=='profile' else 0)+(policy['max_runs'] if needs_warmup(t,policy,ready) else 0) for t in tasks)
    plan=dict(schema=2,target=job.get('target'),version=job.get('version','current'),ranks=ranks,adapter_sha256=job.get('adapter_sha256'),budget=budget,
        identity={k:v for k,v in [('model',env.get('model')),('framework',env.get('framework')),('hardware',env.get('hardware'))] if v},context=digest(env),warmup=policy,tasks=tasks,required_paths=goals,path_rules=job.get('path_rules',{}),missing=missing,
        max_requests=n,estimated_seconds=estimate*n if estimate else None,window_retries=int(job.get('window_retries',0)))
    plan['approval']=digest(plan)
    return plan
