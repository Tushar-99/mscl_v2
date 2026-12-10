# MSCL v2 status talk

A 19-slide Beamer talk (`main.tex` → `main.pdf`) with a speaker script
(`speaker_script/speaker_script.pdf`). It covers Stages 1–8, the EXP-5 execution validation and the under-fill
diagnosis of Stage 8 increment 7 (slide 14).
The visual theme (`assets/theme.tex`) is a "trading terminal" look: a dark band with the guiding question and the
title on every content slide (with a green progress line and a small candlestick chart), a dark ticker footer, and a
full-bleed dark title and closing slide. The body of each slide stays light, because the figures have white
backgrounds, and the semantic colours are unchanged (real = blue, simulation = orange). The theme began as a copy of
the MSCL-LOB talk's theme in `../../mscl_lob/final_presentation/`, which is left unchanged.

The title slide tells the story of the talk in four boxes (build, calibrate, test, find) beside a real AMD chart.
Its drawings use real data, except the small self-exciting-flow sketch in box 2, which is a schematic.

## Where the numbers come from

- `assets/numbers_static.tex`: numbers from Stages 6–8. Each macro names its source report in a comment.
- `assets/numbers_exp5.tex` and `.json`: EXP-5 numbers, written by `make_assets.py` from the EXP-5 results.
- `figures/fig_fill.pdf` and `fig_pass.pdf`: also written by `make_assets.py`.
- `assets/numbers_inc7.tex` and `.json`, `figures/fig_toward.pdf`: the under-fill diagnosis, written by
  `make_assets_inc7.py` from `runs/stage8_inc7/` (decomposition, replay fill types, no-order control, attribution,
  M6 check).
- `assets/title_art.tex`: drawing data for the title slide, the header candlesticks and the closing slide, written by
  `make_title_art.py` from `data/flow/real/2019-12-30/AMD.grid.arrow`: AMD's 10-minute and 20-minute candles of the
  mid price on 30 Dec 2019, and its book at 11:00 that day. Box 4 of the title slide uses the EXP-5 macros.

The slides and the speaker script use the same macros, so they cannot disagree.

## Rebuild

```bash
cd mscl_v2/presentation
# 1. EXP-5 numbers and figures. The default input is runs/stage8_inc6/exp5_results.json(.gz); a path may be given instead.
/home/s24124/venv/bin/python make_assets.py
# 1b. under-fill diagnosis numbers and figure (Stage 8 increment 7)
/home/s24124/venv/bin/python make_assets_inc7.py
# 1c. title-slide drawing data (needs pyarrow: the repository venv)
../.venv/bin/python make_title_art.py
# 2. slides
PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH latexmk -pdf main.tex
# 3. speaker script (the narration lives in make_speaker_script.py)
cd speaker_script
/home/s24124/venv/bin/python make_speaker_script.py
PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH latexmk -pdf speaker_script.tex
```

The figures use the Fira fonts in `/home/s24124/fin_cer/final_presentation/fonts`. The colour palette (real = blue,
simulation = orange, naive rule = green) passed the colour-vision check from the dataviz skill.

The speaker script lists a time for each slide, from its word count at 140 words per minute.
The talk runs to about 13.7 minutes.
