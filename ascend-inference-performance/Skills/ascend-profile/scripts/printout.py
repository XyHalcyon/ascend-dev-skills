"""Render only reviewed blocks. No analytical wording or operation selectors."""
from core import *
from page_style import style,table,Figure,Cm,Pt,Document,qn,el
from docx.shared import RGBColor
def render(draw,out):
    d=Document();style(d);md=[];i=0
    if Path('/System/Library/Fonts/Supplemental/Arial Unicode.ttf').exists():
        for key in ['Normal','Title','Heading 1','Heading 2','Heading 3','说明','数据']:
            fonts=d.styles[key]._element.get_or_add_rPr().rFonts
            if fonts is not None:
                for theme in ['eastAsiaTheme','asciiTheme','hAnsiTheme']:
                    fonts.attrib.pop(qn('w:'+theme),None)
                for region in ['eastAsia','ascii','hAnsi']:
                    fonts.set(qn('w:'+region),'Arial Unicode MS')
    for kind,size,pad in [('Normal',17,5),('说明',14,4),('数据',13,0)]:
        pf=d.styles[kind].paragraph_format;pf.line_spacing=Pt(size);pf.space_after=Pt(pad)
    first=True;before=False
    for block,(cmd,z,refs,inputs) in enumerate(draw):
        if cmd=='page':
            # Explicit hard break only when a separate sheet is actually required.
            before=z.strip()=='force'
            continue
        if cmd in ('title','h1','h2','h3'):
            n=0 if cmd=='title' else int(cmd[1:])
            p=d.add_heading(z,n);p.paragraph_format.keep_with_next=True
            if not n:
                # Approximate mixed-script width in ems. Keep short titles on one line.
                em=sum(.58 if ord(c)<128 else 1.03 for c in z)
                size=max(16,min(22,445/max(1,em)))
                for r in p.runs:r.font.size=Pt(size)
            if before:p.paragraph_format.page_break_before=True
            elif n==1 and not first:p.paragraph_format.space_before=Pt(12)
            first=False
            before=False;md.append('#'*(n+1)+' '+z)
        if cmd in ('p','note'):
            p=d.add_paragraph(z,'说明' if cmd=='note' else 'Normal')
            p.paragraph_format.widow_control=True
            if len(z)<240:p.paragraph_format.keep_together=True
            if block==len(draw)-1:
                p.paragraph_format.keep_together=True
                if block and draw[block-1][0]=='p' and len(draw[block-1][1])<140:
                    d.paragraphs[-2].paragraph_format.keep_with_next=True
            md.append(z)
        if cmd=='plot':
            t=z['type'];args=list(z['args'])
            guard(t in {'versions','ranking','replay','formula','request_mix','pipeline','ranks','paths','breakdown','roof_groups'},'plot type')
            if t=='ranks' and isinstance(args[0],dict):
                rows=args[0]['ranks']
                prefix=z.get('prefix',False)
                order=z.get('partition',[[i] for i in range(len(rows[0]['stages']))])
                guard(len(order)==len(args[1]) and all(order) and sum(order,[])==list(range(len(rows[0]['stages']))),'invalid display groups')
                def bands(r):
                    return [[sum(r['stages'][i]['parts'][j] for i in ids) for j in range(3)] for ids in order]
                if prefix:guard(all(x['pre_ms']>=0 and 'origin_duration' in x['timing'] for x in rows),'missing origin')
                emph=z.get('highlight')
                def row(r):
                    phases=bands(r)
                    before=[r['pre_ms']] if prefix else []
                    if emph:
                        guard(prefix and len(emph)==2,'highlight requires origin and label')
                        e=r['first'][emph[0]]
                        stop=r['pre_ms']+sum(phases[0])
                        guard(r['pre_ms']<=e['offset_ms']+1e-6 and e['offset_ms']+e['duration']<=stop+1e-6 and phases[0][1]>=e['exposed'],'event outside opening stage')
                        before.append(e['exposed'])
                        phases[0][1]-=e['exposed']
                    return ('卡 '+str(r['rank']),before,phases)
                args[0]=list(map(row,rows))
                args.extend([prefix,None,emph[1] if emph else None])
            if t=='breakdown':guard(len(args[1])<=(4 if len(args)>2 and args[2] else 6),'too many bands')
            fig=getattr(Figure(),t)(*args)
            numbered=t!='formula'
            if numbered:i+=1
            file='fig-%02d.png'%i if numbered else f'eq-{len(md)}.png'
            caption=(f'图 {i}　' if numbered else '')+z.get('caption','')
            (out/file).write_bytes(fig.getvalue())
            d.add_picture(fig,width=Cm(15.55 if t=='ranks' and Path(__file__).with_name('profile_depth.py').exists() else 17))
            d.paragraphs[-1].alignment=1
            pf=d.paragraphs[-1].paragraph_format;pf.line_spacing=1.;pf.space_before=Pt(5);pf.keep_with_next=True
            if t=='ranking' and '非通信' not in caption:
                caption=caption.rstrip('。')+'。分母为对应口径的非通信核累计时间，不含空闲。'
            if caption:d.add_paragraph(caption,'说明').alignment=1
            md.append(f'![{caption}]({file})')
        if cmd in ('grid','table'):
            head=z['head'];rows=z['rows']
            if block and draw[block-1][0] in ('grid','table') and not z.get('caption'):
                # Adjacent native tables are otherwise merged in some Word readers.
                spacer=d.add_paragraph().paragraph_format
                spacer.space_before=Pt(0);spacer.space_after=Pt(0);spacer.line_spacing=Pt(5);spacer.keep_with_next=True
            if cmd=='grid':rows=[[r[k] for k in z['keys']] for r in rows]
            if z.get('caption'):
                pp=d.add_paragraph(z['caption'],'说明');pp.paragraph_format.keep_with_next=True;md.append(z['caption'])
            t=table(d,head,rows,z.get('width'))
            if (len(rows)<=5 and sum(max(len(str(x)) for x in row) for row in rows)<200) or z.get('compact',False):
                for tr in t.rows[:-1]:
                    for cell in tr.cells:cell.paragraphs[0].paragraph_format.keep_with_next=True
            if len(rows)>=3:
                for cell in t.rows[1].cells:
                    for para in cell.paragraphs:para.paragraph_format.keep_with_next=True
            if len(rows)>=2:
                for cell in t.rows[-2].cells:
                    for para in cell.paragraphs:para.paragraph_format.keep_with_next=True
            for x,y,a,b in z.get('merge',[]):
                tz=t.cell(x,y).merge(t.cell(a,b))
                for p in list(tz.paragraphs)[1:]:
                    if not p.text:p._p.getparent().remove(p._p)
            for j in range(1,z.get('header_rows',1)):
                t.rows[j]._tr.get_or_add_trPr().append(el('tblHeader'))
                for u in t.rows[j].cells:
                    for p in u.paragraphs:
                        p.paragraph_format.keep_with_next=True
                        for b in p.runs:b.bold=True
            cell=lambda v:str(v).replace('|',r'\|').replace('\n','<br>')
            md.append('\n'.join('| '+' | '.join(map(cell,v))+' |' for v in [head,['---']*len(head),*rows]))
    d.save(out/'report.docx')
    (out/'report.md').write_text('\n\n'.join(md)+'\n')
