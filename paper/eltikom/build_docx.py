"""Build the Jurnal ELTIKOM .docx from manuscript.md into the official template.

Usage (repo root):  ~/venvs/bzd-paper/bin/python paper/eltikom/build_docx.py
Inputs : paper/eltikom/manuscript.md, paper/numbers.tex, paper/figures/out/*.png,
         paper/eltikom/template-eltikom-rev-31-jan-2026.docx (unmodified copy of poliban/...)
Output : paper/eltikom/out/manuscript-eltikom.docx (generated, not committed)
Every measured value comes from numbers.tex; a macro that expands to \\pending{...} is
rendered as a red highlighted [PENDING ...] marker, and [TODO ...] is highlighted yellow.
"""
import copy, re, sys
from pathlib import Path
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
PAPER = HERE.parent
TEMPLATE = HERE / "template-eltikom-rev-31-jan-2026.docx"
OUT = HERE / "out" / "manuscript-eltikom.docx"
FIGS = PAPER / "figures" / "out"
FULL_W, HALF_W = Cm(16.0), Cm(9.0)


# ---------------------------------------------------------------- numbers.tex
def load_numbers():
    raw = {}
    for line in (PAPER / "numbers.tex").read_text().splitlines():
        m = re.match(r"\\newcommand\{\\(\w+)\}\{(.*)\}\s*(%.*)?$", line.strip())
        if m:
            raw[m.group(1)] = m.group(2)

    resolving: set[str] = set()

    def resolve(name):
        if name in resolving:
            raise ValueError(f"cyclic macro reference at {name}")
        resolving.add(name)
        value = re.sub(r"\\(\w+)\{\}",
                       lambda m: resolve(m.group(1)) if m.group(1) in raw else m.group(0),
                       raw[name])
        resolving.remove(name)
        return value

    nums = {}
    for name in raw:
        val = resolve(name)
        pm = re.match(r"\\pending\{(.*)\}$", val)
        if pm:
            nums[name] = ("pending", "[PENDING " + latex_to_text(pm.group(1)) + "]")
        else:
            nums[name] = ("ok", latex_to_text(val))
    return nums


def latex_to_text(v):
    v = v.replace("{,}", ",").replace("\\%", "%").replace("\\textasciitilde ", "~")
    v = v.replace("~", "\u00a0").replace("--", "\u2013").replace("$'$", "\u2032").replace("$\\geq$", "\u2265")
    v = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", v)
    return v.replace("{", "").replace("}", "").replace("$", "")


# ---------------------------------------------------------------- manuscript.md
def parse_manuscript():
    text = (HERE / "manuscript.md").read_text()
    lines = [l for l in text.splitlines() if not l.startswith("%")]
    blocks, cur = {}, None
    for l in lines:
        m = re.match(r"^:: (\w+)\s*$", l)
        if m:
            cur = m.group(1); blocks[cur] = []; continue
        if cur:
            blocks[cur].append(l)
    return {k: "\n".join(v).strip() for k, v in blocks.items()}


def paragraphs(body):
    """Split a block into items: ('h1'|'h2'|'h3', text), ('p', text), ('fig', name, size, cap),
    ('tab', key, caption, rows)."""
    items, buf, lines, i = [], [], body.splitlines(), 0
    def flush():
        if buf:
            items.append(("p", " ".join(x.strip() for x in buf))); buf.clear()
    while i < len(lines):
        l = lines[i]
        if not l.strip():
            flush(); i += 1; continue
        m = re.match(r"^(#{1,3}) (.*)$", l)
        if m:
            flush(); items.append((f"h{len(m.group(1))}", m.group(2).strip())); i += 1; continue
        m = re.match(r"^\[FIG ([\w-]+) \| (full|half) \| (.*)\]$", l)
        if m:
            flush(); items.append(("fig", m.group(1), m.group(2), m.group(3))); i += 1; continue
        m = re.match(r"^\[TAB (\w+) \| (.*)\]$", l)
        if m:
            flush(); rows = []; i += 1
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")]); i += 1
            items.append(("tab", m.group(1), m.group(2), rows)); continue
        buf.append(l); i += 1
    flush()
    return items


# ---------------------------------------------------------------- inline rendering
class Ctx:
    def __init__(self, nums, refs):
        self.nums, self.refs = nums, refs
        self.cite_order, self.fig_no, self.tab_no = [], {}, {}
        self.missing = set()

    def cite(self, keys):
        out = []
        for k in keys:
            if k not in self.refs:
                self.missing.add("ref:" + k)
            if k not in self.cite_order:
                self.cite_order.append(k)
            out.append(f"[{self.cite_order.index(k) + 1}]")
        return ", ".join(out)


TOKEN = re.compile(r"(\^[^^]+\^|\{\{\w+\}\}|\[@[^\]]+\]|\{fig:[\w-]+\}|\{tab:\w+\}|\*\*[^*]+\*\*|\*[^*]+\*|\[TODO[^\]]*\])")


def add_runs(par, text, ctx, size=None):
    for part in TOKEN.split(text):
        if not part:
            continue
        kind, val = "plain", part
        if part.startswith("{{"):
            name = part[2:-2]
            if name not in ctx.nums:
                ctx.missing.add("num:" + name); kind, val = "pending", f"[MISSING {name}]"
            else:
                st, val = ctx.nums[name]; kind = "pending" if st == "pending" else "plain"
        elif part.startswith("[@"):
            val = ctx.cite([k.strip().lstrip("@") for k in part[1:-1].split(";")])
        elif part.startswith("{fig:"):
            val = f"Figure {ctx.fig_no.setdefault(part[5:-1], None) or '?'}"
        elif part.startswith("{tab:"):
            val = f"Table {ctx.tab_no.setdefault(part[5:-1], None) or '?'}"
        elif part.startswith("**"):
            kind, val = "bold", part[2:-2]
        elif part.startswith("*") and len(part) > 2:
            kind, val = "italic", part[1:-1]
        elif part.startswith("[TODO"):
            kind = "todo"
        elif part.startswith("^") and part.endswith("^") and len(part) > 2:
            kind, val = "super", part[1:-1]
        r = par.add_run(val)
        if size:
            r.font.size = size
        if kind == "bold":
            r.bold = True
        elif kind == "italic":
            r.italic = True
        elif kind == "pending":
            r.font.highlight_color = WD_COLOR_INDEX.YELLOW; r.font.color.rgb = RGBColor(0xC0, 0, 0)
        elif kind == "todo":
            r.font.highlight_color = WD_COLOR_INDEX.YELLOW
        elif kind == "super":
            r.font.superscript = True


def set_text(par, text, ctx):
    # remove every run-level child (runs, hyperlinks, fields), keep paragraph properties
    for child in list(par._element):
        if child.tag != qn("w:pPr"):
            par._element.remove(child)
    add_runs(par, text, ctx)


def delete_par(par):
    par._element.getparent().remove(par._element)


def set_borders(table):
    tblPr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge, sz in [("top", 8), ("bottom", 8), ("insideH", 2)]:
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:color"), "000000")
        b.append(e)
    tblPr.append(b)


# ---------------------------------------------------------------- build
def main():
    nums = load_numbers()
    B = parse_manuscript()
    refs = {}
    for l in B["REFERENCES"].splitlines():
        m = re.match(r"^@(\w+): (.*)$", l.strip())
        if m:
            refs[m.group(1)] = m.group(2)
    ctx = Ctx(nums, refs)
    body = paragraphs(B["BODY"] if "BODY" in B else "")
    # The body is everything between KEYWORDS and BACKMATTER (headings live in KEYWORDS block tail).
    kw_lines = B["KEYWORDS"].split("\n", 1)
    keywords, main_body = kw_lines[0], (kw_lines[1] if len(kw_lines) > 1 else "")
    body = paragraphs(main_body)

    # pre-number figures and tables in order of placement (template: Figure 1, Table 1)
    for it in body:
        if it[0] == "fig":
            ctx.fig_no[it[1]] = len(ctx.fig_no) + 1
        if it[0] == "tab":
            ctx.tab_no[it[1]] = len(ctx.tab_no) + 1

    d = docx.Document(str(TEMPLATE))
    P = d.paragraphs
    find = lambda style, start=0: next(i for i, p in enumerate(P) if i >= start and p.style.name == style)

    # front matter
    set_text(P[find("Title")], B["TITLE"].upper(), ctx)
    ia = find("Author Name"); set_text(P[ia], B["AUTHORS"], ctx)
    affil = [x for x in B["AFFIL"].splitlines() if x.strip()]
    set_text(P[ia + 1], affil[0], ctx)
    if len(affil) > 1:
        set_text(P[ia + 2], affil[1], ctx)
    else:
        delete_par(P[ia + 2])
    email_i = next(i for i, p in enumerate(P) if p.text.strip().startswith("e-mail"))
    set_text(P[email_i], B["EMAIL"], ctx)
    abs_i = next(i for i, p in enumerate(P) if p.style.name == "Abstract" and p.text.strip() != "ABSTRACT")
    set_text(P[abs_i], " ".join(B["ABSTRACT"].split()), ctx)
    set_text(P[find("IndexTerms")], keywords, ctx)

    # remove the template body (Introduction .. Attachment text) and its example equation table
    start = find("Heading 1")
    ai = next(i for i, p in enumerate(P) if p.style.name == "Reference Head" and p.text.strip() == "Attachment")
    anchor = P[ai + 2]  # first back-matter heading (AI declaration)
    for p in P[start:ai + 2]:
        delete_par(p)
    for t in d.tables:
        t._element.getparent().remove(t._element)

    def new_par(style, text=None, align=None):
        np_ = anchor.insert_paragraph_before("", style=style)
        if text is not None:
            add_runs(np_, text, ctx)
        if align is not None:
            np_.alignment = align
        return np_

    for it in body:
        k = it[0]
        if k in ("h1", "h2", "h3"):
            new_par({"h1": "Heading 1", "h2": "Heading 2", "h3": "Heading 3"}[k], it[1])
        elif k == "p":
            new_par("Text", it[1])
        elif k == "fig":
            name, size, cap = it[1], it[2], it[3]
            img = FIGS / f"{name}.png"
            if not img.exists():
                ctx.missing.add("fig:" + name); new_par("Text", f"[TODO figure {name} missing]"); continue
            pp = new_par("Normal", align=WD_ALIGN_PARAGRAPH.CENTER)
            pp.paragraph_format.keep_with_next = True
            pp.add_run().add_picture(str(img), width=FULL_W if size == "full" else HALF_W)
            new_par("Figure Caption", f"Figure {ctx.fig_no[name]}. {cap}")
        elif k == "tab":
            key, cap, rows = it[1], it[2], it[3]
            new_par("Table Title", f"Table {ctx.tab_no[key]}").paragraph_format.keep_with_next = True
            new_par("Table Title", cap).paragraph_format.keep_with_next = True
            t = d.add_table(rows=len(rows), cols=len(rows[0]))
            set_borders(t)
            for ri, row in enumerate(rows):
                for ci, cell in enumerate(row):
                    cp = t.cell(ri, ci).paragraphs[0]
                    add_runs(cp, cell, ctx, size=Pt(8))
                    cp.paragraph_format.space_after = Pt(0)
                    if ri == 0:
                        for r in cp.runs:
                            r.bold = True
            anchor._element.addprevious(t._tbl)
            new_par("Text", "")

    # back matter: fill the template's headings by name, drop ones we have no text for
    back = {}
    cur = None
    for l in B["BACKMATTER"].splitlines():
        m = re.match(r"^## (.*)$", l)
        if m:
            cur = m.group(1).strip(); back[cur] = []
        elif cur and l.strip():
            back[cur].append(l.strip())
    P = d.paragraphs
    drop = []
    for i, p in enumerate(P):
        if p.style.name == "Reference Head" and p.text.strip() in back:
            txt = " ".join(back[p.text.strip()])
            if txt == "[REMOVE]":  # optional template section the authors leave out
                drop += [P[i], P[i + 1]]
            else:
                set_text(P[i + 1], txt, ctx)
    for p in drop:
        delete_par(p)

    # references: replace guidance text and the example list
    P = d.paragraphs
    ri = next(i for i, p in enumerate(P) if p.style.name == "Reference Head" and p.text.strip() == "References")
    examples = [p for p in P[ri + 1:]]
    tail_anchor = examples[-1]
    uncited = [k for k in refs if k not in ctx.cite_order]
    for k in ctx.cite_order:
        np_ = tail_anchor.insert_paragraph_before("", style="references")
        add_runs(np_, refs.get(k, f"[TODO missing reference {k}]"), ctx)
    for p in examples:
        delete_par(p)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(OUT))
    words = sum(len(x[1].split()) for x in body if x[0] == "p")
    pend = sum(1 for v in nums.values() if v[0] == "pending")
    print(f"wrote {OUT}")
    print(f"body words ~{words}; figures {len(ctx.fig_no)}; tables {len(ctx.tab_no)}; "
          f"references cited {len(ctx.cite_order)}; uncited {uncited}; pending macros defined {pend}")
    if ctx.missing:
        print("MISSING:", sorted(ctx.missing)); sys.exit(1)


if __name__ == "__main__":
    main()
