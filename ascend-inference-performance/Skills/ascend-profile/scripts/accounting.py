"""Generic, reviewable summaries. Information absent in input never becomes a zero measurement."""
from core import *
def partition(stages):
    sums={k:math.fsum(s[k] for s in stages) for k in ('ms','compute','exposed','idle')}
    guard(sums['ms']>0 and abs(sums['ms']-sums['compute']-sums['exposed']-sums['idle'])<1e-4,'invalid span budget')
    return dict(**sums,idle_ratio=sums['idle']/sums['ms'],idle_by_stage=[
        dict(ms=s['idle'],share=s['idle']/sums['idle'] if sums['idle'] else None,
             in_stage=s['idle']/s['ms'] if s['ms'] else None) for s in stages])
def slots(path):
    order=path['order']
    guard(len(order)==path['step_bounds'][1]-path['step_bounds'][0]+1,'bad step range')
    slots={}
    for i,name in enumerate(order,1):
        rows=slots.setdefault(name,[])
        if not rows or rows[-1][1]+1!=i:rows.append([i,i])
        else:rows[-1][1]=i
    return {k:'、'.join(str(a) if a==b else f'{a}–{b}' for a,b in seq) for k,seq in slots.items()}
def outline(book,kind,parts):
    from review import find
    rows=[];refs=[]
    if kind=='idles':
        alias,names,caption=parts
        names=names.split(',')
        q=book[alias]['accounting']
        guard(len(names)==len(q['idle_by_stage']),'one label per stage')
        def ratio(x):return format(x,'.2%') if x is not None else '—'
        for n,e in zip(names,q['idle_by_stage']):
            rows.append([n,f"{e['ms']:,.2f}",ratio(e['in_stage']),ratio(e['share'])])
        rows.append(['设备窗口',f"{q['idle']:,.2f}",ratio(q['idle_ratio']),'100%' if q['idle'] else '—'])
        refs=[alias+'/accounting']
        head=['阶段','空闲 ms','占该段时间','占全窗空闲'];width=[1.4,1,1,1]
    if kind=='pathmap':
        path,names,caption=parts
        p=find(book,path)
        runs=slots(p);labels=names.split(',')
        guard(len(runs)==len(labels),'one display name in order of first occurrence for each path')
        card=str(p['ranks'])
        guard(p['ranks']==len(p['rank_ids']) and len(set(p['rank_ids']))==p['ranks'],'rank identities')
        for label,(key,seq) in zip(labels,runs.items()):
            count=p['order'].count(key)
            guard(count==p['paths'][key]['n'],'branch count mismatch')
            rows.append([label,seq,count,card+'/'+card])
        refs=[path+'/order',path+'/rank_ids']
        head=['执行路径','命中步位（从 1 开始）','次数','一致卡数'];width=[1.5,3.4,.65,.8]
    if kind=='shortlist':
        base,caption,*lines=parts
        guard(len(lines)>0,'empty shortlist')
        head=['优化点与方法','局部差额 × 次数','请求秒数','占比','成本与风险'];width=[1.5,1.25,.78,.7,1.68]
        seen=set();order=[]
        for line in lines:
            key,method,cost=line.split('|')
            guard(key not in seen and method and cost,'duplicate or incomplete recommendation')
            seen.add(key)
            rec=book[key]
            guard(rec['formula'].split('~')[2]==base,'different request reference')
            e=rec['result']
            refs.extend(rec['refs'])
            order.append((e['net'],[method,format(1000*e['seconds_per_unit'],'.3g')+' ms × '+format(e['occurrences'],'g'),format(e['net'],'.4f'),format(e['share'],'.3%'),cost]))
        guard(len({book[key]['result']['mode']=='slope' for key in seen})==1,'separate unit sensitivity')
        rows=[r for value,r in sorted(order,key=lambda i:-i[0])]
    return dict(head=head,width=width,rows=rows,caption=caption),refs
def joint_table(book,fields):
    """One row per exact active set. No reconstruction of pair membership from aggregate sums."""
    from review import find
    caption,*columns=fields
    guard(caption.strip() and 0<len(columns)<=6,'use 1..6 measured slices')
    header=['同时暴露的通信类型'];refs=[];values=[]
    for cell in columns:
        key,label=cell.split('|')
        src=find(book,key)
        guard(label and 'shared_sets' in src,'raw active sets not collected; measure the original source')
        by={}
        for entry in src['shared_sets']:
            group=tuple(entry['families'])
            guard(len(group)>=2 and len(group)==len(set(group)) and entry['ms']>=0,'invalid active set')
            guard(group not in by,'repeated active set')
            by[group]=entry['ms']
        guard(math.isclose(math.fsum(by.values()),src['comm'].get('并发',0.),abs_tol=1e-6),'unclosed concurrent partition')
        values.append(by);header.append(label)
        refs.extend([key+'/shared_sets',key+'/comm'])
    combos=sorted(set().union(*values))
    rows=[[' ∩ '.join(members),*[format(by.get(members,0.),'.5f') for by in values]] for members in combos]
    rows.append(['并发合计',*[format(math.fsum(by.values()),'.5f') for by in values]])
    return dict(head=header,rows=rows,width=[2.2]+[1]*len(values),compact=len(rows)<9,
        caption=caption.rstrip('。')+'。单位 ms。按同卡未被计算覆盖时同时活跃的完整集合互斥统计。合计已计入通信暴露。'),refs

def ledger_pairs(book,fields,compact=False):
    """Horizontal alignment avoids repeating long per-operation tables."""
    from review import find
    family,caption,*pairs=fields
    guard(0<len(pairs)<=3,'compare one to three pairs at a time')
    head=['指标'];columns=[];refs=[];links=set()
    for entry in pairs:
        key,left,right=entry.split('|')
        delta=book[key];links.update(delta['traffic'][family]['links'])
        refs.append(key+'/traffic/'+family)
        for side,name in [('before',left),('after',right)]:
            head.append(name)
            path=delta[side]+'/family/'+family
            refs.append(path)
            source=find(book,delta[side])
            point=dict(find(book,path))
            if 'comm' in source and 'exposed' in source:
                parts=source['comm']
                guard(math.isclose(math.fsum(parts.values()),source['exposed'],abs_tol=1e-5),'nonexclusive traffic decomposition')
                refs.extend([delta[side]+'/comm',delta[side]+'/exposed'])
                point.update(solo_ms=parts.get(family,0),shared_ms=parts.get('并发',0))
            columns.append(point)
    def main(k):
        if k=='n':return '平均次数'
        if k.startswith('MB_'):return k[3:]+' 原值'
        return dict(duration='调用累计 ms',transit='传输累计 ms',wait='等待累计 ms',skew_ms='到达极差均值 ms',observed_start_range_ms='起点表观极差 ms',
                    observed_end_range_ms='终点表观极差 ms',centered_range_ms='去均值极差 ms',
                    wall='并集 ms',covered='计算覆盖率',exposed='本类暴露 ms',solo_ms='仅本类暴露 ms',shared_ms='多类并发暴露 ms')[k]
    rows=[]
    for k in ['n',*sorted(links),'duration','transit','wait','skew_ms','observed_start_range_ms','observed_end_range_ms','centered_range_ms','wall','covered','exposed','solo_ms','shared_ms']:
        if all(z.get(k) is None for z in columns):continue
        def val(t):
            if t is None:return '—'
            if k=='covered':return format(0. if abs(t)<.00005 else t,'.2%')
            if k=='n' and int(t)==t:return str(int(t))
            return format(0. if abs(t)<.005 else t,',.2f')
        rows.append([main(k)]+[val(t.get(k)) for t in columns])
    if compact:
        keep={'平均次数','等待累计 ms','传输累计 ms','并集 ms','计算覆盖率','本类暴露 ms','仅本类暴露 ms'}
        rows=[r for r in rows if r[0] in keep or r[0].endswith(' 原值')]
    note='。沿用采集字段 Transit Size(MB) 的数值，仅比较同口径流量。' if links else ''
    if not compact and any('observed_start_range_ms' in t for t in columns):
        note=note.rstrip('。')+'。表观极差为组内匹配均值，去均值项扣除每卡固定相对偏移，均不代表可消除等待。'
    if not compact and any('solo_ms' in t for t in columns):
        note=note.rstrip('。')+'。多类并发为全组共享值，不能逐表相加。'
    return dict(head=head,rows=rows,width=[1.45]+[1]*len(columns),caption=caption.rstrip('。')+note,
                compact=len(rows)<=18 and max(len(str(x)) for row in [head]+rows for x in row)<24),refs

def service_map(group,metric,per_row):
    """Compact raw pairs. Keep exactly one cell per distinct input identity."""
    guard(len(group['labels'])==2 and per_row in range(1,5),'select two service runs and 1..4 pairs per row')
    pos=group['metrics'].index(metric)
    observations=group['samples']
    count=len(observations)
    size=math.ceil(count/per_row);rows=[]
    index={(v[0][0]) for v in observations}
    unique=len(index)==count and all(len(s)<=12 and not s.startswith(('@','=','+','-')) and not re.search('[{}]',s) for s in index)
    columns=[s.split(' / ') for s in sorted(index)]
    fragment=None
    if not unique and columns and all(len(z)==len(columns[0]) for z in columns):
        fragment=next((j for j in range(len(columns[0])) if len({z[j] for z in columns})==count and all(len(z[j])<=12 and z[j] and not re.search('[{}]',z[j]) and z[j][0] not in '@=+-' for z in columns)),None)
    for i in range(size):
        row=[]
        for col in range(per_row):
            idx=i+size*col
            if idx>=count:row.extend(['','']);continue
            keys,x,y=observations[idx]
            display=keys[0] if unique else str(idx+1)
            if not unique and 1<len(keys)<=5:
                tag='·'.join(str(x) for x in keys[1:3])
                if fragment is not None:display=keys[0].split(' / ')[fragment]
                if len(tag)<=15 and not re.search('[{}]',tag):display+=' '+tag
            row.extend([display,f"{x[pos]:.2f} → {y[pos]:.2f}"])
        rows.append(row)
    return dict(head=(['样本键' if unique or fragment is not None else '键序号','基准 → 当前']*per_row),
                rows=rows,width=[.63 if unique else 1.22,1.7]*per_row)
def scope_grid(book):
    """List all current shapes with a corresponding trial signal, without assigning model meaning."""
    groups={}
    for name,trial in book.items():
        if not isinstance(trial,list) or not trial or not all(isinstance(r,dict) and 'signature' in r and 'samples' in r and 'replay' in r for r in trial):continue
        for j,row in enumerate(trial):
            for src in sorted(row['samples']):
                info=book[src]
                if 'weighted' not in info and info.get('query',{}).get('view')!='tuples':continue
                groups.setdefault((src,row['op']),[]).append(f'{name}/{j}/samples/{src}')
    return {f'fit{i}':dict(source=src,operator=k,matches=v) for i,((src,k),v) in enumerate(sorted(groups.items()))}
def cases(options,base,level,lines):
    """Conditional frontier for the same client budget; separate ranks by denominator."""
    guard(0<level<1 and lines,'choose a fractional sensitivity and at least one opportunity')
    rows=[];used=set();evidence=[];materials=[]
    for entry in lines:
        name,label,limit=entry.split('|')
        guard(name not in used and label.strip() and limit.strip(),'unique named candidates with risks')
        used.add(name);item=options[name]
        guard(item['formula'].split('~')[2]==base,'mixed request budgets')
        r=item['result']
        # Net savings include the explicit transfer factor and any incremental time.
        slope=r['mode']=='slope'
        savings=r['local']*(100*level if slope else 1)*r['pass_through']-r['extra_seconds']
        guard(savings<=r['base']+1e-8,'opportunity out of budget')
        per=r['seconds_per_unit']*(100000 if slope else 1000)
        shown=format(per,'.5g')+' × '+format(r['occurrences'],'.5g')
        basis=('局部降 '+format(level,'.2%') if slope else '理想情景' if r['mode']=='ceiling' else '差额传递')
        if r['pass_through']!=1 or r['extra_seconds']:
            basis+=f" × {r['pass_through']:.2%} − {r['extra_seconds']:.5g} s"
        else:basis+='（全传，无新增）'
        rows.append((savings,[label,basis,shown,f"{savings:.4f}",f"{savings/r['base']:.3%}",limit]))
        materials.append(dict(name=name,baseline=r['base'],seconds=savings,ratio=savings/r['base'],mechanism=r['mode'],per_ms=per,n=r['occurrences']))
        evidence.extend(item['refs'])
    guard(len({t['baseline'] for t in materials})==1,'baseline identity has inconsistent seconds')
    return dict(head=['干预方案','测算条件','单次 ms × 次数','条件净省 s','占基准','难度与限制'],
                rows=[x[1] for x in sorted(rows,key=lambda r:-r[0])],width=[1.35,1.15,1.25,.75,.78,1.6]),evidence,materials

def crossover(terms,options):
    """Rate needed by each unit sensitivity to match a measured local delta on the same request."""
    direct=[t for t in terms if t['mechanism']=='transfer' and t['seconds']>0]
    if not direct:return []
    anchor=max(direct,key=lambda x:x['seconds'])
    checks=[]
    for term in terms:
        if term['mechanism']!='slope':continue
        r=options[term['name']]['result']
        effect=r['local']*r['pass_through']
        rate=(anchor['seconds']+r['extra_seconds'])/(100*effect) if effect else None
        checks.append(dict(name=term['name'],anchor=anchor['name'],benchmark_s=anchor['seconds'],
            gross_per_point_s=effect,required_fraction=rate,within_unit=rate is not None and rate<=1))
    return checks

def recount(ranks,labels,targets,fixed):
    """Project counts of each exact input signature from observed repeated intervals."""
    projected=defaultdict(list);per_rank=[]
    for r in ranks:
        full=Counter()
        for op,shape,dtype,layout,k,n,ms in r['shapes']:full[op,shape,dtype,layout]+=n
        runs=[{tuple(row[:-1]):row[-1] for row in step['signature_counts']} for step in r['steps']]
        varying=Counter()
        for z in runs[fixed:]:varying.update(z)
        keep={k:n-varying[k] for k,n in full.items()}
        guard(all(k in keep for k in varying) and min(keep.values(),default=0)>=0,'unreconciled shape counts')
        per_rank.append((full,runs,keep))
    n_by=Counter(targets[fixed:])
    for key in sorted(set.union(*(set(full) for full,seq,keep in per_rank))):
        n0=st.fmean(keep.get(key,0) for full,seq,keep in per_rank)
        unit={label:st.fmean(row.get(key,0) for full,seq,keep in per_rank for i,row in enumerate(seq) if i>=fixed and labels[i]==label) for label in n_by}
        expected=n0+sum(unit[g]*n for g,n in n_by.items())
        sequence=[st.fmean(seq[i].get(key,0) for full,seq,keep in per_rank) for i in range(fixed)]
        projected[key[0]].append(dict(signature=list(key),retained=n0,prefix_calls=sequence,outside_calls=n0-sum(sequence),observed=st.fmean(full.get(key,0) for full,seq,keep in per_rank),
                per_path=unit,expected=expected,counts=dict(n_by)))
    return {k:sorted(v,key=lambda z:-z['expected']) for k,v in projected.items()}

def sensitivity(ranks,labels,target,fixed,projection):
    """Counterfactual only. Never fill missing paths or silently replace the standard ranking."""
    details=[]
    for i,side in ((0,'first'),(len(labels)-1,'last')):
        if i<fixed or len(labels)<3:continue
        name=labels[i]
        if labels[fixed:].count(name)!=1:continue
        repeats=target[fixed:].count(name)
        if repeats<2:continue
        # The target might finish on a different branch. Count all its non-edge occurrences.
        copies=repeats-int(target[0 if side=='first' else -1]==name and (side=='first' or len(target)>fixed))
        if not copies:continue
        state=[]
        for r in ranks:
            counts=[{tuple(x[:4]):x[4] for x in t['signature_counts']} for t in r['steps']]
            totals=Counter();times=Counter()
            for op,shape,prec,layout,k,n,t in r['shapes']:
                totals[op,shape,prec,layout]+=n; times[op,shape,prec,layout]+=t
            state.append((counts,totals,times))
        for op,rows in projection.items():
            for row in rows:
                key=tuple(row['signature']);shifts=[];cost=[];signs=set()
                for vals,tot,ms in state:
                    other={obs.get(key,0) for j,obs in enumerate(vals) if i!=j}
                    if len(other)!=1:break
                    delta=other.pop()-vals[i].get(key,0)
                    if not delta or not tot[key]:break
                    shifts.append(delta*copies);signs.add(delta>0)
                    cost.append(delta*copies*ms[key]/tot[key])
                if len(shifts)!=len(state) or len(signs)!=1:continue
                details.append(dict(boundary=side,path=name,interior_copies=copies,signature=list(key),
                  baseline_calls=row['expected'],alternative_calls=row['expected']+st.fmean(shifts),
                  change_calls=st.fmean(shifts),change_ms=st.fmean(cost)))
    return sorted(details,key=lambda v:-abs(v['change_ms']))

def scope_rows(device,paths,labels):
    """Only compare scales when the time unit has been declared by the field itself."""
    field=paths.get('duration_field','')
    unit=field.lower().split('_')[-1]
    if unit not in ('s','us','ns','ms') or 'paths' not in paths:return []
    mult={'ms':1.,'us':1e-3,'ns':1e-6,'s':1000.}[unit]
    result=[]
    for label in dict.fromkeys(labels):
        group=paths['paths'].get(label)
        if not group:continue
        vals=[r['ms'] for r,k in zip(device['iterations'],labels) if k==label]
        center=st.fmean(vals);avg=group['avg']*mult
        if avg<=0:continue
        result.append(dict(label=label,n=len(vals),device_ms=center,device_min_ms=min(vals),device_max_ms=max(vals),
            field=field,target_n=group['n'],target_ms=avg,target_low_ms=group['lo']*mult,target_high_ms=group['hi']*mult,
            ratio=center/avg,disjoint=min(vals)>group['hi']*mult or max(vals)<group['lo']*mult))
    return result

def conservation(book,items):
    from review import find
    caption,*pairs=items
    guard(caption and pairs,'provide title and alias|case')
    refs=[];rows=[]
    for pair in pairs:
        alias,label=pair.split('|')
        rec=book[alias];refs.append(alias+'/delta')
        x,y=[find(book,rec[k]) for k in ('before','after')]
        for part in ('compute','exposed','idle','ms'):
            refs.extend([rec[k]+'/'+part for k in ('before','after')])
        before=[x[k] for k in ('compute','exposed','idle','ms')]
        after=[y[k] for k in ('compute','exposed','idle','ms')]
        for a in (before,after):guard(abs(sum(a[:3])-a[3])<1e-5,'invalid step budget')
        keep=(before[-1]-after[-1])/(before[0]-after[0]) if before[0]>after[0]+1e-7 else None
        fmt=lambda b:f"{b:.3f}"
        rows.append([label]+[fmt(a)+' → '+fmt(b) for a,b in zip(before,after)]+[f"{keep:.2%}" if keep is not None else '—'])
    return dict(head=['对照','计算','通信暴露','空闲','区间总时','保留率'],rows=rows,width=[1.2,1.35,1.2,1.1,1.35,.8],
       caption=caption.rstrip('。')+'。前 → 后，单位 ms。保留率为总时节省除以计算节省。计算未缩短时不定义。'),refs

def joined(book,fields):
    key,stage,index,title=fields
    seq=book[key]['spread'][int(stage)]['join_views'][int(index)]
    guard(int(stage)>=0 and int(index)>=0 and title,'select an observed group, stage and title')
    rows=[]
    for count,t in enumerate(seq['rounds'],1):
        rows.append([str(count)]+[f"{t[m]:.3f}" for m in ('high_ms','low_ms','excess_ms')])
    rows.append(['累计']+[f"{sum(x[m] for x in seq['rounds']):.3f}" for m in ('high_ms','low_ms','excess_ms')])
    ms=seq['conditional_ms'];op=seq['op'];a,b=[len(seq[s+'_ids']) for s in ('high','low')]
    caption=title.rstrip('。')+f"。按 {op} 调用数分组，多任务组 {a} 卡，少任务组 {b} 卡。末端同时完成且额外时长均来自等待时，差额 × {b}/{a+b} 为 {ms:.3f} ms。"
    return dict(head=['同组次序','多任务组均时 ms','少任务组均时 ms','少减多 ms'],rows=rows,
        width=[.75,1.3,1.3,1],compact=len(rows)<=10,caption=caption),[key+'/spread/'+stage+'/join_views/'+index]

def mix_audit(book,fields):
    key,top,caption=fields
    d=book[key];w=d['weight_terms'];ranked=d['weighted'];top=int(top)
    guard(top>0 and ranked and caption,'need weighted terms, title and a positive top count')
    labels=list(w['counts']);fixed=w['terms']['fixed']
    unit=[w['terms']['path:'+k] for k in labels];counts=[w['counts'][k] for k in labels]
    names=[v['op'] for v in ranked[:top]]
    total=math.fsum(v['ms'] for v in ranked)
    rows=[]
    def pack(label,ops):
        def sumk(q):return math.fsum(q.get(op,0.) for op in ops)
        base=sumk(fixed);costs=[sumk(t) for t in unit]
        combined=math.fsum(v['ms'] for v in ranked if v['op'] in ops)
        guard(math.isclose(base+sum(x*n for x,n in zip(costs,counts)),combined,abs_tol=.0001),'projection mismatch')
        if len(counts)>3:
            costs=[sum(x*n for x,n in zip(costs,counts))]
        return [label]+[f'{v:.3f}' for v in (base,*costs,combined)]+[f'{combined/total:.2%}']
    remaining={x['op'] for x in ranked}-set(names)
    rows.extend(pack(name,{name}) for name in names)
    if remaining:rows.append(pack('其余核',remaining))
    rows.append(pack('合计',remaining|set(names)))
    header=[f'每次 × {n}' for n in counts] if len(counts)<=3 else ['全部路径加权']
    fields='、'.join(k.replace('|','·')+' × '+str(n) for k,n in zip(labels,counts))
    title=caption.rstrip('。')+'。单位 ms，固定项含迭代区外及保留前缀。'+('路径依次为 '+fields+'。' if labels else '')+'占比按非通信核重算总量。'
    return dict(head=['类型','固定项',*header,'加权累计','占比'],rows=rows,width=[1.85,1,*[1]*len(header),1,.7],
        compact=len(rows)<=10,caption=title),[key+'/weight_terms',key+'/weighted']

def drift_table(book,fields):
    key,top,caption=fields
    z=book[key]['edge_test'];items=z['exceptions'];top=int(top)
    guard(top>0 and items and caption,'need observed boundary exceptions')
    grouped=defaultdict(list)
    for t in items:grouped[t['signature'][0]].append(t)
    groups=sorted(grouped,key=lambda op:-math.fsum(abs(x['change_ms']) for x in grouped[op]))
    def row(name,records):
        return [name,str(len(records))]+[f"{math.fsum(t[f] for t in records):.3f}" for f in ('baseline_calls','alternative_calls','change_ms')]
    table=[row(name,grouped[name]) for name in groups[:top]]
    if len(groups)>top:table.append(row('其余类型',[t for name in groups[top:] for t in grouped[name]]))
    table.append(row('合计',items))
    title=caption.rstrip('。')+'。仅列受边界假设影响的签名，按各卡全窗签名均价换算，变化为替代减原估计。'
    return dict(head=['类型','签名数','原估次数','替代次数','变化 ms'],rows=table,width=[1.8,.65,.9,.9,.9],
        compact=len(table)<=10,caption=title),[key+'/edge_test']

def dispatch_table(book,fields):
    alias,caption,*names=fields
    track=book[alias]['stages']
    guard(caption and len(track)==len(names),'provide one short stage name per interval')
    rows=[]
    for phase,tag in zip(track,names):
        d=phase.get('dispatch')
        guard(d is not None,'missing correlation, do not infer host cost')
        n=[d[k] for k in ('before_call','in_call','returned','unknown')]
        guard(abs(sum(n)-phase['idle'])<1e-5,'dispatch partition does not close')
        rows.append([tag,*[f'{a:.2f}' for a in (phase['idle'],*n)],
            f"{d['returned']/phase['idle']:.1%}" if phase['idle'] else '—'])
    return dict(head=['阶段','空闲','调用前','调用中','返回后','未知','返回后占比'],rows=rows,
                width=[1.4,.9,.85,.8,.9,.75,1],compact=len(rows)<=10,
                caption=caption.rstrip('。')+'。按下一次可关联的主机调用划分空闲，单位 ms。返回后占该段空闲的比例不能视为可回收量。'),[alias+'/stages']

def switch_table(book,fields):
    import design
    tag,uid,caption,*keys=fields
    tests=book[tag]['cases']
    a=design.get(tests,uid)
    others=[]
    for b in tests:
        if b is a:continue
        try:design.eligible(a,b)
        except ValueError:continue
        others.append(b)
    guard(0<len(others)<=4 and keys,'select one base with one to four eligible variants')
    cols=[a,*others]
    guard(len({c['path']['leader'] for c in cols})==1,'incompatible principal rank')
    def value(col,k):
        mode,field=k.split(':',1)
        if mode in ('finish','handoff','outside'):
            guard('extra_offset' in col and 'extra_span' in col,'missing output-side record')
            start=col['extra_offset'];stop=start+col['extra_span']
            begin=col['events'][field]['first'] if mode!='outside' else 0
            guard(math.isfinite(stop) and stop>=start>=begin,'incompatible clocks or reversed interval')
            if mode=='finish':return stop-begin
            if mode=='handoff':
                difference=start-col['events'][field]['last']
                guard(difference>=0,'overlapping output is not a serial handoff')
                return difference
            total=col['request'][field]
            guard(type(total) in (int,float) and math.isfinite(total) and total>=stop,'output not inside request or units differ')
            return total-stop
        if mode=='local':
            return col['events'][field]['union_s']
        if mode=='gap':
            left,right=field.split('>')
            return col['events'][right]['first']-col['events'][left]['first']
        if mode=='span':
            left,right=field.split('>')
            return col['events'][right]['last']-col['events'][left]['first']
        if mode in ('hi','median','avg'):return col['metrics'][field][mode]
        guard(mode=='request' and type(col['request'][field]) in (float,int),'response seconds field')
        return col['request'][field]
    rows=[];refs=[tag+'/cases/'+str(tests.index(col)) for col in cols]
    for key in keys:
        name,path=key.split('|');vals=[value(col,path) for col in cols]
        rows.append([name,format(vals[0],'.5f')]+[f"{v:.5f} ({vals[0]-v:+.5f})" for v in vals[1:]])
    return dict(head=['范围','基准 '+uid[:5]]+['变体 '+t['uid'][:5] for t in others],rows=rows,
       width=[1.4,1]+[1.6]*len(others),compact=len(rows)<=12,
       caption=caption.rstrip('。')+'。原始秒数，括号内为基准减变体。主执行者与跨卡最大值分列，嵌套项不相加。'),refs

def thresholds(group,metric):
    fields=list(group['overall'][metric].get('targets',{}))
    if not fields:return None
    idx=group['metrics'].index(metric)
    groups=defaultdict(list)
    for i,(key,x,y) in enumerate(group['samples']):
        entry=group['target_values'][i]
        groups[tuple((entry[0][k],entry[1][k]) for k in fields)].append((x[idx],y[idx]))
    rows=[]
    for cut,values in groups.items():
        for k,(a,b) in zip(fields,cut):
            fmt=lambda t:'—' if t is None else f'{t:.6g}'
            passes=lambda i,u:'—' if u is None else str(sum(v[i]<=u for v in values))
            rows.append([k,str(len(values)),fmt(a) if a==b else fmt(a)+' → '+fmt(b),passes(0,a),passes(1,b)])
    return dict(head=['门槛','配对数','上限','基准通过','当前通过'],width=[1.3,.65,1.32,.8,.8],rows=rows,compact=len(rows)<=10,
         caption=metric+'。按每对样本的门槛组合分组，原值不超过上限计通过。门槛变化列两值，不同目标不可直接比较。各门槛的样本数不相加。')
