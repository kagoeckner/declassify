#!/usr/bin/env python3
"""Build the conference-style PDF and editable DOCX from one Markdown source.

Requires reportlab==4.4.4, python-docx==1.2.0, installed Liberation Serif/Noto Sans
fonts, and pdftoppm for the DOCX figure previews. No network or cloud action.
"""
from __future__ import annotations

from html import escape
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess

from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String, Circle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, KeepTogether, FrameBreak

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SOURCE = HERE / 'declassify_cloud_computing_paper.md'
OUTPUT = REPO / 'assets/publications/declassify-cloud-computing-paper.pdf'
DOCX = REPO / 'assets/publications/declassify-cloud-computing-paper.docx'
FIGURES = HERE / 'figures'
W, H = 612, 792
MARGIN, GUTTER = 46.8, 18
COL = (W-2*MARGIN-GUTTER)/2
NAVY = colors.HexColor('#0A3255')
RED = colors.HexColor('#B21F2C')
INK = colors.HexColor('#172A3A')
MUTED = colors.HexColor('#5A6C79')
PALE = colors.HexColor('#EDF3F7')
LINE = colors.HexColor('#BCC9D2')
TITLE = 'declassify: A Cloud Prototype for Source-Grounded Records Review'
AUTHOR = 'Kyle Goeckner-Wald'


def register_fonts():
    serif = Path('/usr/share/fonts/truetype/liberation')
    sans = Path('/usr/share/fonts/truetype/noto')
    for name, filename in [('PaperSerif','LiberationSerif-Regular.ttf'),
                           ('PaperSerifBold','LiberationSerif-Bold.ttf'),
                           ('PaperSerifItalic','LiberationSerif-Italic.ttf'),
                           ('PaperSerifBoldItalic','LiberationSerif-BoldItalic.ttf')]:
        pdfmetrics.registerFont(TTFont(name, str(serif/filename)))
    pdfmetrics.registerFont(TTFont('NotoSans', str(sans/'NotoSans-Regular.ttf')))
    pdfmetrics.registerFont(TTFont('NotoSansBold', str(sans/'NotoSans-Bold.ttf')))
    pdfmetrics.registerFontFamily('PaperSerif',normal='PaperSerif',bold='PaperSerifBold',
                                 italic='PaperSerifItalic',boldItalic='PaperSerifBoldItalic')


def label(d, x, y, s, size=9.2, bold=False, color=INK, anchor='start'):
    d.add(String(x,y,s,fontName='NotoSansBold' if bold else 'NotoSans',
                 fontSize=size,fillColor=color,textAnchor=anchor))


def node(d, x, y, w, h, lines, fill=PALE):
    d.add(Rect(x,y,w,h,rx=4,ry=4,fillColor=fill,strokeColor=LINE,strokeWidth=.65))
    yy = y+h/2+(len(lines)-1)*5.6-3.1
    for i,s in enumerate(lines):
        name='NotoSansBold' if i == 0 else 'NotoSans'
        assert pdfmetrics.stringWidth(s,name,9.2) < w-8, (s,w)
        label(d,x+w/2,yy,s,bold=i==0,anchor='middle')
        yy -= 11.2


def arrow(d, x1, y1, x2, y2, color=NAVY):
    d.add(Line(x1,y1,x2,y2,strokeColor=color,strokeWidth=.8))
    import math
    angle=math.atan2(y2-y1,x2-x1)
    points=[x2,y2,x2-5*math.cos(angle-.45),y2-5*math.sin(angle-.45),
            x2-5*math.cos(angle+.45),y2-5*math.sin(angle+.45)]
    d.add(Polygon(points,fillColor=color,strokeColor=color))


def make_figures():
    figures={}
    d=Drawing(COL,278)
    d.add(Rect(5,3,COL-10,217,rx=6,ry=6,fillColor=colors.white,strokeColor=NAVY,strokeWidth=.9))
    label(d,12,207,'AWS EC2 — one host',bold=True,color=NAVY)
    node(d,60,239,130,33,['Browser','signed-in user'])
    node(d,63,164,124,35,['NGINX','HTTPS proxy'])
    arrow(d,125,238,125,201)
    label(d,134,224,'HTTPS 443',size=9)
    node(d,57,102,136,41,['FastAPI','identity + owner + source'])
    arrow(d,125,163,125,145)
    label(d,135,150,'private',size=9)
    node(d,10,20,110,48,['vLLM / Qwen','private inference','6 GiB cap'])
    node(d,133,20,107,48,['SQLite','app-owned file','persistent EBS'])
    arrow(d,91,101,65,70)
    arrow(d,159,101,186,70)
    label(d,12,81,'private API',size=9)
    label(d,184,81,'database',size=9)
    figures['architecture']=d

    d=Drawing(COL,226)
    rows=[['1  Create + sign in','Admin creates; regular user signs in'],
          ['2  Generate + record','Actual model reply + owner/source binding'],
          ['3  Logout','Later protected request returns 401'],
          ['4  Restart + return','Fresh sign-in retrieves same reply/source'],
          ['5  Revoke access','Open session: 401 · fresh login: 401']]
    for i,lines in enumerate(rows):
        y=186-i*44
        node(d,4,y,COL-8,34,lines)
        if i<4:arrow(d,COL/2,y-1,COL/2,y-8)
    figures['lifecycle']=d

    d=Drawing(COL,178)
    label(d,3,163,'App-to-model full response (seconds)',size=9.2,bold=True)
    left,bottom,top=34,39,143
    for value in [0,10,20,30]:
        yy=bottom+value/30*(top-bottom)
        d.add(Line(left,yy,COL-6,yy,strokeColor=LINE,strokeWidth=.45))
        label(d,left-7,yy-3,str(value),size=9,anchor='end')
    for xx,value,name in [(88,28.496528647,'Earlier request'),(190,4.371986122,'Later request')]:
        yy=bottom+value/30*(top-bottom)
        d.add(Line(xx,bottom,xx,yy,strokeColor=NAVY,strokeWidth=.7))
        d.add(Circle(xx,yy,3.2,fillColor=RED,strokeColor=RED))
        label(d,xx,yy+9,f'{value:.3f} s',size=9.2,bold=True,anchor='middle')
        label(d,xx,23,name,size=9,anchor='middle')
    label(d,COL/2,5,'Two observations; no fitted trend or average',size=9,anchor='middle')
    figures['observations']=d

    d=Drawing(COL,197)
    node(d,4,161,COL-8,31,['Shared host: 2 vCPU / 8 GiB'])
    node(d,4,51,116,88,['Inference','1 slot','6 GiB cap','Excess: HTTP 429'])
    node(d,130,51,116,88,['Credentials','2 slots','64 MiB each','about 128 MiB'])
    arrow(d,90,160,62,141)
    arrow(d,164,160,188,141)
    label(d,COL/2,27,'Separate process-local gates',size=9.2,anchor='middle')
    label(d,COL/2,10,'One worker; shared host resources',size=9.2,anchor='middle')
    figures['admission']=d

    FIGURES.mkdir(parents=True,exist_ok=True)
    for name,drawing in figures.items():
        renderPDF.drawToFile(drawing,str(FIGURES/f'{name}.pdf'))
        renderSVG.drawToFile(drawing,str(FIGURES/f'{name}.svg'))
        svg=FIGURES/f'{name}.svg'
        svg.write_text(svg.read_text().replace('font-family: NotoSansBold','font-family: Noto Sans, sans-serif; font-weight: bold')
                       .replace('font-family: NotoSans','font-family: Noto Sans, sans-serif'))
        subprocess.run(['pdftoppm','-r','300','-singlefile','-png',str(FIGURES/f'{name}.pdf'),
                        str(FIGURES/name)],check=True,capture_output=True)
    return figures


def parse():
    blocks=[]
    for chunk in re.split(r'\n\s*\n',SOURCE.read_text()):
        chunk=chunk.strip()
        if not chunk:continue
        if chunk.startswith('# '):continue
        if chunk.startswith(('Author:','Affiliation:','Course:','Date:')):continue
        if chunk.startswith('## '):blocks.append(('heading',chunk[3:]));continue
        match=re.fullmatch(r'!\[(.*?)\]\(figures/([\w-]+)\.svg\)',chunk,re.S)
        if match:blocks.append(('figure',(match[2],match[1])));continue
        blocks.append(('paragraph',' '.join(chunk.splitlines())))
    return blocks


def inline(s):
    s=escape(s)
    s=re.sub(r'\*\*(.*?)\*\*',r'<b>\1</b>',s)
    s=re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)',r'<i>\1</i>',s)
    def url(m):
        display=re.sub(r'([/?#._-])',lambda part:part[1]+'\u200b',m[0])
        return f'<link href="{m[0]}" color="#0A3255">{display}</link>'
    s=re.sub(r'https://[^\s<]+',url,s)
    s=s.replace('Available: <link','Available:<br/><link')
    return s


def page(canvas,doc):
    canvas.saveState()
    if doc.page == 1:
        title=Paragraph(TITLE,ParagraphStyle('title',fontName='NotoSansBold',fontSize=20,
                                            leading=25,alignment=TA_CENTER,textColor=NAVY))
        _,height=title.wrap(W-2*MARGIN,100)
        title.drawOn(canvas,MARGIN,750-height)
        canvas.setFont('NotoSansBold',11);canvas.setFillColor(INK)
        canvas.drawCentredString(W/2,750-height-20,AUTHOR)
        canvas.setFont('NotoSans',10)
        canvas.drawCentredString(W/2,750-height-36,'The Catholic University of America')
        canvas.drawCentredString(W/2,750-height-51,'CSC 510 — Fundamentals of Cloud Computing')
        canvas.setFont('NotoSans',9)
        canvas.drawCentredString(W/2,750-height-65,'Course project paper · December 12, 2026')
        canvas.setStrokeColor(RED);canvas.setLineWidth(1)
        canvas.line(MARGIN,625,W-MARGIN,625)
    else:
        canvas.setFont('NotoSans',8.5);canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN,764,'declassify · source-grounded cloud workflow')
        canvas.drawRightString(W-MARGIN,764,'CSC 510 · Fall 2026')
        canvas.setStrokeColor(LINE);canvas.setLineWidth(.4)
        canvas.line(MARGIN,756,W-MARGIN,756)
    canvas.setFont('NotoSans',8.5);canvas.setFillColor(MUTED)
    canvas.drawString(MARGIN,24,'Course project · fictional training records only')
    canvas.drawRightString(W-MARGIN,24,str(doc.page))
    canvas.restoreState()


def build_pdf(blocks,figures):
    doc=BaseDocTemplate(str(OUTPUT),pagesize=(W,H),title=TITLE,author=AUTHOR,
                        subject='CSC 510 cloud-computing course project',
                        leftMargin=MARGIN,rightMargin=MARGIN,topMargin=46,bottomMargin=45,
                        pageCompression=1)
    def frames(top):
        return [Frame(MARGIN+i*(COL+GUTTER),45,COL,top-45,
                      leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0,id=f'column{i}') for i in [0,1]]
    doc.addPageTemplates([PageTemplate(id='first',frames=frames(612),onPage=page,autoNextPageTemplate='body'),
                         PageTemplate(id='body',frames=frames(746),onPage=page)])
    body=ParagraphStyle('body',fontName='PaperSerif',fontSize=10,leading=12,
                        alignment=TA_JUSTIFY,firstLineIndent=10,spaceAfter=2.7,
                        textColor=INK,splitLongWords=True,allowWidows=0,allowOrphans=0)
    abstract=ParagraphStyle('abstract',parent=body,firstLineIndent=0,fontSize=10,leading=12,spaceAfter=5)
    heading=ParagraphStyle('heading',fontName='NotoSansBold',fontSize=10,leading=12.5,
                           alignment=TA_CENTER,textColor=NAVY,spaceBefore=10,spaceAfter=6,keepWithNext=True)
    caption=ParagraphStyle('caption',fontName='PaperSerif',fontSize=9.2,leading=10.9,
                           alignment=TA_LEFT,spaceBefore=4,spaceAfter=8,textColor=INK)
    reference=ParagraphStyle('reference',parent=body,fontSize=10,leading=11.8,
                             leftIndent=15,firstLineIndent=-15,spaceAfter=5,alignment=TA_LEFT)
    story=[];section=''
    for kind,value in blocks:
        if kind=='heading':
            section=value
            if section=='Abstract':continue
            story.append(Paragraph(escape(value.upper()),heading))
        elif kind=='figure':
            name,cap=value
            story.append(KeepTogether([Spacer(1,6),figures[name],Paragraph(inline(cap),caption)]))
        else:
            if section=='Abstract':
                prefix='<b>Abstract—</b>' if not value.startswith(('Keywords','Index Terms')) else ''
                story.append(Paragraph(prefix+inline(value),abstract))
            else:
                # Balance the final bibliography page for this fixed manuscript.
                if section=='References' and value.startswith('[17]'):
                    story.append(FrameBreak())
                story.append(Paragraph(inline(value),reference if section=='References' else body))
    doc.build(story)


def font_run(run,size=10,bold=False):
    run.font.name='Liberation Serif';run.font.size=Pt(size);run.bold=bold
    fonts=run._element.get_or_add_rPr().get_or_add_rFonts()
    for tag in ['ascii','hAnsi','eastAsia']:fonts.set(qn('w:'+tag),'Liberation Serif')
    run.font.color.rgb=RGBColor.from_string('172A3A')


def word_inline(p,s,size=10):
    for piece in re.split(r'(\*\*.*?\*\*)',s):
        bold=piece.startswith('**') and piece.endswith('**')
        font_run(p.add_run(piece[2:-2] if bold else piece),size,bold)


def build_docx(blocks):
    d=Document();d.core_properties.title=TITLE;d.core_properties.author=AUTHOR
    d.core_properties.created=datetime.now(timezone.utc)
    d.core_properties.modified=d.core_properties.created
    d.core_properties.subject='CSC 510 — Fundamentals of Cloud Computing, Fall 2026'
    for sec in d.sections:
        sec.page_width=Inches(8.5);sec.page_height=Inches(11)
        sec.top_margin=Inches(.58);sec.bottom_margin=Inches(.62)
        sec.left_margin=Inches(.65);sec.right_margin=Inches(.65)
        sec.header_distance=Inches(.2);sec.footer_distance=Inches(.2)
    for s in [TITLE,AUTHOR,'The Catholic University of America',
              'CSC 510 — Fundamentals of Cloud Computing','Course project paper · December 12, 2026']:
        p=d.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after=Pt(4)
        r=p.add_run(s);r.font.name='Noto Sans';r.font.size=Pt(19 if s==TITLE else 10.5)
        r.bold=s in [TITLE,AUTHOR];r.font.color.rgb=RGBColor.from_string('0A3255')
    sec=d.add_section(WD_SECTION.CONTINUOUS)
    cols=sec._sectPr.find(qn('w:cols'));cols.set(qn('w:num'),'2');cols.set(qn('w:space'),'360')
    footer=sec.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.RIGHT
    r=footer.add_run();r.font.name='Noto Sans';r.font.size=Pt(9)
    begin=OxmlElement('w:fldChar');begin.set(qn('w:fldCharType'),'begin')
    instruction=OxmlElement('w:instrText');instruction.text=' PAGE '
    separate=OxmlElement('w:fldChar');separate.set(qn('w:fldCharType'),'separate')
    cached=OxmlElement('w:t');cached.text='1'
    end=OxmlElement('w:fldChar');end.set(qn('w:fldCharType'),'end')
    r._r.extend((begin,instruction,separate,cached,end))
    section=''
    for kind,value in blocks:
        if kind=='heading':
            section=value
            if section=='Abstract':continue
            p=d.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next=True;p.paragraph_format.space_before=Pt(10)
            p.paragraph_format.space_after=Pt(5)
            r=p.add_run(value.upper());r.font.name='Noto Sans';r.font.size=Pt(10)
            r.font.color.rgb=RGBColor.from_string('0A3255');r.bold=True
        elif kind=='figure':
            name,cap=value;p=d.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next=True;p.paragraph_format.space_before=Pt(6)
            p.add_run().add_picture(str(FIGURES/f'{name}.png'),width=Inches(COL/72))
            p=d.add_paragraph();p.paragraph_format.space_after=Pt(8)
            word_inline(p,cap,9.2)
        else:
            p=d.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
            f=p.paragraph_format;f.line_spacing=1;f.space_after=Pt(2.7);f.widow_control=True
            if section not in ['Abstract','References']:f.first_line_indent=Pt(10)
            if section=='References':
                p.alignment=WD_ALIGN_PARAGRAPH.LEFT;f.left_indent=Pt(15);f.first_line_indent=Pt(-15);f.space_after=Pt(5)
            word_inline(p,('Abstract—' if section=='Abstract' and not value.startswith(('Keywords','Index Terms')) else '')+value,10)
    d.save(DOCX)


def main():
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    register_fonts();figures=make_figures();blocks=parse()
    build_pdf(blocks,figures);build_docx(blocks)
    print(OUTPUT);print(DOCX)


if __name__=='__main__':
    main()
