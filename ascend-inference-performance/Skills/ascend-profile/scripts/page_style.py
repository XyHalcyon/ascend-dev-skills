"""One source of values for text, charts, tables and appendices."""
from pathlib import Path
from collections import defaultdict
from docx import Document
from docx.shared import Cm,Pt,RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.style import WD_STYLE_TYPE
from figures import Figure

NAVY='173F59';TEAL='007B78';SLATE='425F74'
def el(tag,**attrs):
    x=OxmlElement('w:'+tag)
    for k,v in attrs.items():x.set(qn('w:'+k),str(v))
    return x
def fmt(v,n=2):return '—' if v is None else f'{v:,.{n}f}'
def pct(x,n=2):return '—' if x is None else f'{x:.{n}%}'
def style(d):
    sec=d.sections[0]
    sec.page_width=Cm(21);sec.page_height=Cm(29.7)
    sec.left_margin=sec.right_margin=Cm(2);sec.top_margin=Cm(2.05);sec.bottom_margin=Cm(2.2);sec.footer_distance=Cm(1.1)
    for k,size,color in [('Normal',10.5,'1D3548'),('Title',23,NAVY),('Heading 1',18,NAVY),('Heading 2',13,TEAL),('说明',9,SLATE),('数据',9,NAVY)]:
        s=d.styles[k] if k in d.styles else d.styles.add_style(k,WD_STYLE_TYPE.PARAGRAPH)
        s.font.name='Arial';s.font.size=Pt(size);s.font.color.rgb=RGBColor.from_string(color)
        s._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'微软雅黑')
        f=s.paragraph_format;f.space_before=Pt(9 if k=='Heading 2' else 0);f.space_after=Pt(0 if k=='数据' else 6);f.line_spacing=1.15 if k=='数据' else 1.19
    f=sec.footer.paragraphs[0];f.style='说明';f.alignment=WD_ALIGN_PARAGRAPH.RIGHT
    f.add_run('推理性能分析     /     ');f._p.append(el('fldSimple',instr='PAGE'))
    d.core_properties.author='Performance Engineering'
def table(d,heads,rows,width=None):
    t=d.add_table(rows=0,cols=len(heads));t.autofit=False;t.alignment=WD_TABLE_ALIGNMENT.CENTER
    width=width or [1]*len(heads)
    for c,w in zip(t.columns,width):c.width=Cm(17*w/sum(width))
    pad=el('tblCellMar')
    for k in ['top','bottom','left','right']:pad.append(el(k,w=62,type='dxa'))
    t._tbl.tblPr.append(pad)
    for i,vs in enumerate([heads]+list(rows)):
        if len(vs)!=len(heads):raise ValueError('table columns')
        r=t.add_row();pr=r._tr.get_or_add_trPr();pr.append(el('cantSplit'))
        if not i:pr.append(el('tblHeader'))
        for j,(c,v) in enumerate(zip(r.cells,vs)):
            c.width=t.columns[j].width;c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            c._tc.get_or_add_tcPr().append(el('shd',fill=NAVY if not i else ('EAF2F6' if i%2 else 'F6F9FB')))
            p=c.paragraphs[0];p.style='数据';p.paragraph_format.keep_with_next=i==0
            a=p.add_run(str(v));a.bold=not i
            if not i:a.font.color.rgb=RGBColor.from_string('FFFFFF')
            if j and len(str(v))<14:p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    return t
