import argparse,json,math,statistics
from pathlib import Path
from bridge import read,publish,new,table,sha,f
from integrity import require,digest
from service_stats import service
from collection_cli import dispatch

def parse(src,version,project=None,inspect=(),sheet=None):
    if src.is_dir() and (src/'plan.json').exists():
        from collection_audit import audit
        verified=audit(src)
        base=src;src=base/'execution/handoff.json'
        handoff=read(src)
        if handoff.get('rows') and all(r.get('scope')=='stream_client' for r in handoff['rows']):
            sources={'handoff':sha(src)};streams=[]
            for job in handoff['approved']:
                require(Path(job).name==job and job not in ('.','..'),'invalid deployment job')
                file=base/'execution'/job/'run/accepted/streams.jsonl'
                sources[job]=sha(file)
                batch=[json.loads(x) for x in file.read_text().splitlines() if x.strip()]
                for r in batch:r['run']=job+' / '+r['run']
                streams.extend(batch)
            require(len(streams)==len(handoff['rows']) and all(abs(i['seconds']-j['seconds'])<1e-8 for i,j in zip(streams,handoff['rows'])),'stream sample drift')
            return {'rows':streams},sources
        handoff['warmups']=verified['warmups']
        return handoff,{'handoff':sha(src),'plan':sha(base/'plan.json')}
    if src.is_dir():
        from intake import services,resolve
        cfg=read(project) if project else read(src/'project.json') if (src/'project.json').is_file() else {}
        rows,files=services(src,cfg)
        if cfg.get('uppercase_scenario'):
            for row in rows:row['scenario']=row['scenario'].upper()
        versions=resolve(cfg,[],rows,[])
        identity=cfg.get('identity') or {'model':cfg.get('model'),'hardware':cfg.get('hardware',{})}
        if isinstance(identity.get('hardware'),str):identity['hardware']={'name':identity['hardware']}
        return dict(rows=rows,versions=versions,failed=len(cfg.get('_failures',[])),measurement_id=cfg.get('measurement_id'),identity=identity),{**{p:sha(src/p) for p,_ in files},'options':digest(cfg)}
    if src.suffix in ('.xlsx','.csv'):
        from intake import services
        if src.suffix=='.csv' and not inspect and not sheet:
            data=read(src)
            if data and {'version','case','seconds','scenario'}<=set(data[0]) and len({r['version'] for r in data})==1:
                for row in data:
                    if not row.get('memory_mb'):row.pop('memory_mb',None)
                    if 'warmup' in row:row['warmup']=row['warmup'].lower() in ('true','1','yes')
                    if 'quality' in row:row['quality']=row['quality'].lower() not in ('false','fail','0')
                    if 'status' in row:row['ok']=row['status'].lower() in ('ok','success','true','completed','成功','已完成')
                return {'rows':data},{src.name:sha(src)}
        cfg={'service_versions':{src.name:version},'inspect':inspect,'sheet':sheet}
        rows,files=services(src.parent,cfg)
        return dict(rows=rows,failed=len(cfg.get('_failures',[]))),{src.name:sha(src)}
    if src.suffix=='.jsonl':obj=[json.loads(x) for x in src.read_text().splitlines() if x.strip()]
    else:obj=read(src)
    if isinstance(obj,list):obj={'rows':obj}
    if obj.get('stage'):require(obj['stage']=='benchmark' and obj.get('valid') is True,'invalid benchmark handoff')
    if 'cases' in obj:
        require(obj.get('verified') is True,'need verified service summary')
        rows=[]
        obj['warmups']=sum(len(c.get('warmup_s',[])) for c in obj['cases'])
        for case in obj['cases']:
            for i,s in enumerate(case['formal']):
                rows.append(dict(s,case=case['case'],scenario=case['scenario'],version=case.get('version',version),replicate=str(i+1),
                                 workload=case.get('workload') or (str(s['observed']['duration'])+' s' if s.get('observed',{}).get('duration') else case['case']),input_digest=case.get('input_digest')))
        require(len(rows)==obj.get('formal',len(rows)),'formal count mismatch')
        obj['rows']=rows
    return obj,{src.name:sha(src)}
def main(args):
    if args[0]!='analyze':return dispatch(args,'benchmark')
    p=argparse.ArgumentParser()
    p.add_argument('input',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--version',default='current');p.add_argument('--measurement');p.add_argument('--project',type=Path)
    p.add_argument('--compare',nargs=2,metavar=('VERSION','FILE'),action='append',default=[])
    p.add_argument('--inspect',action='append',default=[])
    p.add_argument('--inventory',type=Path)
    p.add_argument('--service-inventory',nargs=2,action='append',default=[],metavar=('SERVICE','S1_DIR'))
    p.add_argument('--sheet');p.add_argument('--trim')
    a=p.parse_args(args[1:])
    if a.inspect or a.sheet:
        require(a.input.suffix in ('.csv','.xlsx') and (not a.sheet or a.input.suffix=='.xlsx'),'sheet/inspect require tables')
    obj,sources=parse(a.input.resolve(),a.version,a.project,a.inspect,a.sheet)
    if a.compare:
        require(not a.project and a.input.suffix in ('.xlsx','.csv'),'compare needs individual tables')
        obj['versions']=[a.version];sources={'0/'+k:v for k,v in sources.items()}
        for i,(name,path) in enumerate(a.compare,1):
            path=Path(path).resolve()
            require(name not in obj['versions'] and path.suffix in ('.xlsx','.csv'),'distinct versions and tables required')
            other,fps=parse(path,name,None,a.inspect,a.sheet)
            require(all(r.get('version')==name for r in other['rows']),'version conflict')
            obj['versions'].append(name);obj['rows'].extend(other['rows'])
            obj['failed']=obj.get('failed',0)+other.get('failed',0)
            sources.update({str(i)+'/'+k:v for k,v in fps.items()})
    if a.trim or a.sheet or a.inspect or a.compare:
        sources['selection']=digest([a.trim,a.sheet,a.inspect,obj.get('versions',[a.version])])
    ref=None
    if a.inventory:
        import contract
        inv,ref=contract.packet(a.inventory,'inventory')
        require(inv['data']['knowledge'].get('static')!='conflict','inventory conflict')
        for field,val in inv.get('meta',{}).get('ids',{}).items():
            if field in ('project','model','hardware','environment','deployment'):
                require(contract.CONTEXT.setdefault(field,val)==val,'inventory conflicts with '+field)
        sources['inventory']=ref
    rows=[];excl=int(obj.get('failed',0));warm=int(obj.get('warmups',0));versions=[];scope=set();hashes={}
    streams=[]
    for source in obj.get('rows',[]):
        r=dict(source)
        if a.trim:
            r['original_case']=str(r['case']);r['case']=r['original_case'].split(a.trim)[0].strip()
            require(r['case'],'empty case')
        if r.get('warmup') or r.get('phase')=='warmup':warm+=1;continue
        if r.get('phase','formal') not in ('benchmark','formal') or r.get('measurement','benchmark')!='benchmark':raise ValueError('only benchmark samples')
        if r.get('quality',True) is not True or r.get('compiling'):excl+=1;continue
        r['version']=str(r.get('version') or a.version)
        if r['version'] not in versions:versions.append(r['version'])
        if 'start_s' in r and 'end_s' in r:streams.append(r);continue
        if r.get('ok',True) is not True:excl+=1;continue
        require(r.get('scenario') and 'case' in r and r.get('unit','s')=='s','scenario, case, seconds required')
        scope.add(r.get('scope','request'))
        key=(r['scenario'],str(r['case']),str(r.get('workload','')),str(r.get('replicate','')))
        if r.get('input_digest'):
            require(hashes.setdefault(key,r['input_digest'])==r['input_digest'],'case inputs do not match')
        rows.append(dict(version=r['version'],scenario=str(r['scenario']),case=str(r['case']),
            workload=str(r.get('workload',r.get('input_digest',r['case']))),replicate=str(r.get('replicate','')),
            seconds=float(r['seconds']),memory_mb=None if r.get('memory_mb') is None else float(r['memory_mb']),
            **{k:r[k] for k in ('service','basic_s','challenge_s','source','sheet','source_row','input_digest','attributes','original_case','request_id','run_id','observed') if k in r}))
    bindings={}
    if a.service_inventory:
        import contract
        require(not a.inventory and rows and not streams,'use service binding only for formal service rows')
        for key,path in a.service_inventory:
            require(key and key not in bindings,'duplicate service inventory')
            packet,fp=contract.packet(Path(path),'inventory')
            require(packet['data']['knowledge'].get('static')!='conflict','inventory conflict')
            bindings[key]=sources['inventory:'+key]=fp
        require(set(bindings)=={row.get('service') for row in rows},'service binding coverage mismatch')
    for rec in rows:
        if not rec.get('replicate'):rec.pop('replicate')
    require(len(scope)<=1,'mixed measurement scopes')
    vs=obj.get('versions') or versions
    require(vs and (rows or streams) and not (rows and streams),'empty or mixed stream/service input')
    if len(vs)>1:require(obj.get('versions'),'supply versions in baseline-first order')
    summary=service(rows,vs);out=new(a.out,a.input)
    language={};md=['# 性能基线与统计分析']
    if rows:
        boundary=next(iter(scope))
        label={'request':'请求时延','service_reported':'服务记录的推理耗时','stream_client':'流式客户端时延'}.get(boundary,boundary)
        md.append(f'正式请求 {len(rows)} 次，统计 {len(summary["cases"])} 组样本。计时采用{label}。')
        if warm:md.append(f'另有 {warm} 次预热请求，已排除。')
        groups=[];details=[]
        for scenario in sorted({r['scenario'] for r in rows}):
            for workload in sorted({r['workload'] for r in rows if r['scenario']==scenario}):
                same=[r for r in rows if r['scenario']==scenario and r['workload']==workload]
                group=service(same,vs)['overall']
                for v in vs:
                    z=group['by'][v];values=[r['memory_mb'] for r in same if r['version']==v and r['memory_mb'] is not None]
                    label=workload[:15]
                    if all(r.get('input_digest')==workload for r in same):
                        ids=sorted(set(str(r['case']) for r in same))
                        durations={r.get('observed',{}).get('duration') for r in same}
                        label=', '.join(ids[:3])+('…' if len(ids)>3 else '')
                        if len(durations)==1 and None not in durations:label+=' · '+str(next(iter(durations)))+' 秒'
                    groups.append([scenario,label,v,group['n'],f(z['mean_s']),f(z['median_s']),f(z['quantiles'].get('0.95')),f(max(values,default=None),'.1f'),f(group['vs_baseline'].get(v),'.1%')])
                    details.append(dict(scenario=scenario,workload=workload,version=v,n=group['n'],max_memory_mb=max(values,default=None),**z))
        md.append(table(['场景','负载','版本','样本','均值 s','中位 s','P95 s','峰值 MB','相对基线降幅'],groups))
        summary['by_workload']=details
        if len(vs)>1:
            total=summary['overall']
            md.append('全样本按同一配对用例集合汇总，各组均值不作等权平均。')
            md.append(table(['版本','用例组数','平均耗时 s','累计耗时 s','相对基线降幅'],[[v,total['n'],f(total['by'][v]['mean_s']),f(total['by'][v]['total_s']),f(total['vs_baseline'].get(v),'.2%')] for v in vs]))
            md.append('按场景、用例、负载及重复编号配对。降幅以首个版本的同组累计耗时为分母。')
        if any(r[3]<20 for r in groups):md.append('不足 20 条有效样本的分组不报告 P95。')
    else:
        from language import language as calc
        (out/'stream.jsonl').write_text(''.join(json.dumps(s)+'\n' for s in streams))
        config=dict(model='未标注',attention='未标注',ffn='未标注',parallel='未标注',framework='未标注')
        config.update(obj.get('language',{}));config['trace']='stream.jsonl'
        require(not config.get('routing_trace'),'use S4 raw project for routing files')
        language=calc(dict(versions=vs,hardware=obj.get('hardware',dict(name='未标注',generation='未标注',cards=0)),language=config),out)
        md.append(table(['分组','成功','失败','首 token 均值 s','TPOT 中位 s','端到端中位 s','输出 token/s'],[[r['run'],r['n'],r['errors'],f(r['means'][0]),f(r['p']['tpot'][0]),f(r['p']['e2e'][0]),f(r['output_tps'])] for r in language['runs']]))
        md.append('吞吐量按首个请求开始至最后一个请求结束的墙钟时间统计。单 token 输出不计入 TPOT。')
    md.append(f'预热不计入正式样本，识别到预热 {warm} 条，另排除失败、编译或质量不合格记录 {excl} 条。端到端耗时不用于推断设备算子占比。')
    payload=dict(versions=vs,inventory_ref=ref,scope=next(iter(scope),'client_stream'),rows=rows,service=summary,language=language,
                 streams=streams,warmups=warm,excluded=excl,identity=obj.get('identity',{}))
    if bindings:payload['service_inventories']=bindings
    return publish(out,'S2',payload,sources,'\n\n'.join(md),a.measurement or obj.get('measurement_id'))
