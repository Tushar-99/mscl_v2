# Shock the Market, Not the Statistics: research talk on MSCL v2

A Beamer research talk (`main.tex` → `main.pdf`) with a speaker script
(`speaker_script/speaker_script.pdf`). It takes its title, framing and references from our paper abstract,
*Shock the Market, Not the Statistics: Mechanism-Space Control for Closed-Loop Interventional Limit Order Book
Simulation* (Chaturvedi and Thakur, IIT Mandi). Its evidence comes only from MSCL v2. It is not compared with the first
simulator.

## Structure

The talk follows the sections of a paper. The current section is shown in the header band (`\papersec`), and each
result slide names its research question (`\rqtag`).

| Slides | Section | Content |
|---|---|---|
| 1 | Title | the argument in four cards: target, build, test, find |
| 2–5 | §1 Introduction | why the reaction matters; outcome statistics vs the interventional law P\*(Y \| c, do(a)); research questions and contributions; related work |
| 6–8 | §2 Method | the simulator; the order-flow layers and agents; the fill reference and the paired impact probes, with assumptions A1–A3 |
| 9 | §3 Evaluation | data, held-out days, and the rules fixed in advance |
| 10–15 | §4 Results | RQ1 state (10); RQ2a fills (11–12); RQ2b impact (13); RQ3 cause (14–15) |
| 16–17 | §5 Discussion | what is supported, threats to validity, conclusion and next steps |
| 18–19 | | references (22 entries); thank you |
| B1–B4 | Backup | firewall audit; Python and RL; fill-test design; where the simulator stands (not numbered) |

The answers to the research questions are: RQ1 mostly yes (held-out J 4.43 → 2.84); RQ2a not yet (31 % of execution
tests pass); RQ2b no (impact exponent 0.78, 81 % left after an hour); RQ3 found (thin queues are not traded down to
their end). The literature impact ranges (δ 0.4–0.7, Y of order 1, ½–⅔ remains) are shown as diagnostics, not as
acceptance criteria.

## Theme

The visual theme (`assets/theme.tex`) is a "trading terminal" look:
- every content slide has a dark band with the guiding question, the title, the paper section, a green progress line
  and a small candlestick chart;
- a dark footer carries the short title and the slide number;
- the title and closing slides are full-bleed and dark.

The body of each slide stays light. All plots share one style (`figstyle.py`): light panels with white grid lines,
Fira Mono tick labels and upper-case panel tags, as in the header band. The semantic colours are: real = blue,
simulation = orange, order flow alone = grey. The theme began as a copy of the MSCL-LOB talk's theme in
`../../mscl_lob/final_presentation/`, which is left unchanged.

The title slide draws a real AMD chart. Of its four cards, two use real data: card 02 (the AMD book) and card 04 (the
EXP-5 fill shares). Cards 01 and 03 are schematics.

## Where the numbers come from

- `assets/numbers_static.tex`: numbers from Stages 6–8, including the Experiment 14 impact probes. Each macro names
  its source report in a comment.
- `assets/numbers_exp5.tex` and `.json`, `figures/fig_fill.pdf` and `fig_pass.pdf`: EXP-5, written by
  `make_assets.py` from the EXP-5 results.
- `assets/numbers_inc7.tex` and `.json`, `figures/fig_toward.pdf`: the under-fill diagnosis, written by
  `make_assets_inc7.py` from `runs/stage8_inc7/`. This covers the decomposition, the replay fill types, the no-order
  control, the attribution and the M6 check.
- `figures/fig_impact.pdf`: the paired live/dry impact probes of Experiment 14, written by `make_fig_impact.py` from
  `runs/stage7_inc5/probe_labc.json` (with agents) and `probe_m3qdr.json` (order flow alone).
- `assets/title_art.tex`: drawing data for the title slide, the header candlesticks and the closing slide, written by
  `make_title_art.py` from `data/flow/real/2019-12-30/AMD.grid.arrow`.

The slides and the speaker script use the same macros, so they cannot disagree. The three figure scripts import
`figstyle.py`; rerunning them does not change any number.

## Rebuild

```bash
cd mscl_v2/presentation
# 1. EXP-5 numbers and figures. The default input is runs/stage8_inc6/exp5_results.json(.gz); a path may be given instead.
/home/s24124/venv/bin/python make_assets.py
# 1b. under-fill diagnosis numbers and figure (Stage 8 increment 7)
/home/s24124/venv/bin/python make_assets_inc7.py
# 1c. impact figure (Experiment 14, Stage 7 increment 5)
/home/s24124/venv/bin/python make_fig_impact.py
# 1d. title-slide drawing data (needs pyarrow: the repository venv)
../.venv/bin/python make_title_art.py
# 2. slides
PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH latexmk -pdf main.tex
# 3. speaker script (the narration lives in make_speaker_script.py)
cd speaker_script
/home/s24124/venv/bin/python make_speaker_script.py
PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH latexmk -pdf speaker_script.tex
```

The figures use the Fira fonts in `/home/s24124/fin_cer/final_presentation/fonts`. The colour palette passed the
colour-vision check from the dataviz skill.

The speaker script gives a time for each slide, from its word count at 140 words per minute. It also has notes for
the backup slides and a Q&A section. The talk runs to about 14 minutes (about 13 minutes at 150 words per minute).
