"""Word documents: written in a small Markdown dialect, built with python-docx.

Two ways in (create_document), both quick to answer:
- content: the model writes the text into the tool call; built in well
  under a second. For short documents, or text already in the conversation.
- brief: a stronger model (assistant.reasoning_models) drafts the document
  in the background, about a minute, and jarvis.py announces it when it's
  saved (core/background.py). The conversation never waits on the writing.

Equations become native, editable Word equations: LaTeX -> MathML
(latex2mathml) -> Office Math through Office's own MML2OMML.XSL. Where
Office isn't installed they're drawn as pictures with matplotlib's
mathtext. Charts are drawn with matplotlib from numbers in the text.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from core import background
from core.config import Config, known_folders, path_is_allowed
from skills.registry import boolean, integer, obj, s

_cfg = Config()
_reg = None                             # the registry, for the user's words this turn

FORMAT = """\
# Section, ## Subsection, ### Sub-subsection (the title is added for you)
Paragraphs with **bold**, *italic*, `code` and inline maths in LaTeX, $E = mc^2$.
- bullets, or 1. numbered steps (indent two spaces for a sub-item)
Table: caption  <- on the line just above a | pipe | table | with a header row
$$ a display equation in LaTeX $$  <- on its own line, numbered automatically
```figure then JSON then ```  <- a figure JARVIS computes, e.g. {"kind": "stress", "problem": "caliper", "material": "Ti-6Al-4V", "caption": "..."}.
   kind: design_space, topology, stress, thermal, convergence or render3d (a real 2D topology optimisation; problem: caliper, bracket, cantilever, bridge or mbb; optional volume_fraction, load_n, thickness_mm), or flowchart ({"steps": [...], "loop_back": [from, to]})
![Figure caption](C:\\full\\path\\to\\picture.png) for a picture file that exists
```chart then JSON {"type": "line|bar|scatter|pie|hist", "title": "...", "x": [...], "series": {"name": [numbers]}, "xlabel": "...", "ylabel": "..."} then ```  <- real numbers only
```python (or any language) for code, then ```
> a note or quotation
\\newpage for a page break"""

DRAFTER = """You write documents for {user}; your text is saved straight into Word. \
Write the whole document in this format and nothing else: no preamble, no closing \
remarks, no title (it is added for you), no ``` around the whole thing.

{fmt}

How to write:
- Write as an expert in the subject and a precise technical writer: structured, \
concrete and complete. Define every variable in an equation. Use tables for \
parameters, specifications and comparisons, numbered steps for procedures.
- Illustrate with ```figure blocks: JARVIS computes them (a real topology \
optimisation and its stress, thermal and convergence results, the design space with \
its loads, a 3D view, flowcharts), so they are true for the model they state. For an \
engineering design document use four to six, typically: a workflow flowchart, the \
design space, the optimised topology, its stress map, and thermal, convergence or 3D \
where they fit. Use the same problem, material and volume fraction in all of them. \
Put every number a figure depends on into its spec (load_n, volume_fraction, \
thickness_mm, material), and state no number in a caption that isn't in its spec.
- Never leave an empty figure slot, ![caption](): every figure is computed or omitted.
- Never invent data. Draw a ```chart only of numbers the brief gives, or that you \
state in a table of this document. Label targets and estimates as such.
- Unless the brief says otherwise, the length is {length}."""

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_OFFICE_XSL = [
    r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL",
    r"C:\Program Files (x86)\Microsoft Office\root\Office16\MML2OMML.XSL",
    r"C:\Program Files\Microsoft Office\Office16\MML2OMML.XSL",
    r"C:\Program Files (x86)\Microsoft Office\Office16\MML2OMML.XSL",
    "/Applications/Microsoft Word.app/Contents/Resources/mathml2omml.xsl",
]
_xslt = None
_xslt_tried = False
_xslt_lock = threading.Lock()
_convert_lock = threading.Lock()    # a background draft can build alongside a quick one

# "$5 and $10" is money, not maths: the maths must start and end on a
# non-space character.
_INLINE = re.compile(r"(\*\*[^*\n]+\*\*|\*(?=\S)[^*\n]+?\*|`[^`\n]+`"
                     r"|\$(?=\S)[^$\n]+?(?<=\S)\$)")
_LIST = re.compile(r"^(\s*)([-*+\u2022]|\d+[.)])\s+(.*)$")


# ---------------------------------------------------------------------------
# Equations
def equation_converter():
    """Office's MathML -> Office Math stylesheet, loaded once; None when
    Office or latex2mathml is missing (equations then become pictures)."""
    global _xslt, _xslt_tried
    with _xslt_lock:
        if not _xslt_tried:
            _xslt_tried = True
            path = _cfg.get("documents.equation_converter") or next(
                (p for p in _OFFICE_XSL if Path(p).is_file()), None)
            if path:
                try:
                    import latex2mathml.converter  # noqa: F401
                    from lxml import etree
                    _xslt = etree.XSLT(etree.parse(str(path)))
                except Exception as e:
                    print(f"   [documents] equations will be pictures: {e}")
        return _xslt


def _omml(latex: str, display: bool):
    """LaTeX as an Office Math element (oMathPara for display, oMath
    inline), or None if it can't be converted."""
    xslt = equation_converter()
    if xslt is None:
        return None
    try:
        from latex2mathml.converter import convert
        from lxml import etree

        with _convert_lock:
            root = xslt(etree.fromstring(convert(latex.strip()))).getroot()
    except Exception:
        return None
    if root is None:
        return None
    if root.tag == f"{{{M_NS}}}oMathPara":
        inner = root.find(f"{{{M_NS}}}oMath")
        return root if display else inner
    if display:
        para = etree.Element(f"{{{M_NS}}}oMathPara")
        para.append(root)
        return para
    return root


def _media_dir() -> Path:
    d = _cfg.data_dir / "charts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _math_png(latex: str) -> Path:
    from matplotlib.figure import Figure

    fig = Figure(figsize=(0.01, 0.01))
    fig.text(0, 0, f"${latex}$", fontsize=15)
    out = _media_dir() / f"equation_{time.time_ns()}.png"
    fig.savefig(out, dpi=200, bbox_inches="tight", pad_inches=0.03, transparent=True)
    return out


# ---------------------------------------------------------------------------
# Charts (also used by skills/data_science.py)
def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:40].lower()


def chart_png(spec: dict, out_dir: Path | None = None) -> Path:
    """Draw a chart from {"type", "title", "x", "series": {name: values},
    "xlabel", "ylabel"} and return the PNG. Raises ValueError on bad data."""
    from matplotlib.figure import Figure

    kind = str(spec.get("type") or "line").lower()
    x = spec.get("x")
    series = spec.get("series")
    if not series and spec.get("y") is not None:
        series = {spec.get("ylabel") or "value": spec["y"]}
    if not isinstance(series, dict) or not series:
        raise ValueError('a chart needs "series": {"name": [numbers]}')
    series = {str(k): [float(v) for v in vals] for k, vals in series.items()}
    names = list(series)
    fig = Figure(figsize=(7, 4), dpi=150)
    ax = fig.subplots()
    if kind == "pie":
        vals = series[names[0]]
        ax.pie(vals, labels=[str(v) for v in (x or names)][:len(vals)],
               autopct="%1.0f%%", startangle=90)
        ax.axis("equal")
    elif kind in ("hist", "histogram"):
        for n in names:
            ax.hist(series[n], bins=spec.get("bins") or "auto",
                    alpha=0.7 if len(names) > 1 else 1.0, label=n)
    elif kind == "bar":
        count = len(series[names[0]])
        labels = [str(v) for v in (x or range(1, count + 1))]
        width = 0.8 / len(names)
        for i, n in enumerate(names):
            bars = ax.bar([j - 0.4 + width * (i + 0.5) for j in range(len(series[n]))],
                          series[n], width, label=n)
            ax.bar_label(bars, fmt="%g", fontsize=7, padding=2)   # values readable in print
        ax.set_xticks(range(count))
        ax.set_xticklabels(labels, rotation=30 if max(map(len, labels)) > 6 else 0,
                           ha="right" if max(map(len, labels)) > 6 else "center")
    elif kind == "scatter":
        for n in names:
            ax.scatter(x if x else range(len(series[n])), series[n], s=18, label=n)
    else:
        for n in names:
            ys = series[n]
            ax.plot(x if x else range(1, len(ys) + 1), ys,
                    marker="o" if len(ys) <= 30 else None, label=n)
    ax.set_title(str(spec.get("title") or ""))
    if kind != "pie":
        ax.set_xlabel(str(spec.get("xlabel") or ""))
        ax.set_ylabel(str(spec.get("ylabel") or ""))
        ax.grid(alpha=0.3)
        if len(names) > 1:
            ax.legend()
    fig.tight_layout()
    out = (out_dir or _media_dir()) / f"{_slug(str(spec.get('title') or 'chart')) or 'chart'}_{time.time_ns()}.png"
    fig.savefig(out)
    return out


# ---------------------------------------------------------------------------
def _usual_maths(text: str) -> str:
    """Some models write maths as \\( x \\) and \\[ x \\] whatever they're told
    (31 Dec: raw LaTeX all over a draft). Code is left alone."""
    out = []
    for i, piece in enumerate(re.split(r"(^```.*?^```)", text, flags=re.S | re.M)):
        if i % 2 == 0:
            piece = re.sub(r"\\\[(.+?)\\\]", lambda m: f"$$ {' '.join(m[1].split())} $$", piece, flags=re.S)
            piece = re.sub(r"\\\((.+?)\\\)", lambda m: f"${m[1].strip()}$", piece)
        out.append(piece)
    return "".join(out)


class _Builder:
    """Turns the dialect into Word content, appended to `doc`."""

    def __init__(self, doc, start: dict | None = None):
        from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Emu, Inches, Pt, RGBColor

        self.doc = doc
        self.Align, self.VAlign = WD_ALIGN_PARAGRAPH, WD_CELL_VERTICAL_ALIGNMENT
        self.OxmlElement, self.qn = OxmlElement, qn
        self.Emu, self.Inches, self.Pt, self.RGBColor = Emu, Inches, Pt, RGBColor
        start = start or {}
        self.n_fig = start.get("figures", 0)
        self.n_tab = start.get("tables", 0)
        self.n_eq = start.get("equations", 0)
        self.counts = {"sections": 0, "tables": 0, "equations": 0, "figures": 0, "charts": 0,
                       "pictures": 0, "figure slots": 0}
        self.warnings: list[str] = []
        self._numbers = [0, 0, 0]
        self._temp: list[Path] = []

    # ---- the parser ----------------------------------------------------
    def render(self, text: str) -> None:
        lines = _usual_maths(text.replace("\r\n", "\n")).split("\n")
        para: list[str] = []
        caption = None
        i = 0

        def flush():
            if para:
                self._paragraph(" ".join(para))
                para.clear()

        while i < len(lines):
            line = lines[i]
            st = line.strip()
            if st.startswith("```"):
                flush()
                lang, block = st[3:].strip().lower(), []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    block.append(lines[i])
                    i += 1
                i += 1
                if lang == "chart":
                    self._chart("\n".join(block))
                elif lang == "figure":
                    self._computed_figure("\n".join(block))
                else:
                    self._code(block)
                continue
            if st.startswith("$$"):
                flush()
                body = st[2:]
                if body.rstrip().endswith("$$"):
                    latex = body.rstrip()[:-2]
                    i += 1
                else:
                    parts = [body]
                    i += 1
                    while i < len(lines) and "$$" not in lines[i]:
                        parts.append(lines[i])
                        i += 1
                    if i < len(lines):
                        parts.append(lines[i].split("$$")[0])
                        i += 1
                    latex = " ".join(parts)
                self._equation(latex.strip())
                continue
            if st.startswith("|"):
                flush()
                rows = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    rows.append(lines[i].strip())
                    i += 1
                self._table(rows, caption)
                caption = None
                continue
            m = re.match(r"^table\s*\d*\s*[:.]\s*(.+)$", st, re.I)
            if m and self._next_starts(lines, i + 1, "|"):
                flush()
                caption = m.group(1).strip()
                i += 1
                continue
            m = re.match(r"^!\[(.*?)\]\((.*?)\)\s*$", st)
            if m:
                flush()
                self._figure(m.group(1).strip(), m.group(2).strip())
                i += 1
                continue
            m = re.match(r"^(#{1,4})\s+(.*)$", st)
            if m:
                flush()
                self._heading(m.group(2).strip(), len(m.group(1)))
                i += 1
                continue
            m = _LIST.match(line)
            if m and st not in ("---", "***"):
                flush()
                self._list_item(len(m.group(1).expandtabs(4)) // 2, m.group(2), m.group(3))
                i += 1
                continue
            if st.startswith(">"):
                flush()
                self._quote(st.lstrip("> ").strip())
                i += 1
                continue
            if st in ("\\newpage", "\\pagebreak"):
                flush()
                self.doc.add_page_break()
                i += 1
                continue
            if not st:
                flush()             # a blank line ends a paragraph, not a list
                i += 1
                continue
            if st in ("---", "***", "___"):
                flush()
                i += 1
                continue
            self._numbers = [0, 0, 0]
            para.append(st)
            i += 1
        flush()

    @staticmethod
    def _next_starts(lines, i, prefix) -> bool:
        while i < len(lines) and not lines[i].strip():
            i += 1
        return i < len(lines) and lines[i].strip().startswith(prefix)

    # ---- blocks ----------------------------------------------------------
    def _paragraph(self, text: str):
        self._inline(self.doc.add_paragraph(), text)

    def _heading(self, text: str, level: int):
        self._numbers = [0, 0, 0]
        if level == 1:
            self.counts["sections"] += 1
        self._inline(self.doc.add_heading(level=min(level, 4)), text)

    def _list_item(self, level: int, marker: str, text: str):
        level = min(level, 2)
        if marker[0].isdigit():
            # Numbered by hand: Word's "List Number" keeps counting across
            # separate lists in one document (1, 2, 3, then 4, 5).
            self._numbers[level] += 1
            for deeper in range(level + 1, 3):
                self._numbers[deeper] = 0
            p = self.doc.add_paragraph()
            fmt = p.paragraph_format
            fmt.left_indent = self.Inches(0.3 + 0.3 * level)
            fmt.first_line_indent = self.Inches(-0.25)
            p.add_run(f"{self._numbers[level]}.\t" if level == 0 else
                      f"{'abcdefghijklmnopqrstuvwxyz'[(self._numbers[level] - 1) % 26]}.\t")
            fmt.tab_stops.add_tab_stop(self.Inches(0.3 + 0.3 * level))
        else:
            style = "List Bullet" + ("" if level == 0 else f" {level + 1}")
            try:
                p = self.doc.add_paragraph(style=style)
            except KeyError:
                p = self.doc.add_paragraph()
                p.add_run("\u2022 ")
        self._inline(p, text)

    def _quote(self, text: str):
        try:
            p = self.doc.add_paragraph(style="Quote")
        except KeyError:
            p = self.doc.add_paragraph()
            p.paragraph_format.left_indent = self.Inches(0.4)
        self._inline(p, text)

    def _code(self, block: list[str]):
        p = self.doc.add_paragraph()
        shd = self.OxmlElement("w:shd")         # before the indent: element order matters
        for k, v in (("w:val", "clear"), ("w:color", "auto"), ("w:fill", "F2F2F2")):
            shd.set(self.qn(k), v)
        p._p.get_or_add_pPr().append(shd)
        p.paragraph_format.left_indent = self.Inches(0.2)
        while block and not block[-1].strip():
            block.pop()
        for k, line in enumerate(block or [""]):
            run = p.add_run(line)
            run.font.name = "Consolas"
            run.font.size = self.Pt(9.5)
            if k < len(block) - 1:
                run.add_break()

    def _caption(self, text: str, above: bool = False):
        try:
            p = self.doc.add_paragraph(style="Caption")
        except KeyError:
            p = self.doc.add_paragraph()
        p.alignment = self.Align.CENTER
        if above:
            p.paragraph_format.keep_with_next = True
        self._inline(p, text)

    def _table(self, rows: list[str], caption: str | None):
        self._numbers = [0, 0, 0]
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
        cells = [r for r in cells if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r)]
        if not cells:
            return
        width = max(len(r) for r in cells)
        if caption:
            self.n_tab += 1
            self._caption(f"Table {self.n_tab}: {caption}", above=True)
        table = self.doc.add_table(rows=len(cells), cols=width)
        for style in ("Light Grid Accent 1", "Table Grid"):
            try:
                table.style = self.doc.styles[style]
                break
            except KeyError:
                continue
        for r, row in enumerate(cells):
            for c in range(width):
                p = table.cell(r, c).paragraphs[0]
                self._inline(p, row[c] if c < len(row) else "")
                if r == 0:
                    for run in p.runs:
                        run.bold = True
        self.counts["tables"] += 1
        self.doc.add_paragraph()

    def _equation(self, latex: str):
        """Centred, numbered on the right: a borderless three-cell row, the
        usual way to number equations in Word."""
        if not latex:
            return
        self._numbers = [0, 0, 0]
        self.n_eq += 1
        sec = self.doc.sections[-1]
        width = sec.page_width - sec.left_margin - sec.right_margin
        table = self.doc.add_table(rows=1, cols=3)
        table.autofit = False
        row = table.rows[0]
        for cell, share in zip(row.cells, (0.1, 0.8, 0.1)):
            cell.width = self.Emu(int(width * share))
            cell.vertical_alignment = self.VAlign.CENTER
        mid = row.cells[1].paragraphs[0]
        mid.alignment = self.Align.CENTER
        omath = _omml(latex, display=True)
        if omath is not None:
            mid._p.append(omath)
        else:
            try:
                png = _math_png(latex)
                self._temp.append(png)
                mid.add_run().add_picture(str(png))
            except Exception:
                mid.add_run(latex).italic = True
                self.warnings.append(f"equation {self.n_eq} couldn't be typeset, so it's plain text")
        num = row.cells[2].paragraphs[0]
        num.alignment = self.Align.RIGHT
        num.add_run(f"({self.n_eq})")
        self.counts["equations"] += 1
        # Word merges tables that touch: two equations in a row (or an
        # equation then a figure slot) would become one table.
        self.doc.add_paragraph().paragraph_format.space_after = self.Pt(0)

    def _picture(self, path: Path):
        try:
            from PIL import Image

            with Image.open(path) as im:
                wide = im.width / (im.info.get("dpi", (96, 96))[0] or 96) > 6.0
        except Exception:
            wide = True
        self.doc.add_picture(str(path), width=self.Inches(6.0) if wide else None)
        self.doc.paragraphs[-1].alignment = self.Align.CENTER
        self.doc.paragraphs[-1].paragraph_format.keep_with_next = True

    def _figure(self, caption: str, target: str):
        self._numbers = [0, 0, 0]
        path = Path(target.strip("<>\"' ")).expanduser() if target else None
        problem = ""
        if path is not None:
            ok, why = path_is_allowed(_cfg, path)
            if not ok:
                problem = why
            elif not path.is_file():
                problem = f"{path} wasn't found"
        if path is not None and not problem:
            try:
                self._picture(path)
                self.counts["pictures"] += 1
            except Exception as e:
                problem = f"{path.name} couldn't be inserted ({e})"
        if path is None or problem:
            self._slot(caption or "figure")
            self.counts["figure slots"] += 1
            if problem:
                self.warnings.append(f"{problem}; left an empty figure slot instead")
        self.n_fig += 1
        self._caption(f"Figure {self.n_fig}: {caption}" if caption else f"Figure {self.n_fig}")

    def _slot(self, caption: str):
        table = self.doc.add_table(rows=1, cols=1)
        try:
            table.style = self.doc.styles["Table Grid"]
        except KeyError:
            pass
        row = table.rows[0]
        row.height = self.Inches(2.2)
        cell = row.cells[0]
        cell.vertical_alignment = self.VAlign.CENTER
        p = cell.paragraphs[0]
        p.alignment = self.Align.CENTER
        run = p.add_run(f"[Insert figure: {caption}]")
        run.italic = True
        run.font.color.rgb = self.RGBColor(0x80, 0x80, 0x80)

    def _chart(self, raw: str):
        self._numbers = [0, 0, 0]
        try:
            spec = json.loads(raw)
            png = chart_png(spec)
        except Exception as e:          # left out, never a visible gap in the document
            self.warnings.append(f"a chart couldn't be drawn, so it was left out ({e})")
            return
        self._picture(png)
        self._temp.append(png)          # it's inside the .docx now; don't pile up files
        self.n_fig += 1
        self.counts["charts"] += 1
        title = _tidy_caption(spec.get("caption") or spec.get("title"))
        self._caption(f"Figure {self.n_fig}: {title}" if title else f"Figure {self.n_fig}")

    def _computed_figure(self, raw: str):
        """A ```figure block: drawn by skills/figures.py from a calculation."""
        from skills import figures

        self._numbers = [0, 0, 0]
        try:
            spec = json.loads(raw)
            png, default = figures.render(spec, _media_dir())
        except Exception as e:
            self.warnings.append(f"a figure couldn't be computed, so it was left out ({e})")
            return
        self._picture(png)
        self._temp.append(png)
        self.n_fig += 1
        self.counts["figures"] += 1
        caption = _tidy_caption(spec.get("caption") or default) or default
        self._caption(f"Figure {self.n_fig}: {caption}")

    # ---- inline ------------------------------------------------------------
    def _inline(self, p, text: str):
        for piece in _INLINE.split(text):
            if not piece:
                continue
            if len(piece) > 4 and piece.startswith("**") and piece.endswith("**"):
                p.add_run(piece[2:-2]).bold = True
            elif len(piece) > 2 and piece.startswith("`") and piece.endswith("`"):
                run = p.add_run(piece[1:-1])
                run.font.name = "Consolas"
            elif len(piece) > 2 and piece.startswith("$") and piece.endswith("$"):
                omath = _omml(piece[1:-1], display=False)
                if omath is not None:
                    p._p.append(omath)
                else:
                    p.add_run(piece[1:-1].replace("\\", "")).italic = True
            elif len(piece) > 2 and piece.startswith("*") and piece.endswith("*"):
                p.add_run(piece[1:-1]).italic = True
            else:
                p.add_run(piece)

    def summary(self) -> str:
        parts = [f"{n} {k[:-1] if n == 1 else k}" for k, n in self.counts.items() if n]
        return ", ".join(parts) or "text only"

    def cleanup(self):
        for p in self._temp:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass


# ---------------------------------------------------------------------------
def _new_document(title: str, toc: bool, note: str = ""):
    import docx
    from docx.shared import Mm, RGBColor

    doc = docx.Document()
    if str(_cfg.get("documents.page_size", "A4")).upper() == "A4":
        for sec in doc.sections:
            sec.page_width, sec.page_height = Mm(210), Mm(297)
    doc.core_properties.title = title
    doc.add_heading(title, level=0)
    try:
        doc.add_paragraph(datetime.now().strftime("%d %B %Y").lstrip("0"), style="Subtitle")
    except KeyError:
        doc.add_paragraph(datetime.now().strftime("%d %B %Y").lstrip("0"))
    if note:
        run = doc.add_paragraph().add_run(note)
        run.italic = True
        run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
    if toc:
        _add_toc(doc)
    return doc


def _add_toc(doc):
    """A table-of-contents field; Word fills it in when the file opens."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc.add_heading("Contents", level=1)
    p = doc.add_paragraph()

    def run_with(el):
        r = p.add_run()
        r._r.append(el)

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-3" \\h \\z \\u'
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(begin)
    run_with(instr)
    run_with(sep)
    p.add_run("Right-click here and choose Update Field to list the sections.")
    run_with(end)
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    doc.settings.element.append(update)
    doc.add_page_break()


def _unique(path: Path) -> Path:
    n = 2
    stem = path.stem
    while path.exists():
        path = path.with_name(f"{stem} ({n}){path.suffix}")
        n += 1
    return path


def _target(title: str, file_name: str, folder: str) -> tuple[Path | None, str]:
    folder = folder or _cfg.get("documents.folder") or known_folders()["documents"]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", file_name or title).strip(" .") or "Document"
    if not name.lower().endswith(".docx"):
        name += ".docx"
    path = Path(folder).expanduser() / name
    ok, why = path_is_allowed(_cfg, path)
    return (path, "") if ok else (None, why)


def _build(title: str, content: str, target: Path, toc: bool,
           note: str = "") -> tuple[Path, str]:
    """Build and save; returns (where it was saved, summary)."""
    doc = _new_document(title, toc, note)
    b = _Builder(doc)
    try:
        b.render(content)
        target.parent.mkdir(parents=True, exist_ok=True)
        target = _unique(target)
        doc.save(str(target))
    finally:
        b.cleanup()
    summary = b.summary()
    if b.warnings:
        summary += ". Note: " + "; ".join(b.warnings)
    return target, summary


def open_file(path: Path) -> bool:
    try:
        if sys.platform == "win32":
            os.startfile(str(path))                 # noqa: S606 - the user's own file
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False


_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)*")


def _numbers_in(text: str) -> set[float]:
    found = set()
    for m in _NUMBER.findall(text):
        try:
            found.add(round(float(m.replace(",", "")), 6))
        except ValueError:
            pass
    return found


_CHART_BLOCK = re.compile(r"```chart\s*\n(.*?)\n```", re.S)


def _keep_charts_with_data(text: str, brief: str) -> tuple[str, int]:
    """In a drafted document, a chart stays only if every number it plots is
    in the brief or stated in the document's own text and tables. Told twice
    never to invent data, the writer still drew a 'weight comparison' from
    masses nobody gave it. Such a chart is left out (no empty slot either:
    on 2 Dec 2026 the slots it used to become were the user's complaint)."""
    known = _numbers_in(brief) | _numbers_in(_CHART_BLOCK.sub("", text))
    dropped = 0

    def check(m: re.Match) -> str:
        nonlocal dropped
        try:
            spec = json.loads(m.group(1))
            values = [round(float(v), 6) for vals in (spec.get("series") or {}).values() for v in vals]
            values += [round(float(v), 6) for v in spec.get("y") or []]
        except Exception:
            return m.group(0)               # the builder leaves a broken chart out itself
        if values and all(v in known for v in values):
            return m.group(0)
        dropped += 1
        return ""

    return _CHART_BLOCK.sub(check, text), dropped


_SLOT_LINE = re.compile(r"^[ \t]*!\[(.*?)\]\(\s*\)[ \t]*$", re.M)
_GENERIC = {"introduction", "executive summary", "summary", "overview", "conclusion",
            "conclusions", "references", "contents", "appendix", "future scope", "next steps"}


def _workflow_steps(text: str) -> list[str]:
    """A flowchart of the document's own top-level sections, for a slot
    captioned 'workflow' or 'methodology'."""
    heads = [h.strip() for h in re.findall(r"^#\s+(.+)$", text, re.M)]
    steps = [re.sub(r"^\d+[.)]\s*", "", h) for h in heads if h.strip().lower() not in _GENERIC]
    return steps[:8]


_QUANTITIES = ("mass", "weight", "cost", "price", "stiffness", "displacement", "deflection",
               "stress", "temperature", "compliance", "volume", "time", "efficiency", "accuracy")
_EXACT = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:[a-zA-Z%°/()]*\s*)?$")


def _chart_from_tables(text: str, caption: str) -> dict | None:
    """A bar chart of what a caption compares ("Mass comparison (kg)"),
    taken from the document's own tables: a column (or row) named for the
    quantity, with exact numbers (a bound like "< 1.7" is a target, skipped).
    None when the document doesn't state the numbers."""
    words = [q for q in _QUANTITIES if q in caption.lower()]
    if not words:
        return None
    tables, cur = [], []
    for line in text.splitlines() + [""]:
        if line.startswith("|"):
            cur.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif cur:
            tables.append(cur)
            cur = []

    def number(cell: str):
        m = _EXACT.match(cell.replace(",", ""))
        return float(m.group(1)) if m else None

    clean = re.sub(r"\s*\(chart: add the real data\)", "", caption).strip()
    for rows in tables:
        if len(rows) < 3:
            continue
        head, body = rows[0], rows[1:]
        for c, name in enumerate(head):             # a column of the quantity
            if c and any(w in name.lower() for w in words):
                pairs = [(r[0], number(r[c])) for r in body if len(r) > c and number(r[c]) is not None]
                if len(pairs) >= 2:
                    return {"kind": "chart", "type": "bar", "title": clean,
                            "x": [a for a, _ in pairs], "series": {name: [v for _, v in pairs]},
                            "ylabel": name, "caption": clean}
        for r in body:                              # or a row of it
            if r and any(w in r[0].lower() for w in words):
                pairs = [(head[c], number(r[c])) for c in range(1, min(len(r), len(head)))
                         if number(r[c]) is not None]
                if len(pairs) >= 2:
                    return {"kind": "chart", "type": "bar", "title": clean,
                            "x": [a for a, _ in pairs], "series": {r[0]: [v for _, v in pairs]},
                            "ylabel": r[0], "caption": clean}
    return None


def _slots_to_figures(text: str, context: str) -> tuple[str, int, int]:
    """Empty figure slots, ![caption](), in a draft: each becomes the computed
    figure its caption describes, or is removed. Returns (text, converted,
    removed). Kept only when the brief asks for placeholders."""
    from skills import figures

    if "placeholder" in context.lower():
        return text, 0, 0
    problem = figures.problem_from_text(context)
    material = figures.MATERIALS[figures.material_key(context)][0]
    converted = removed = 0

    def swap(m: re.Match) -> str:
        nonlocal converted, removed
        caption = m.group(1).strip()
        kind = figures.kind_for_caption(caption)
        spec = None
        if kind == "flowchart":
            steps = _workflow_steps(text)
            if len(steps) >= 3:
                spec = {"kind": "flowchart", "steps": steps, "caption": caption}
        elif kind:
            spec = {"kind": kind, "problem": problem, "material": material, "caption": caption}
        else:
            chart = _chart_from_tables(text, caption)
            if chart:
                converted += 1
                return "```chart\n" + json.dumps(chart, ensure_ascii=False) + "\n```"
        if spec is None:
            removed += 1
            return ""
        converted += 1
        return "```figure\n" + json.dumps(spec, ensure_ascii=False) + "\n```"

    return _SLOT_LINE.sub(swap, text), converted, removed


def _strip_wrapper(text: str) -> str:
    """Drop a ```markdown ... ``` wrapper around the whole draft, if any."""
    t = text.strip()
    m = re.match(r"^```(?:markdown|md)?\s*\n(.*)\n```$", t, re.S)
    return m.group(1) if m else t


# ---------------------------------------------------------------------------
# Which document "the document" is. JARVIS keeps the documents it made or
# edited, newest first, in data/documents.json (so it survives a restart).
# An addition with no path goes to the newest; a name or title is matched
# against these before anything else. On 2 Dec 2026, with nothing like this,
# "add load cases to the document we just made" searched Documents for
# "Brake" and appended to a two-day-old file with a similar name.
_docs_lock = threading.Lock()
_pending: dict[str, list[tuple[str, str]]] = {}   # draft being written -> additions waiting
_saved_as: dict[str, str] = {}                     # draft's target -> where it was saved
_FILLER = {"the", "a", "an", "doc", "docx", "document", "file", "word", "my", "that", "this"}


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(str(Path(str(path)).expanduser())))


def _docs_file() -> Path:
    return _cfg.data_dir / "documents.json"


def recent_documents() -> list[dict]:
    """[{path, title, when}], newest first."""
    try:
        return json.loads(_docs_file().read_text(encoding="utf-8"))
    except Exception:
        return []


_memory = None              # set in register(): finished documents are noted there


def _remember(path, title: str, replaces=None) -> None:
    if _memory is not None:
        try:
            _memory.note("document", title or Path(path).stem, str(path))
        except Exception:
            pass
    with _docs_lock:
        drop = {_key(path)} | ({_key(replaces)} if replaces else set())
        docs = [d for d in recent_documents() if _key(d.get("path", "")) not in drop]
        docs.insert(0, {"path": str(path), "title": title,
                        "when": datetime.now().isoformat(timespec="seconds")})
        try:
            _docs_file().write_text(json.dumps(docs[:20], ensure_ascii=False, indent=1),
                                    encoding="utf-8")
        except Exception:
            pass                    # only the memory of it is lost


def _forget(path) -> None:
    with _docs_lock:
        docs = [d for d in recent_documents() if _key(d.get("path", "")) != _key(path)]
        try:
            _docs_file().write_text(json.dumps(docs, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
        except Exception:
            pass


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower())) - _FILLER


def _resolve(path: str) -> tuple[Path | None, bool, str]:
    """The document meant: (file, still being drafted, problem). Blank is the
    newest document; a name or title is matched against recent documents."""
    recent = recent_documents()
    given = (path or "").strip().strip('"')
    if not given:
        if not recent:
            return None, False, ("I haven't made or edited a document yet. Say which file "
                                 "(its full path).")
        given = recent[0]["path"]
    with _docs_lock:
        key = _key(given)
        if key in _saved_as:
            given = _saved_as[key]
            key = _key(given)
        if key in _pending:
            return Path(given).expanduser(), True, ""
    p = Path(given).expanduser()
    if p.is_file():
        return p, False, ""
    wanted = _words(p.stem)
    for d in recent if wanted else []:
        if wanted <= _words(d.get("title", "") + " " + Path(d["path"]).stem):
            with _docs_lock:
                if _key(d["path"]) in _pending:
                    return Path(d["path"]), True, ""
            if Path(d["path"]).is_file():
                return Path(d["path"]), False, ""
    known = "; ".join(f"'{d.get('title')}' ({d['path']})" for d in recent[:5])
    return None, False, f"{p} doesn't exist." + (f" Recent documents: {known}." if known else "")


def _release_from_word(p: Path) -> tuple[bool, str]:
    """Word locks a file it has open, so close it there first: (it was open,
    problem). Never when it has unsaved changes, which would be lost; then
    the user is asked to save. Reopened after the change."""
    if sys.platform != "win32":
        return False, ""
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        word = comtypes.client.GetActiveObject("Word.Application")
    except Exception:
        return False, ""                    # Word isn't running
    try:
        target = os.path.normcase(str(p.resolve()))
        for i in range(int(word.Documents.Count), 0, -1):
            d = word.Documents.Item(i)
            full = str(d.FullName)
            # A file in OneDrive can show in Word as its web address.
            if os.path.normcase(full) != target and not (
                    full.lower().startswith("http") and str(d.Name).lower() == p.name.lower()):
                continue
            if not d.Saved:
                return True, (f"{p.name} is open in Word with unsaved changes. Save it there "
                              f"(or close it), then ask again.")
            d.Close(0)                      # don't save: it has nothing unsaved
            return True, ""
    except Exception:
        pass
    return False, ""


def _section_end(doc, section: str):
    """Where the section headed like `section` ends: (element to insert
    before, or None for the end of the document; the heading's text), or
    (False, every heading) when none matches."""
    import difflib

    from docx.text.paragraph import Paragraph

    body = list(doc.element.body.iterchildren())
    heads = []                                          # (position, level, text)
    for i, el in enumerate(body):
        if el.tag == f"{{{W_NS}}}p" and el.pPr is not None:
            m = re.match(r"Heading (\d)", Paragraph(el, doc).style.name or "")
            if m:
                heads.append((i, int(m.group(1)),
                              "".join(n.text or "" for n in el.iter(f"{{{W_NS}}}t")).strip()))
    want, wanted = section.strip().lower(), _words(section)
    pick = (next((h for h in heads if want and want in h[2].lower()), None)
            or next((h for h in heads if wanted and wanted <= _words(h[2])), None))
    if pick is None:
        close = difflib.get_close_matches(want, [h[2].lower() for h in heads], n=1, cutoff=0.6)
        pick = next((h for h in heads if close and h[2].lower() == close[0]), None)
    if pick is None:
        return False, [h[2] for h in heads]
    at, level, text = pick
    nxt = next((body[j] for j, lvl, _t in heads if j > at and lvl <= level), None)
    return nxt, text


def _append(p: Path, content: str, section: str, open_when_done: bool,
            at_end_if_no_section: bool = False) -> str:
    """at_end_if_no_section: for additions queued while a draft was written,
    which can't be asked to try again: no matching section, the end."""
    was_open, problem = _release_from_word(p)
    if problem:
        return problem
    found = ""
    try:
        import docx

        doc = docx.Document(str(p))
        where = None
        if section.strip():
            where, found = _section_end(doc, section)
            if where is False and at_end_if_no_section:
                where, section = None, ""
            elif where is False:
                if was_open:
                    open_file(p)
                return (f"There's no section like '{section}' in {p.name}. Its sections: "
                        f"{' / '.join(found) or 'none'}. Call again with one of these, or "
                        f"leave section blank to add at the end.")
        body = doc.element.body
        before = set(body.iterchildren())
        b = _Builder(doc, _existing_numbers(doc))
        try:
            b.render(content)
            if where is not None:   # move what was just added to the section's end
                for el in [e for e in body.iterchildren()
                           if e not in before and e.tag != f"{{{W_NS}}}sectPr"]:
                    where.addprevious(el)
            doc.save(str(p))
        finally:
            b.cleanup()
    except PermissionError:
        return f"Couldn't save {p.name}: it's open in Word. Close it there first."
    except Exception as e:
        return f"Couldn't add to {p.name}: {e}"
    _remember(p, doc.core_properties.title or p.stem)
    opened = (was_open or open_when_done) and open_file(p)
    placed = f", at the end of its section '{found}'" if section.strip() else ""
    note = f" Note: {'; '.join(b.warnings)}." if b.warnings else ""
    return f"Added {b.summary()} to {p}{placed}.{note}" + (" It's open in Word." if opened else "")


def _draft(title: str, brief: str, target: Path, toc: bool, open_when_done: bool,
           llm=None) -> tuple[str, str]:
    """Background work: the stronger model writes it, it's built, and any
    additions asked for meanwhile go in before it opens."""
    try:
        return _draft_and_build(title, brief, target, toc, open_when_done, llm)
    except Exception as e:
        with _docs_lock:
            dropped = _pending.pop(_key(target), [])
        _forget(target)
        extra = f" The {len(dropped)} addition(s) asked for meanwhile weren't made." if dropped else ""
        raise RuntimeError(f"{e}{extra}") from None


def _draft_and_build(title, brief, target, toc, open_when_done, llm):
    from google.genai import types

    from core import gemini

    llm = llm or gemini.shared(_cfg)
    chain = _cfg.writing_models
    level = str(_cfg.get("assistant.reasoning_thinking", "low")).upper()
    config = types.GenerateContentConfig(
        system_instruction=DRAFTER.format(
            user=_cfg.user_name, fmt=FORMAT,
            length=_cfg.get("documents.default_length", "about 1,500 to 2,500 words")),
        thinking_config=types.ThinkingConfig(
            thinking_level=(getattr(types.ThinkingLevel, level, None)
                            or getattr(types.ThinkingLevel, "LOW", None))),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        max_output_tokens=16384,
        http_options=gemini.long_request(240),      # long writing, not stuck
    )
    started = time.monotonic()
    background.step("writing it")
    try:
        resp, model = llm.generate(contents=[f"Title: {title}\n\nBrief:\n{brief}"],
                                   config=config, models=chain)
    except gemini.AllModelsBusy as e:
        # Spoken when it's announced: one plain sentence, not the model list.
        raise RuntimeError(f"{e.spoken(_cfg.address())} ({e})") from None
    text = _strip_wrapper(getattr(resp, "text", "") or "")
    if not text:
        raise RuntimeError("the writer sent back nothing")
    background.step("making its figures and equations")
    text, invented = _keep_charts_with_data(text, brief)
    text, converted, removed = _slots_to_figures(text, f"{title}\n{brief}")
    # A model wrote every value in it (material data, targets); in a test it
    # also drew a chart of masses the brief never gave. Say so on the page.
    note = (f"Draft written by {_cfg.assistant_name} ({model}): check all values before use."
            if _cfg.get("documents.draft_note", True) else "")
    saved, summary = _build(title, text, target, toc, note)
    with _docs_lock:
        queued = _pending.pop(_key(target), [])
        _saved_as[_key(target)] = str(saved)
    _remember(saved, title, replaces=target)
    if queued:
        background.step("adding what you asked for since")
    results = [_append(saved, content, section, open_when_done=False, at_end_if_no_section=True)
               for content, section in queued]
    opened = open_when_done and open_file(saved)
    took = time.monotonic() - started
    with_adds = (f", with the {len(queued)} addition{'s' if len(queued) > 1 else ''} you asked for"
                 if queued else "")
    spoken = f"your document, {title}, is ready{with_adds}" + (", open in Word." if opened else ".")
    note = (f"The document '{title}' is finished: saved as {saved} ({summary}), "
            f"written by {model} in {took:.0f} s" + ("; it's open in Word." if opened else ".")
            + (f" {invented} chart(s) of numbers nobody gave were left out." if invented else "")
            + (f" {converted} empty figure slot(s) became computed figures." if converted else "")
            + (f" {removed} figure slot(s) with nothing to compute were left out." if removed else "")
            + (" Additions asked for while it was being written: " + " ".join(results)
               if results else ""))
    return spoken, note


# ---------------------------------------------------------------------------
_COUNT = {w: i for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_N = r"(\d{1,2}|" + "|".join(_COUNT) + r")"
_PAGES = re.compile(rf"\b(?:{_N}\s*(?:to|or|-|–)\s*)?{_N}[\s-]+(?:full\s+)?pages?\b", re.I)
_WRITE_ON = re.compile(r"\b(?:write|create|make|prepare|draft|generate|build)\b[^.?!]*\b(?:document|report|paper|essay|article|"
                       r"write-?up)\b[^.?!]*\b(?:on|about|explaining|describing|regarding|covering|for)\b", re.I)
_AS_IT_IS = re.compile(r"\b(?:save|put|paste|copy|turn|convert)\b|\b(?:this|that|these|it|above)\b|"
                       r"\b(?:short|brief|quick|small|simple|tiny|note|one[- ]line\w*|summary|letter|list)\b", re.I)
WORDS_A_PAGE = 450


def pages_asked(words: str) -> int:
    """How many pages the user asked for ("a two page document"), 0 if they didn't say."""
    m = _PAGES.search(words or "")
    n = m.group(2).lower() if m else ""
    return _COUNT.get(n) or (int(n) if n.isdigit() else 0)


def too_short(content: str, asked: str) -> bool:
    """The everyday model wrote it itself, and far shorter than what was asked
    for: a job for the writing models. On 31 Dec two pages came out as one."""
    pages, words = pages_asked(asked), len((content or "").split())
    if pages:
        return words < 0.7 * pages * WORDS_A_PAGE
    return words < 400 and bool(_WRITE_ON.search(asked or "")) and not _AS_IT_IS.search(asked or "")


def length_line(pages: int) -> str:
    return f"Length: {pages} page{'s' if pages != 1 else ''}, so about {pages * WORDS_A_PAGE} words, no less."


def create_document(title: str, content: str = "", brief: str = "", file_name: str = "",
                    folder: str = "", table_of_contents: bool = False,
                    open_when_done: bool = True) -> str:
    title = (title or "").strip() or "Untitled"
    target, why = _target(title, file_name, folder)
    if target is None:
        return why
    asked = str(getattr(_reg, "user_text", "") or "")
    if content.strip() and too_short(content, asked):
        brief = f"{brief}\n\nA first sketch, to be written out in full:\n{content}".strip()
        content = ""
    if brief.strip():
        brief = "\n\n".join(p for p in (f"What the user asked for, in their words: {asked}" if asked else "", brief.strip(),
                                        length_line(pages_asked(asked)) if pages_asked(asked) else "") if p)
    if content.strip():
        try:
            saved, summary = _build(title, content, target, table_of_contents)
        except PermissionError:
            return f"Couldn't save {target.name}: that file is open in Word. Close it, or use another name."
        except Exception as e:
            return f"Couldn't build the document: {e}"
        _remember(saved, title)
        opened = open_when_done and open_file(saved)
        return f"Saved {saved} ({summary})." + (" It's open in Word." if opened else "")
    if brief.strip():
        with _docs_lock:
            _pending[_key(target)] = []
        _remember(target, title)
        background.run(f"document '{title}'",
                       lambda: _draft(title, brief, target, table_of_contents, open_when_done))
        return (f"Drafting '{title}' in the background with the stronger model, usually "
                f"under a minute; it will be saved as {target}. Tell the user it's under way "
                f"and that you'll say when it's ready. Don't wait for it. Anything they ask "
                f"to add to it meanwhile (add_to_document, path blank) is put in when it's saved.")
    return "Give either content (the document's text) or brief (what it should cover)."


def _existing_numbers(doc) -> dict:
    """Highest figure, table and equation numbers already in a document, so
    additions carry on from them."""
    found = {"figures": 0, "tables": 0, "equations": 0}
    for p in doc.paragraphs:
        m = re.match(r"^(Figure|Table) (\d+)\b", p.text.strip())
        if m:
            key = "figures" if m.group(1) == "Figure" else "tables"
            found[key] = max(found[key], int(m.group(2)))
    for t in doc.tables:
        for cell in t._cells[-1:]:
            m = re.fullmatch(r"\((\d+)\)", cell.text.strip())
            if m:
                found["equations"] = max(found["equations"], int(m.group(1)))
    return found


def _heading(content: str) -> str:
    m = re.search(r"^#+\s*(.+?)\s*$", content or "", re.M)
    return m.group(1) if m else ""


def _same_subject(a: str, b: str) -> bool:
    """'Cost Analysis and Economics', 'Economic Viability and Cost Breakdown'."""
    def stems(text: str) -> set:
        return {w[:6] for w in re.findall(r"[a-z]{4,}", text.lower())
                if w not in ("section", "with", "from", "analysis", "overview", "introduction")}
    one, two = stems(a), stems(b)
    return bool(one and two) and (one <= two or two <= one or len(one & two) >= 2)


def add_to_document(path: str = "", content: str = "", section: str = "",
                    open_when_done: bool = True) -> str:
    if not (content or "").strip():
        return "Nothing to add: give the content."
    p, drafting, problem = _resolve(path)
    if p is None:
        return problem
    ok, why = path_is_allowed(_cfg, p)
    if not ok:
        return why
    if drafting:
        with _docs_lock:
            queue = _pending.get(_key(p))
            if queue is not None:
                twin = next((i for i, (c, _s) in enumerate(queue)
                             if _same_subject(_heading(c), _heading(content))), None)
                if twin is not None:
                    # Asked again in other words (28 Dec: cut off after the
                    # first, a document got two cost sections).
                    old = _heading(queue[twin][0])
                    queue[twin] = (content, section)
                    return (f"Queued for '{p.name}', instead of '{old}', which was already waiting "
                            f"on the same subject, so it goes in once. Tell the user; if they want "
                            f"both, add that one again under a clearly different heading.")
                queue.append((content, section))
                return (f"'{p.name}' is still being drafted, so this is queued: it goes in "
                        f"as soon as the draft is saved, usually within a minute. Tell the "
                        f"user; don't add it again.")
            p = Path(_saved_as.get(_key(p), str(p)))     # it was saved just now
    if p.suffix.lower() != ".docx":
        return "I can only add to Word (.docx) files."
    return _append(p, content, section, open_when_done)


def read_document(path: str = "", max_chars: int = 8000) -> str:
    """The text of a .docx in reading order, headings marked with #, tables
    as | rows |, equations included. Blank path: the newest document."""
    p, drafting, problem = _resolve(path)
    if p is None:
        return problem
    if drafting:
        return f"'{p.name}' is still being drafted; it can be read once it's saved."
    ok, why = path_is_allowed(_cfg, p)
    if not ok:
        return why
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = docx.Document(str(p))
    except Exception as e:
        # A OneDrive document open in Word is locked even for reading: read
        # it through Word instead. Failing here sent the model on a 77 s
        # hunt with find_files and run_python (2 Dec 2026).
        via_word = _read_via_word(p, max_chars)
        return via_word or f"Couldn't open {p.name} as a Word document: {e}"
    text_tags = {f"{{{W_NS}}}t", f"{{{M_NS}}}t"}
    tab = f"{{{W_NS}}}tab"

    def text_of(el) -> str:
        return "".join(" " if n.tag == tab else (n.text or "") for n in el.iter()
                       if n.tag in text_tags or n.tag == tab).strip()

    out = []
    for el in doc.element.body.iterchildren():
        if el.tag == f"{{{W_NS}}}p":
            if el.findall(f".//{{{W_NS}}}drawing"):
                out.append("[picture]")
            t = text_of(el)
            if not t:
                continue
            style = (Paragraph(el, doc).style.name if el.pPr is not None else "") or ""
            m = re.match(r"Heading (\d)", style)
            if m:
                t = "#" * int(m.group(1)) + " " + t
            elif style == "Title":
                t = f"Title: {t}"
            elif style.startswith("List Bullet"):
                t = "  " * (int(style[-1]) - 1 if style[-1].isdigit() else 0) + "- " + t
            out.append(t)
        elif el.tag == f"{{{W_NS}}}tbl":
            if _is_slot(el):
                out.append(f"[empty figure slot: {_slot_caption(el)}]")
                continue
            for row in Table(el, doc).rows:
                out.append("| " + " | ".join(text_of(c._tc) for c in row.cells) + " |")
    text = "\n".join(out)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n...(truncated)"
    return text or f"{p.name} has no text."


def _word_document(p: Path):
    """The document as Word has it open (COM), or None."""
    if sys.platform != "win32":
        return None
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        word = comtypes.client.GetActiveObject("Word.Application")
        target = os.path.normcase(str(p.resolve()))
        for i in range(1, int(word.Documents.Count) + 1):
            d = word.Documents.Item(i)
            full = str(d.FullName)
            if os.path.normcase(full) == target or (
                    full.lower().startswith("http") and str(d.Name).lower() == p.name.lower()):
                return d
    except Exception:
        pass
    return None


def _read_via_word(p: Path, max_chars: int) -> str | None:
    d = _word_document(p)
    if d is None:
        return None
    out, size = [], 0
    try:
        for i in range(1, int(d.Paragraphs.Count) + 1):
            para = d.Paragraphs.Item(i)
            if int(para.Range.InlineShapes.Count):
                out.append("[picture]")
            t = str(para.Range.Text).replace("\x07", " ").replace("\r", " ").strip()
            if not t:
                continue
            if t.startswith("[Insert figure"):
                out.append(f"[empty figure slot: {t[len('[Insert figure:'):].strip(' ]')}]")
                continue
            style = str(para.Style.NameLocal) if para.Style is not None else ""
            m = re.match(r"Heading (\d)", style)
            out.append(("#" * int(m.group(1)) + " " + t) if m else
                       (f"Title: {t}" if style == "Title" else t))
            size += len(out[-1])
            if size > max_chars:
                break
    except Exception:
        return None
    text = "\n".join(out)
    return (text[:max_chars] + ("\n...(truncated)" if len(text) > max_chars else "")
            + "\n(read through Word, where it's open)")


def _is_slot(el) -> bool:
    return el.tag == f"{{{W_NS}}}tbl" and "".join(
        n.text or "" for n in el.iter(f"{{{W_NS}}}t")).strip().startswith("[Insert figure")


def _slot_caption(el) -> str:
    t = "".join(n.text or "" for n in el.iter(f"{{{W_NS}}}t")).strip()
    return t[len("[Insert figure:"):].strip(" ]")


# ---------------------------------------------------------------------------
# Filling empty figure slots, removing figures.
PLANNER = """You choose figures for empty figure slots in a Word document. Every \
figure must be one JARVIS can compute. Reply with JSON only: a list with one object \
per slot, in order. Each object is either {{"kind": "remove"}} or a figure spec:
{kinds}
Rules: use the slot's caption and the document to pick the kind, problem, material and \
caption (keep the caption's meaning). Use the same problem, material and volume \
fraction across the document. A "chart" needs numbers stated in the document (a \
table): {{"kind": "chart", "type": "bar", "title": "...", "x": [...], "series": \
{{"name": [numbers]}}, "ylabel": "..."}}; never invent numbers. If nothing computable \
fits a slot, use {{"kind": "remove"}}."""


def _figure_kinds_help() -> str:
    from skills import figures

    return (f"kind: one of {', '.join(figures.KINDS)}, chart. For design_space, topology, "
            f"stress, thermal, convergence, render3d: {{\"kind\", \"problem\": one of "
            f"{', '.join(figures.PROBLEMS)}, \"material\", \"volume_fraction\" (0.2-0.5), "
            f"\"caption\"}}. For flowchart: {{\"kind\": \"flowchart\", \"steps\": [...], "
            f"\"loop_back\": [from, to] optional, \"caption\"}}.")


def _plan_slots(text: str, slots: list[str], llm=None) -> list[dict]:
    """One spec per slot: the stronger model reads the document and chooses;
    if that fails, the caption's keywords do."""
    from skills import figures

    specs = None
    try:
        from google.genai import types

        from core import gemini

        llm = llm or gemini.shared(_cfg)
        chain = _cfg.writing_models
        config = types.GenerateContentConfig(
            system_instruction=PLANNER.format(kinds=_figure_kinds_help()),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            response_mime_type="application/json",
            http_options=gemini.long_request(90))
        listing = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(slots))
        resp, _model = llm.generate(contents=[f"Slots:\n{listing}\n\nDocument:\n{text[:14000]}"],
                                    config=config, models=chain)
        raw = getattr(resp, "text", "") or ""
        specs = json.loads(raw[raw.find("["): raw.rfind("]") + 1])
        if not isinstance(specs, list) or len(specs) != len(slots):
            specs = None
    except Exception:
        specs = None
    if specs is None:
        problem = figures.problem_from_text(text)
        material = figures.MATERIALS[figures.material_key(text)][0]
        specs = []
        for caption in slots:
            kind = figures.kind_for_caption(caption)
            if kind == "flowchart":
                steps = _workflow_steps(text)
                specs.append({"kind": "flowchart", "steps": steps, "caption": caption}
                             if len(steps) >= 3 else {"kind": "remove"})
            elif kind:
                specs.append({"kind": kind, "problem": problem, "material": material,
                              "caption": caption})
            else:
                specs.append(_chart_from_tables(text, caption) or {"kind": "remove"})
    return specs


def _render_spec(spec: dict) -> tuple[Path | None, str]:
    """(PNG or None, caption) for a planned spec; None means leave it out."""
    from skills import figures

    kind = str(spec.get("kind") or "").lower()
    if kind == "remove":
        return None, ""
    try:
        if kind == "chart":
            return chart_png(spec), _tidy_caption(spec.get("caption") or spec.get("title"))
        png, default = figures.render(spec, _media_dir())
        return png, _tidy_caption(spec.get("caption") or default)
    except Exception:
        return None, ""


def _tidy_caption(caption) -> str:
    """The caption's own words: no "Figure 3:" in front (the number is added
    when it's placed; a planner that wrote it too gave "Figure 1: Figure 1:"),
    and no "(chart: add the real data)" from older drafts."""
    text = re.sub(r"^\s*(figure|fig\.?)\s*\d+\s*[:.\-]\s*", "", str(caption or ""), flags=re.I)
    return re.sub(r"\s*\(chart: add the real data\)", "", text).strip()


def _caption_after(el):
    """The caption paragraph right after a figure (picture or slot), or None."""
    nxt = el.getnext()
    if nxt is not None and nxt.tag == f"{{{W_NS}}}p":
        t = "".join(n.text or "" for n in nxt.iter(f"{{{W_NS}}}t")).strip()
        if re.match(r"^Figure \d+", t):
            return nxt
    return None


def _drop_unused_images(doc) -> None:
    """A removed picture's image stays packed in the .docx unless its link
    is dropped too (invisible, but the file keeps growing). Not with
    python-docx's own drop_rel(): it counts only r:id references, and a
    picture refers to its image with r:embed, so it would unlink images that
    are still shown. References of every kind are counted here."""
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    used = set()
    for el in doc.element.iter():
        for attr in ("embed", "link", "id"):
            value = el.get(f"{{{rel_ns}}}{attr}")
            if value:
                used.add(value)
    for rid, rel in list(doc.part.rels.items()):
        if str(rel.reltype).endswith("/image") and rid not in used:
            doc.part.rels.pop(rid)


# A caption is "Figure 3" or "Figure 3: text"; "Figure 3 shows..." is a sentence.
_CAPTION = re.compile(r"^Figure (\d+)(?::\s*(.*))?$", re.S)


def _set_text(par_el, text: str) -> None:
    """Replace a paragraph's text, keeping its first run's formatting."""
    runs = par_el.findall(f"{{{W_NS}}}r")
    if not runs:
        return
    first = runs[0]
    for r in runs[1:]:
        par_el.remove(r)
    ts = first.findall(f"{{{W_NS}}}t")
    for t in ts[1:]:
        first.remove(t)
    if ts:
        ts[0].text = text


def _renumber(doc) -> None:
    """Figure captions numbered 1, 2, 3... in order, and references to them
    ("as Figure 5 shows") updated where they sit in one run."""
    mapping, n = {}, 0
    for p in doc.paragraphs:
        m = _CAPTION.match(p.text.strip())
        if m:
            n += 1
            mapping[m.group(1)] = str(n)
            if m.group(1) != str(n):
                _set_text(p._p, f"Figure {n}" + (f": {m.group(2)}" if m.group(2) else ""))
    if not any(k != v for k, v in mapping.items()):
        return
    for p in doc.paragraphs:
        if _CAPTION.match(p.text.strip()):
            continue
        for r in p.runs:
            if "Figure " in r.text:
                r.text = re.sub(r"\bFigure (\d+)\b",
                                lambda m: f"Figure {mapping.get(m.group(1), m.group(1))}", r.text)


def _fill_slots(p: Path, llm=None) -> tuple[str, str]:
    """Background work for fill_figure_slots: plan, compute, then (briefly)
    close the document in Word, put the figures in, reopen it."""
    import docx

    text = read_document(str(p), 20000)
    slots = [m.group(1) for m in re.finditer(r"\[empty figure slot: (.*?)\]", text)]
    if not slots:
        return f"{p.name} has no empty figure slots.", f"{p.name} had no empty figure slots."
    background.step(f"planning {len(slots)} figure{'s' if len(slots) != 1 else ''}")
    specs = _plan_slots(text, slots, llm)
    known = _numbers_in(text)
    for i, spec in enumerate(specs):            # a planned chart: the document's numbers only
        if str(spec.get("kind") or "").lower() == "chart":
            try:
                values = [round(float(v), 6) for vs in (spec.get("series") or {}).values() for v in vs]
            except (TypeError, ValueError):
                values = []
            if not values or not all(v in known for v in values):
                specs[i] = _chart_from_tables(text, slots[i]) or {"kind": "remove"}
    plans = []
    for i, spec in enumerate(specs):
        background.step(f"computing figure {i + 1} of {len(specs)}")
        plans.append(_render_spec(spec))
    background.step("putting them in the document")
    was_open, problem = _release_from_word(p)
    if problem:
        raise RuntimeError(problem)
    try:
        doc = docx.Document(str(p))
        b = _Builder(doc)
        filled = removed = 0
        tables = [el for el in doc.element.body.iterchildren() if _is_slot(el)]
        for el, (png, caption) in zip(tables, plans):
            cap = _caption_after(el)
            if png is None:
                if cap is not None:
                    cap.getparent().remove(cap)
                el.getparent().remove(el)
                removed += 1
                continue
            b._picture(png)                       # added at the end; moved into place
            pic = doc.paragraphs[-1]._p
            el.addprevious(pic)
            el.getparent().remove(el)
            if cap is not None and caption:
                old = "".join(n.text or "" for n in cap.iter(f"{{{W_NS}}}t")).strip()
                num = _CAPTION.match(old)
                _set_text(cap, f"Figure {num.group(1) if num else '?'}: {caption}")
            filled += 1
            b._temp.append(png)
        if removed:
            _renumber(doc)
        _drop_unused_images(doc)
        doc.save(str(p))
        b.cleanup()
    finally:
        if was_open:
            open_file(p)
    _remember(p, p.stem)
    spoken = (f"the {filled} figure{'s' if filled != 1 else ''} in {p.stem} {'are' if filled != 1 else 'is'} in"
              + (f", and {removed} slot{'s' if removed != 1 else ''} with nothing to show "
                 f"{'were' if removed != 1 else 'was'} removed" if removed else "") + ".")
    note = (f"Filled {filled} empty figure slot(s) in {p} with computed figures"
            + (f"; removed {removed} that had nothing computable" if removed else "") + ".")
    return spoken, note


def fill_figure_slots(path: str = "") -> str:
    p, drafting, problem = _resolve(path)
    if p is None:
        return problem
    if drafting:
        return f"'{p.name}' is still being drafted; its figures are computed with it."
    ok, why = path_is_allowed(_cfg, p)
    if not ok:
        return why
    background.run(f"figures for {p.stem}", lambda: _fill_slots(p))
    return (f"Computing the figures for the empty slots in {p.name} in the background, "
            f"usually under a minute; they go in and it reopens in Word when they're done. "
            f"Tell the user; don't wait for it.")


def remove_figure(path: str = "", figure: str = "", open_when_done: bool = True) -> str:
    """Remove figures (picture or empty slot, with its caption) by number,
    "5, 6", or by words of the caption; the rest are renumbered."""
    import docx

    p, drafting, problem = _resolve(path)
    if p is None:
        return problem
    if drafting:
        return f"'{p.name}' is still being drafted; remove figures once it's saved."
    ok, why = path_is_allowed(_cfg, p)
    if not ok:
        return why
    wanted_numbers = set(re.findall(r"\d+", figure or ""))
    wanted_words = _words(re.sub(r"\d+|figures?", " ", figure or "", flags=re.I))
    if not wanted_numbers and not wanted_words:
        return "Say which figure: its number or words from its caption."
    was_open, problem = _release_from_word(p)
    if problem:
        return problem
    removed = []
    try:
        doc = docx.Document(str(p))
        for par in list(doc.paragraphs):
            m = _CAPTION.match(par.text.strip())
            if not m:
                continue
            hit = (m.group(1) in wanted_numbers if wanted_numbers
                   else wanted_words <= _words(m.group(2) or ""))
            if not hit:
                continue
            cap = par._p
            prev = cap.getprevious()
            if prev is not None and (_is_slot(prev) or prev.findall(f".//{{{W_NS}}}drawing")):
                prev.getparent().remove(prev)
            cap.getparent().remove(cap)
            removed.append(par.text.strip())
        if removed:
            _renumber(doc)
            _drop_unused_images(doc)
            doc.save(str(p))
    except PermissionError:
        return f"Couldn't save {p.name}: it's open in Word. Close it there first."
    except Exception as e:
        return f"Couldn't change {p.name}: {e}"
    finally:
        if was_open or (open_when_done and removed):
            open_file(p)
    if not removed:
        return f"No figure in {p.name} matches '{figure}'."
    _remember(p, p.stem)
    return f"Removed {len(removed)} figure(s) from {p.name}: " + "; ".join(removed) + \
        ". The remaining figures are renumbered."


def _warm_up() -> None:
    """Import python-docx and load the equation converter a little after
    start-up, so the first document doesn't pay for it (~0.5 s)."""
    time.sleep(12)
    try:
        import docx  # noqa: F401
        import matplotlib.figure  # noqa: F401  (charts; ~1 s on first import)
        equation_converter()
    except Exception:
        pass


def register(reg) -> None:
    global _memory, _reg
    _memory, _reg = reg.memory, reg
    reg.add("create_document",
            "Make a NEW Word document (.docx), save it and open it. Only when the user "
            "asks for a new document: to add to, update or extend one that exists "
            "(including the one just made, or one still being drafted) use "
            "add_to_document instead. Two ways. content: for something short or already "
            "in the conversation ('save that as a document', 'put this table in Word'); "
            "you write the text now and it's built at once. brief: for anything longer "
            "('write the implementation document for the brake caliper'); a stronger "
            "model drafts it in the background in under a minute and the user is told "
            "when it's ready, so reply at once and carry on. Text format:\n" + FORMAT,
            obj({"title": s("The document's title."),
                 "content": s("The full text, in the format above."),
                 "brief": s("Instead of content: everything the writer needs, since "
                            "it can't see this conversation: purpose, audience, the "
                            "sections wanted, and every fact, number, name and "
                            "requirement from the conversation."),
                 "file_name": s("File name, if the user gave one. Otherwise the title."),
                 "folder": s("Folder, if the user named one. Otherwise their Documents folder."),
                 "table_of_contents": boolean("Add a table of contents (long documents)."),
                 "open_when_done": boolean("Open it in Word when saved (default true).")},
                ["title"]),
            create_document)
    reg.add("add_to_document",
            "Add to an existing Word document: a new section, more detail for an "
            "existing section, a table, equations, a chart, a figure. Use it whenever "
            "the user asks to add to, update or extend a document ('add a section on "
            "cost', 'add more load cases'): never make a new document for that. Works "
            "on a document still being drafted too (it's added once saved). Same text "
            "format as create_document; figure, table and equation numbers carry on. "
            "Never edit a Word document with run_python: if this fails, say why. Figures "
            "come from ```figure blocks (or fill_figure_slots), never from run_python or "
            "generate_image.",
            obj({"path": s("Leave blank for the document made or worked on most "
                           "recently (the usual case, even while it's being drafted). "
                           "Otherwise the file's full path, or the document's title."),
                 "content": s("What to add, in create_document's text format."),
                 "section": s("Heading of the existing section this belongs in: it goes "
                              "at the end of that section, e.g. more load cases into the "
                              "load cases section. Blank: the end of the document."),
                 "open_when_done": boolean("Show it in Word afterwards (default true).")},
                ["content"]),
            add_to_document)
    reg.add("read_document",
            "Read a Word document's text, with its headings, tables and equations. "
            "Use before summarising, checking or changing one, or to see its sections.",
            obj({"path": s("Leave blank for the document made or worked on most "
                           "recently; otherwise its full path or title."),
                 "max_chars": integer("Cap on characters returned.")}),
            read_document)
    reg.add("fill_figure_slots",
            "Put computed figures into a document's empty figure slots ('[Insert "
            "figure: ...]'): a real topology optimisation and its stress, thermal and "
            "convergence results, the design space, a 3D view, flowcharts, charts of the "
            "document's own numbers; a slot with nothing computable is removed. Use when "
            "the user says images are missing. Runs in the background (under a minute) "
            "and they're told when it's done. Never use run_python or generate_image "
            "for document figures.",
            obj({"path": s("Leave blank for the document made or worked on most "
                           "recently; otherwise its full path or title.")}),
            fill_figure_slots)
    reg.add("remove_figure",
            "Remove figures from a Word document (the picture or empty slot and its "
            "caption), by number ('5', '5, 6') or words from the caption; the other "
            "figures are renumbered. Use for wrong, duplicate or unwanted images.",
            obj({"path": s("Leave blank for the document made or worked on most "
                           "recently; otherwise its full path or title."),
                 "figure": s("Which: figure numbers, or words from the caption."),
                 "open_when_done": boolean("Show it in Word afterwards (default true).")},
                ["figure"]),
            remove_figure)
    threading.Thread(target=_warm_up, daemon=True, name="documents-warm-up").start()
