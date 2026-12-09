# MSCL v2 status talk

An 18-slide Beamer talk (`main.tex` → `main.pdf`) with a speaker script
(`speaker_script/speaker_script.pdf`). It covers Stages 1–8 and the EXP-5 execution validation.
The visual theme (`assets/theme.tex`) is copied from the MSCL-LOB talk in `../../mscl_lob/final_presentation/`,
which is left unchanged.

## Where the numbers come from

- `assets/numbers_static.tex`: numbers from Stages 6–8. Each macro names its source report in a comment.
- `assets/numbers_exp5.tex` and `.json`: EXP-5 numbers, written by `make_assets.py` from the EXP-5 results.
- `figures/fig_fill.pdf` and `fig_pass.pdf`: also written by `make_assets.py`.

The slides and the speaker script use the same macros, so they cannot disagree.

## Rebuild

```bash
cd mscl_v2/presentation
# 1. EXP-5 numbers and figures. The default input is runs/stage8_inc6/exp5_results.json(.gz); a path may be given instead.
/home/s24124/venv/bin/python make_assets.py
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
The talk runs to about 12 minutes.
