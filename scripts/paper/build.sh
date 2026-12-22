#!/bin/bash
# tables, figures, PDF and page images of the paper;  build.sh [PAGE_IMAGE_DIR]
cd "$(dirname "$0")/../.."; export PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH
/home/s24124/venv/bin/python scripts/paper/make_tables.py || exit 1
(cd paper && latexmk -pdf -interaction=nonstopmode main.tex > build.log 2>&1); grep -E "^Overfull|ndefined|^!" paper/main.log | head -20; grep -h "Output written" paper/main.log
[ -n "$1" ] && mkdir -p "$1" && rm -f "$1"/p*.png && /home/s24124/fin_cer/.venv/bin/python - "$1" <<'PY'
import sys, pypdfium2 as P
d = P.PdfDocument('paper/main.pdf')
for i in range(len(d)): d[i].render(scale=1.5).to_pil().save(f'{sys.argv[1]}/p{i+1:02d}.png')
print(len(d), 'pages')
PY
