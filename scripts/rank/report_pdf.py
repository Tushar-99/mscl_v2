"""Typeset reports/ranking_study.md as a PDF with its figures (vector versions).
    /home/s24124/fin_cer/.venv/bin/python scripts/rank/report_pdf.py reports/ranking_study.md [FOOTER_LABEL]
Reuses the Markdown -> XeLaTeX converter, fonts and TinyTeX of the fin_cer talk tools (markdown-it-py, IBM Plex),
adding images and this project's title line and footer."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = Path("/home/s24124/fin_cer/final_presentation/tools/md_to_pdf.py")
spec = importlib.util.spec_from_file_location("md_to_pdf", TOOL)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

src = Path(sys.argv[1]).resolve()
LABEL = sys.argv[2] if len(sys.argv) > 2 else "Ranking study"
_d = re.search(r"^(\d{1,2} [A-Z][a-z]+ \d{4})\.", src.read_text(), flags=re.M)
DATE = _d.group(1) if _d else "22 December 2026"  # the report's own dated first line
md = src.read_text(encoding="utf-8")
# images become placeholder paragraphs, swapped for \includegraphics after conversion (PDF version if present)
md = re.sub(r"^!\[[^\]]*\]\(([^)]+)\)\s*$", lambda m: f"IMGSTART{m[1]}IMGEND", md, flags=re.M)
tex, label = M.convert(md, dict(subject=LABEL + " result", section_newpage=False, small_tables="all"))
tex = tex.replace("\\enspace " + label + "}", "\\enspace " + LABEL + "}", 1)


def img(m):
    p = (src.parent / m[1].replace(r"\_", "_")).resolve()
    pdf = p.with_suffix(".pdf")
    return (r"\par\vspace{2pt}\noindent\includegraphics[width=\linewidth]{" + str(pdf if pdf.exists() else p)
            + r"}\par\vspace{2pt}")


tex = re.sub(r"IMGSTART(.+?)IMGEND", img, tex)
tex = tex.replace(r"\usepackage{xcolor}", r"\usepackage{xcolor}\usepackage{graphicx}", 1)
tex = tex.replace("Wrong Signs\\enspace", "MSCL v2\\enspace").replace("pdfauthor={Tushar Chaturvedi}", "pdfauthor={}")
tex = re.sub(r"\{\\color\{muted\}Tushar Chaturvedi.*?IIT Mandi\\par\}",
             lambda m: r"{\color{muted}MSCL v2 simulator\enspace\textperiodcentered\enspace "
                       + os.environ.get("REPORT_KIND", "confirmatory test")
                       + r"\enspace\textperiodcentered\enspace " + DATE + r"\par}", tex, flags=re.S)
xelatex = M.TINYTEX / "xelatex"
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "doc.tex").write_text(tex, encoding="utf-8")
    for _ in range(2):
        r = subprocess.run([str(xelatex), "-interaction=nonstopmode", "-halt-on-error", "doc.tex"], cwd=tmp,
                           capture_output=True, text=True, env=dict(os.environ))
        if r.returncode:
            sys.exit("XeLaTeX failed\n" + r.stdout[-3000:])
    log = (Path(tmp) / "doc.log").read_text(errors="replace")
    missing = sorted(set(re.findall(r"Missing character: There is no (\S+)", log)))
    boxes = re.findall(r"Overfull \\[hv]box[^\n]*", log)
    shutil.copy(Path(tmp) / "doc.pdf", src.with_suffix(".pdf"))
print("wrote", src.with_suffix(".pdf"), "| overfull", len(boxes), "| missing glyphs", missing)
