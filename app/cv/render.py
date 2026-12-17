"""Render a built CV dict to ATS-friendly DOCX and PDF (single column, no tables/images, standard headings)."""
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, KeepTogether

HEAD = {
    "en": {"summary": "SUMMARY", "skills": "TECHNICAL SKILLS", "projects": "PROJECTS", "education": "EDUCATION",
           "certs": "CERTIFICATIONS", "langs": "LANGUAGES", "nationality": "Nationality", "gpa": "GPA"},
    "tr": {"summary": "ÖZET", "skills": "TEKNİK YETKİNLİKLER", "projects": "PROJELER", "education": "EĞİTİM",
           "certs": "SERTİFİKALAR", "langs": "DİLLER", "nationality": "Uyruk", "gpa": "Not Ortalaması", "exp": "DENEYİM"},
}

_FONT_READY = False


def _fonts():
    global _FONT_READY
    if _FONT_READY:
        return
    fdir = Path("C:/Windows/Fonts")
    pdfmetrics.registerFont(TTFont("CVSans", str(fdir / "arial.ttf")))
    pdfmetrics.registerFont(TTFont("CVSans-Bold", str(fdir / "arialbd.ttf")))
    pdfmetrics.registerFont(TTFont("CVSans-Italic", str(fdir / "ariali.ttf")))
    from reportlab.lib.fonts import addMapping
    addMapping("CVSans", 0, 0, "CVSans")
    addMapping("CVSans", 1, 0, "CVSans-Bold")
    addMapping("CVSans", 0, 1, "CVSans-Italic")
    addMapping("CVSans", 1, 1, "CVSans-Bold")
    _FONT_READY = True


def _sections(cv):
    """Ordered list of section keys."""
    body = ["experience", "projects"] if not cv["projects_first"] else ["projects", "experience"]
    if cv["education_first"]:
        return ["summary", "education", *body, "skills", "certs", "langs"]
    return ["summary", "skills", *body, "education", "certs", "langs"]


def _exp_heading(cv):
    return HEAD["tr"]["exp"] if cv["lang"] == "tr" else cv["exp_heading"]


def file_stem(cv, job) -> str:
    def clean(s):
        return re.sub(r"[^A-Za-z0-9]+", "_", (s or "").encode("ascii", "ignore").decode())[:40].strip("_")
    return "_".join(x for x in [clean(cv.get("name")), "CV", clean(job.get("company")), clean(job.get("title"))] if x)


# ---------------------------------------------------------------- PDF
def to_pdf(cv: dict, path: Path) -> Path:
    _fonts()
    h = HEAD[cv["lang"]]
    base = ParagraphStyle("b", fontName="CVSans", fontSize=9.6, leading=12.2)
    name = ParagraphStyle("n", parent=base, fontName="CVSans-Bold", fontSize=20, leading=24, alignment=TA_CENTER)
    sub = ParagraphStyle("s", parent=base, fontName="CVSans-Bold", fontSize=11, alignment=TA_CENTER, spaceAfter=2)
    contact = ParagraphStyle("c", parent=base, fontSize=9, alignment=TA_CENTER, textColor="#222222")
    sec = ParagraphStyle("h", parent=base, fontName="CVSans-Bold", fontSize=10.8, spaceBefore=6, spaceAfter=1)
    item = ParagraphStyle("i", parent=base, fontName="CVSans-Bold")
    meta = ParagraphStyle("m", parent=base, fontSize=9, textColor="#333333")
    bullet = ParagraphStyle("bl", parent=base, leftIndent=0)

    def esc(s):
        return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def bullets(lines):
        return ListFlowable([ListItem(Paragraph(esc(t), bullet), leftIndent=12, value="•") for t in lines],
                            bulletType="bullet", start="•", leftIndent=12, bulletFontName="CVSans")

    story = [Paragraph(esc(cv["name"]), name), Paragraph(esc(cv["headline"]), sub),
             Paragraph(esc("  |  ".join(cv["contact"][:3])), contact),
             Paragraph(esc("  |  ".join(cv["contact"][3:] + ([f"{h['nationality']}: {cv['nationality']}"] if cv.get("nationality") else []))), contact)]

    def heading(t):
        story.append(Paragraph(t, sec))
        story.append(HRFlowable(width="100%", thickness=0.6, color="#000000", spaceAfter=3))

    for key in _sections(cv):
        if key == "summary":
            heading(h["summary"]); story.append(Paragraph(esc(cv["summary"]), base))
        elif key == "skills":
            heading(h["skills"])
            for g in cv["skills"]:
                story.append(Paragraph(f"<b>{esc(g['label'])}:</b> {esc(', '.join(g['items']))}", base))
        elif key == "experience":
            heading(_exp_heading(cv))
            for e in cv["experience"]:
                story.append(KeepTogether([Paragraph(esc(e["title"]), item),
                                           Paragraph(esc(f"{e['org']} | {e['location']} | {e['dates']}"), meta),
                                           bullets(e["bullets"]), Spacer(1, 2)]))
        elif key == "projects":
            heading(h["projects"])
            for p in cv["projects"]:
                story.append(KeepTogether([Paragraph(esc(p["name"]), item), Paragraph(esc(p["meta"]), meta),
                                           bullets(p["bullets"]), Spacer(1, 2)]))
        elif key == "education":
            heading(h["education"])
            for e in cv["education"]:
                gpa = f" | {h['gpa']} {e['gpa']}" if e.get("gpa") else ""
                story.append(Paragraph(f"<b>{esc(e['school'])}</b> | {esc(e['degree'])} | {esc(e['dates'])}{esc(gpa)}", base))
        elif key == "certs":
            heading(h["certs"]); story.append(Paragraph(esc(" | ".join(cv["certifications"])), base))
        elif key == "langs":
            heading(h["langs"]); story.append(Paragraph(esc(" | ".join(cv["languages"])), base))

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.1 * cm,
                            bottomMargin=1.1 * cm, title=f"{cv['name']} - CV", author=cv["name"], subject=cv["headline"])
    doc.build(story)
    return path


# ---------------------------------------------------------------- DOCX

def page_count(path: Path) -> int:
    return len(re.findall(rb"/Type\s*/Page[^s]", Path(path).read_bytes()))


def _trim_one(cv: dict) -> bool:
    """Remove the lowest-priority bullet: the last bullet of the longest project, else of the longest experience.
    Every item keeps at least one bullet. Only removes real pieces, never edits text."""
    for section, floor in (("projects", 1), ("experience", 2), ("projects", 0)):
        items = [it for it in cv.get(section, []) if len(it["bullets"]) > max(floor, 1)]
        if items:
            longest = max(reversed(items), key=lambda it: len(it["bullets"]))
            longest["bullets"].pop()
            return True
    return False


def to_pdf_fit(cv: dict, path: Path, max_pages: int = 1, max_trims: int = 6) -> Path:
    """Render; while the PDF is longer than max_pages, drop the lowest-priority bullet and re-render.
    cv is modified in place so the DOCX/text versions match the PDF."""
    to_pdf(cv, path)
    for _ in range(max_trims):
        if page_count(path) <= max_pages or not _trim_one(cv):
            break
        to_pdf(cv, path)
    return path


def to_docx(cv: dict, path: Path) -> Path:
    h = HEAD[cv["lang"]]
    d = Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Cm(1.8)
        s.top_margin = s.bottom_margin = Cm(1.4)
    st = d.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
    st.paragraph_format.space_after = Pt(1)

    def para(text="", bold=False, size=None, align=None, after=1, color=None):
        p = d.add_paragraph()
        if text:
            r = p.add_run(text)
            r.bold = bold
            if size:
                r.font.size = Pt(size)
            if color:
                r.font.color.rgb = RGBColor.from_string(color)
        if align:
            p.alignment = align
        p.paragraph_format.space_after = Pt(after)
        return p

    def heading(t):
        p = para(t, bold=True, size=11, after=2)
        p.paragraph_format.space_before = Pt(8)
        # bottom border line (plain paragraph border, ATS-safe)
        pPr = p._p.get_or_add_pPr()
        from docx.oxml import OxmlElement
        bdr = OxmlElement("w:pBdr")
        b = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "000000")):
            b.set(qn(k), v)
        bdr.append(b)
        pPr.append(bdr)

    def bullets(lines):
        for t in lines:
            p = d.add_paragraph(t, style="List Bullet")
            p.paragraph_format.space_after = Pt(1)

    para(cv["name"], bold=True, size=20, align=WD_ALIGN_PARAGRAPH.CENTER)
    para(cv["headline"], bold=True, size=11, align=WD_ALIGN_PARAGRAPH.CENTER)
    para("  |  ".join(cv["contact"][:3]), size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
    para("  |  ".join(cv["contact"][3:] + ([f"{h['nationality']}: {cv['nationality']}"] if cv.get("nationality") else [])),
         size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

    for key in _sections(cv):
        if key == "summary":
            heading(h["summary"]); para(cv["summary"])
        elif key == "skills":
            heading(h["skills"])
            for g in cv["skills"]:
                p = d.add_paragraph()
                p.add_run(g["label"] + ": ").bold = True
                p.add_run(", ".join(g["items"]))
                p.paragraph_format.space_after = Pt(1)
        elif key == "experience":
            heading(_exp_heading(cv))
            for e in cv["experience"]:
                para(e["title"], bold=True, after=0)
                para(f"{e['org']} | {e['location']} | {e['dates']}", size=9, color="333333")
                bullets(e["bullets"])
        elif key == "projects":
            heading(h["projects"])
            for p in cv["projects"]:
                para(p["name"], bold=True, after=0)
                para(p["meta"], size=9, color="333333")
                bullets(p["bullets"])
        elif key == "education":
            heading(h["education"])
            for e in cv["education"]:
                p = d.add_paragraph()
                p.add_run(e["school"]).bold = True
                p.add_run(f" | {e['degree']} | {e['dates']}" + (f" | {h['gpa']} {e['gpa']}" if e.get("gpa") else ""))
                p.paragraph_format.space_after = Pt(1)
        elif key == "certs":
            heading(h["certs"]); para(" | ".join(cv["certifications"]))
        elif key == "langs":
            heading(h["langs"]); para(" | ".join(cv["languages"]))
    d.core_properties.author = cv["name"]
    d.core_properties.title = f"{cv['name']} - CV"
    d.save(str(path))
    return path


def to_text(cv: dict) -> str:
    """Plain-text preview (what an ATS parser will roughly see)."""
    h = HEAD[cv["lang"]]
    out = [cv["name"], cv["headline"], " | ".join(cv["contact"])]
    for key in _sections(cv):
        if key == "summary":
            out += ["", h["summary"], cv["summary"]]
        elif key == "skills":
            out += ["", h["skills"]] + [f"{g['label']}: {', '.join(g['items'])}" for g in cv["skills"]]
        elif key == "experience":
            out += ["", _exp_heading(cv)]
            for e in cv["experience"]:
                out += [e["title"], f"{e['org']} | {e['location']} | {e['dates']}"] + [f"• {b}" for b in e["bullets"]]
        elif key == "projects":
            out += ["", h["projects"]]
            for p in cv["projects"]:
                out += [p["name"], p["meta"]] + [f"• {b}" for b in p["bullets"]]
        elif key == "education":
            out += ["", h["education"]] + [f"{e['school']} | {e['degree']} | {e['dates']}" + (f" | {h['gpa']} {e['gpa']}" if e.get('gpa') else "")
                                          for e in cv["education"]]
        elif key == "certs":
            out += ["", h["certs"], " | ".join(cv["certifications"])]
        elif key == "langs":
            out += ["", h["langs"], " | ".join(cv["languages"])]
    return "\n".join(out)
