"""Render a JSON Resume to PDF: Jinja2 -> LaTeX -> tectonic, or Jinja2 -> HTML -> WeasyPrint."""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import jinja2

log = logging.getLogger(__name__)
TEMPLATES = Path(__file__).parent / "templates"

_TEX_ESC = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def tex_escape(s) -> str:
    return re.sub(r"[\\&%$#_{}~^]", lambda m: _TEX_ESC[m.group()], str(s or ""))


def fmt_date(value) -> str:
    """'2024-05' -> 'May 2024', '2025-08-05' -> '5 Aug 2025', 'Present' stays."""
    v = str(value or "").strip()
    for fmt, out in (("%Y-%m-%d", "%-d %b %Y"), ("%Y-%m", "%b %Y"), ("%Y", "%Y")):
        try:
            return datetime.strptime(v, fmt).strftime(out)
        except ValueError:
            continue
    return v


def _context(resume: dict) -> dict:
    b = resume.get("basics", {})
    loc = b.get("location", {}) or {}
    contact = [x for x in (b.get("email"), b.get("phone"), ", ".join(filter(None, [loc.get("city"), loc.get("region")]))) if x]
    contact += [p.get("url") for p in b.get("profiles", []) if p.get("url")]
    if b.get("url"):
        contact.append(b["url"])
    r = dict(resume)
    r.setdefault("projects", [])
    for p in r["projects"]:
        p.setdefault("type", "portfolio")
        p.setdefault("highlights", [])
    return {"r": r, "b": b, "contact": contact}


def render_html(resume: dict) -> str:
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), autoescape=True)
    env.filters["d"] = fmt_date
    return env.get_template("resume.html.j2").render(**_context(resume))


def render_tex(resume: dict) -> str:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATES),
        block_start_string="((*", block_end_string="*))",
        variable_start_string="<<", variable_end_string=">>",
        comment_start_string="((#", comment_end_string="#))",
        autoescape=False,
    )
    env.filters["d"] = fmt_date
    env.filters["tex"] = tex_escape
    return env.get_template("resume.tex.j2").render(**_context(resume))


def render_pdf(resume: dict, out: Path, engine: str = "auto") -> str:
    """Write out (a .pdf path). Returns the engine used: 'tectonic' or 'weasyprint'."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if engine in ("auto", "tectonic") and shutil.which("tectonic"):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tex = Path(tmp) / "resume.tex"
                tex.write_text(render_tex(resume))
                subprocess.run(["tectonic", "--chatter", "minimal", str(tex)], cwd=tmp, check=True, capture_output=True, timeout=180)
                shutil.copy(Path(tmp) / "resume.pdf", out)
            return "tectonic"
        except Exception as e:
            if engine == "tectonic":
                raise
            log.warning("tectonic failed (%s); falling back to WeasyPrint", e)
    import weasyprint

    html = render_html(resume)
    out.with_suffix(".html").write_text(html)
    weasyprint.HTML(string=html, base_url=str(TEMPLATES)).write_pdf(out)
    return "weasyprint"
