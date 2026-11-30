"""Reader preview of the thesis (NOT the UoM layout): converts thesis/*.tex to a PDF with reportlab.
Red items stay red. Official formatting needs a real TeX compile (Overleaf)."""
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, PageBreak,
                                Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parent.parent / 'thesis'
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / 'Thesis_Preview.pdf'
FONTS = Path(r'C:\Windows\Fonts')
for name, fn in (('T', 'times.ttf'), ('T-B', 'timesbd.ttf'), ('T-I', 'timesi.ttf'),
                 ('T-BI', 'timesbi.ttf'), ('M', 'cour.ttf')):
    pdfmetrics.registerFont(TTFont(name, str(FONTS / fn)))
pdfmetrics.registerFontFamily('T', normal='T', bold='T-B', italic='T-I', boldItalic='T-BI')

body = ParagraphStyle('b', fontName='T', fontSize=11, leading=16, alignment=4, spaceAfter=7)
h1 = ParagraphStyle('h1', fontName='T-B', fontSize=17, leading=21, spaceAfter=14, spaceBefore=6)
h2 = ParagraphStyle('h2', fontName='T-B', fontSize=13, leading=17, spaceBefore=10, spaceAfter=6)
h3 = ParagraphStyle('h3', fontName='T-BI', fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4)
eqs = ParagraphStyle('eq', fontName='T-I', fontSize=11, leading=15, alignment=1, spaceAfter=8, spaceBefore=4)
small = ParagraphStyle('s', parent=body, fontSize=9, leading=12)
centre = ParagraphStyle('c', parent=body, alignment=1)

NL = chr(10)
BS = chr(92)


def parse_bib(path):
    out = {}
    text = path.read_text(encoding='utf-8')
    for m in re.finditer(r'@(\w+)\{([^,]+),(.*?)' + NL + r'\}', text, re.S):
        fields = {}
        for k, v in re.findall(r'(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\d+)', m.group(3)):
            fields[k.lower()] = re.sub(r'[{}]', '', v).strip()
        out[m.group(2)] = fields
    return out


BIB = parse_bib(ROOT / 'references.bib')
CITE_ORDER = []


def cite_no(key):
    if key not in CITE_ORDER:
        CITE_ORDER.append(key)
    return CITE_ORDER.index(key) + 1


MATH = {BS + 'mathbf': '', BS + 'mathcal': '', BS + 'big': '', BS + 'Big': '', BS + 'mid': '|',
        BS + 'in': '∈', BS + 'mu': 'μ', BS + 'hat': '^', BS + 'ge': '≥', BS + 'le': '≤',
        BS + 'sum': 'Σ', BS + 'alpha': 'α', BS + 'sigma': 'σ', BS + 'cap': '∩', BS + 'neq': '≠',
        BS + 'emptyset': '∅', BS + 'min': 'min', BS + 'lVert': '‖', BS + 'rVert': '‖',
        BS + 'lceil': '⌈', BS + 'rceil': '⌉', BS + 'cdot': '·', BS + 'times': '×',
        BS + 'left': '', BS + 'right': '', BS + 'ldots': '…', BS + 'quad': '  ',
        BS + 'theta': 'θ', BS + 'lambda': 'λ', BS + 'arabic': ''}


def math(s):
    s = re.sub(BS * 2 + r'frac\{([^{}]*)\}\{([^{}]*)\}', r'(\1)/(\2)', s)
    s = re.sub(BS * 2 + r'text\{([^{}]*)\}', r'\1', s)
    for k in sorted(MATH, key=len, reverse=True):
        s = s.replace(k, MATH[k])
    s = re.sub(r'_\{([^{}]*)\}', r'<sub>\1</sub>', s)
    s = re.sub(r'_(\w)', r'<sub>\1</sub>', s)
    s = re.sub(r'\^\{([^{}]*)\}', r'<super>\1</super>', s)
    s = re.sub(r'\^(\w)', r'<super>\1</super>', s)
    s = s.replace(BS * 2, '<br/>').replace('&amp;', ' ')
    return s.replace('{', '').replace('}', '').replace(BS, '')


def inline(s):
    s = re.sub(r'(?<!' + BS * 2 + r')%.*', '', s)
    s = re.sub(BS * 2 + r'label\{[^}]*\}', '', s)
    s = re.sub(r'\$([^$]+)\$', lambda m: '\0' + math(escape(m.group(1))) + '\1', s)
    s = escape(s).replace('\0', '<i>').replace('\1', '</i>')

    def cites(m):
        return '[' + ', '.join(str(cite_no(k.strip())) for k in m.group(1).split(',')) + ']'
    s = re.sub(BS * 2 + r'cite[pt]?\{([^}]*)\}', cites, s)
    s = re.sub(BS * 2 + r'(?:eqref|ref)\{([^}]*)\}', lambda m: '(' + m.group(1).split(':')[-1] + ')', s)
    arg = r'\{((?:[^{}]|\{[^{}]*\})*)\}'
    for _ in range(4):
        s = re.sub(BS * 2 + 'redtext' + arg, r'<font color="red">\1</font>', s)
        s = re.sub(BS * 2 + 'todo' + arg, r'<font color="red">[TODO: \1]</font>', s)
        s = re.sub(BS * 2 + r'abbr(?:\[[^\]]*\])?\{([^{}]*)\}\{([^{}]*)\}', r'\1 (\2)', s)
        s = re.sub(BS * 2 + '(?:textit|emph)' + arg, r'<i>\1</i>', s)
        s = re.sub(BS * 2 + 'textbf' + arg, r'<b>\1</b>', s)
        s = re.sub(BS * 2 + 'texttt' + arg, r'<font name="M" size="9.5">\1</font>', s)
        s = re.sub(BS * 2 + 'footnote' + arg, r' (\1)', s)
    s = s.replace('~', ' ').replace('``', '“').replace("''", '”').replace('---', '—').replace('--', '–')
    s = re.sub(BS * 2 + r'([%&_#$])', r'\1', s)
    s = re.sub(BS * 2 + r'[a-zA-Z]+\*?(\[[^\]]*\])?', '', s)
    return s.replace('{', '').replace('}', '')


class Doc(BaseDocTemplate):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        fr = Frame(2.5 * cm, 2.2 * cm, A4[0] - 5 * cm, A4[1] - 4.4 * cm, id='f')
        self.addPageTemplates([PageTemplate(id='p', frames=[fr], onPage=self.foot)])

    def foot(self, c, d):
        c.setFont('T', 9)
        c.drawCentredString(A4[0] / 2, 1.2 * cm, str(d.page))

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name in ('h1', 'h2'):
            self.notify('TOCEntry', (0 if f.style.name == 'h1' else 1, f.getPlainText(), self.page))


HEAD = re.compile(BS * 2 + r'(chapter|unNumChapter|section|subsection|subsubsection|appendiceC)\*?(?:\[[^\]]*\])?\{(.*)\}\s*$')
SKIP = re.compile(BS * 2 + r'(begin|end)\{(itemize|enumerate|table|center|references|abstractpage|appendices|document|cases)\*?\}'
                  r'|' + BS * 2 + r'(centering|uomnote|hline|bibliography|startContent|maketitle|small|footnotesize)')


def convert(tex):
    out, buf = [], []

    def flush():
        if buf:
            t = inline(' '.join(buf)).strip()
            if t:
                out.append(Paragraph(t, body))
            buf.clear()

    tex = re.sub(BS * 2 + r'input\{[^}]*\}', '', tex)
    lines = tex.split(NL)
    i = 0
    while i < len(lines):
        l = lines[i].strip()
        i += 1
        m = HEAD.match(l)
        if m:
            flush()
            kind, title = m.groups()
            title = title.split('}{')[0]
            style = {'chapter': h1, 'unNumChapter': h1, 'appendiceC': h1, 'section': h2}.get(kind, h3)
            if kind in ('chapter', 'unNumChapter', 'appendiceC'):
                out.append(PageBreak())
            out.append(Paragraph(inline(title), style))
            continue
        if re.match(BS * 2 + r'begin\{(equation|align)', l):
            flush()
            blk = []
            while i < len(lines) and not re.match(BS * 2 + r'end\{(equation|align)', lines[i].strip()):
                blk.append(lines[i])
                i += 1
            i += 1
            txt = re.sub(BS * 2 + r'label\{[^}]*\}', '', ' '.join(blk))
            out.append(Paragraph(math(escape(txt)), eqs))
            continue
        if l.startswith(BS + 'begin{tabular'):
            flush()
            rows = []
            while i < len(lines) and not lines[i].strip().startswith(BS + 'end{tabular'):
                r = lines[i].strip().replace(BS + 'hline', '').strip()
                if r:
                    r = r.rstrip(BS).strip()
                    rows.append([Paragraph(inline(c.strip()), small) for c in r.split('&')])
                i += 1
            i += 1
            if rows:
                n = max(len(r) for r in rows)
                rows = [r + [''] * (n - len(r)) for r in rows]
                t = Table(rows, colWidths=[(A4[0] - 5 * cm) / n] * n, repeatRows=1)
                t.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), .4, '#888888'),
                                       ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                                       ('BACKGROUND', (0, 0), (-1, 0), '#eeeeee')]))
                out += [t, Spacer(1, 8)]
            continue
        m = re.match(BS * 2 + r'caption(?:\[[^\]]*\])?\{(.*)\}', l)
        if m:
            flush()
            out.append(Paragraph('<b>' + inline(m.group(1)) + '</b>', small))
            continue
        m = re.match(BS * 2 + r'item\s*(.*)', l)
        if m:
            flush()
            buf.append('• ' + m.group(1))
            flush()
            continue
        if SKIP.match(l):
            flush()
            continue
        if not l:
            flush()
            continue
        buf.append(l)
    flush()
    return out


def macro(main, name):
    m = re.search(BS * 2 + name + r'\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}', main)
    return m.group(1) if m else ''


def main():
    mt = (ROOT / 'main.tex').read_text(encoding='utf-8')
    title = ParagraphStyle('t', parent=h1, fontSize=20, leading=26, alignment=1)
    story = [Spacer(1, 3 * cm), Paragraph(inline(macro(mt, 'title')), title), Spacer(1, 1 * cm),
             Paragraph('Dissertation submitted for the degree of ' + inline(macro(mt, 'degree')), centre),
             Paragraph(inline(macro(mt, 'degreemonth')) + ' ' + inline(macro(mt, 'degreeyear')), centre),
             Spacer(1, 1.2 * cm),
             Paragraph('Student: 239151N, <font color="red">name as in registration documents</font>', centre),
             Paragraph('Supervisor: Dr Buddhika Karunarathne', centre), Spacer(1, 2 * cm),
             Paragraph('<font color="red">READER PREVIEW. Not the official University of Moratuwa layout. '
                       'Red text marks missing or unverified items. Compile thesis/main.tex on Overleaf '
                       'for the formatted version.</font>', centre)]
    ab = re.search(BS * 2 + r'begin\{abstractpage\}(.*?)' + BS * 2 + r'end\{abstractpage\}', mt, re.S)
    story += [PageBreak(), Paragraph('Abstract', h1)] + (convert(ab.group(1)) if ab else [])
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle('t0', fontName='T-B', fontSize=11, leading=16),
                       ParagraphStyle('t1', fontName='T', fontSize=10, leading=14, leftIndent=18)]
    story += [PageBreak(), Paragraph('Contents', h1), toc]
    for tag in re.findall(BS * 2 + r'input\{((?:chapters|appendices)/[^}]*)\}', mt):
        p = ROOT / (tag + '.tex')
        if p.exists():
            story += convert(p.read_text(encoding='utf-8'))
    story += [PageBreak(), Paragraph('References', h1)]
    for n, k in enumerate(CITE_ORDER, 1):
        b = BIB.get(k, {})
        venue = b.get('journal') or b.get('booktitle') or b.get('howpublished') or b.get('institution') or ''
        txt = '[%d] %s. %s. %s, %s.%s' % (n, escape(b.get('author', '?').replace(' and ', '; ')),
                                         escape(b.get('title', k)), escape(venue), b.get('year', ''),
                                         (' doi:' + b['doi']) if b.get('doi') else '')
        story.append(Paragraph(txt, small))
    Doc(str(OUT), pagesize=A4, title='Thesis preview').multiBuild(story)
    print('written', OUT, 'refs', len(CITE_ORDER))


main()
