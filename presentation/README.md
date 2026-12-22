# Shock the Market, Not the Statistics: research talk on MSCL v2

A Beamer research talk (`main.tex` → `main.pdf`) with a speaker script
(`speaker_script/speaker_script.pdf`). It takes its title, framing and references from our paper abstract,
*Shock the Market, Not the Statistics: Mechanism-Space Control for Closed-Loop Interventional Limit Order Book
Simulation* (Chaturvedi and Thakur, IIT Mandi). Its evidence comes only from MSCL v2. It is not compared with the first
simulator.

## Minimal version

`main_minimal.tex` → `main_minimal.pdf` (and the image-based `Shock_the_Market_minimal.pptx`) is the short talk:
21 slides: outline, motivation, the problem, related work, method, data, Q1–Q4, conclusion, limitations and
future work, references, thank you. It follows the storyline of the plain minimal outline, uses the same theme, numbers and references
as `main.tex`, and reuses seven of its frames. It is a separate file, so edit it directly. Build it with
`latexmk -pdf main_minimal.tex`.

## Structure

The talk follows the visual style of the BRACE deck (`assets/talk_theme.tex`, adapted from BRACE's
`brace_v3_theme.tex`). It tells one research story in 25 slides, organised around four questions, with an outline slide after the title. Each content slide
carries the same chips at the top right: the question (Q1–Q4), a verdict pill (YES, OPEN, CLOSER, FOUND) and the kind
of evidence (OUR RESULT, OUR METHOD, FROM THE LITERATURE, PRE-REGISTERED, EXPLORATORY). A source strip at the bottom
gives the numbered references used on the slide.

| Slides | Block | Content |
|---|---|---|
| 1 | Title | event logo (IIT Kharagpur Platinum Jubilee); "THE IDEA" panel with recorded numbers: the queue statistic agrees (0.37 vs 0.37), the fill reaction does not (0.11 vs 0.05, 0.07 after the fix); fill tests passing 31 → 36 % |
| 2 | Outline | six parts with their slide ranges; how to read the chips and colours |
| 3–6 | Introduction | why the reaction matters (impact, fills, square-root law); the problem: same statistics, different reaction, target P\*(Y \| c, do(a)); related work, six simulator families and "this work"; the four questions and four contributions |
| 7–9 | Method | mechanism-space control in a closed loop (mechanism space θ, exact exchange with its dry twin, our strategy); how the reaction is measured (fill reference with its assumptions, paired impact probes); the models compared, one mechanism per row |
| 10 | Data | development data, fill tests, impact probes; confirmation data (new stocks, later days); other exchanges |
| 11–12 | Q1 the state | YES: each mechanism beats the model before it (fig_ladder); agents cut held-out error J 4.43 → 2.44 in 8 of 8 (fig_heldout) |
| 13–14 | Q2 the reaction | OPEN: passive fills too slow in the first second, 31 % of tests pass (fig_fill); CLOSER: impact exponent 0.92 → 0.78, share left 99 → 81 % (fig_impact) |
| 15–17 | Q3 the cause | FOUND: the statistics agree while the fills do not; the last order at a price waits for a sweep (fig_toward); the fix, queue-sized market orders, 31 → 36 % (fig_fill_m7) |
| 18–21 | Q4 confirmation | the frozen design; the six pre-registered tests on 40 new stock-eras and 24 stocks on later days; the same tests stock by stock (fig_confirm_j); other exchanges (exploratory, fig_venues) |
| 22 | Answers | one row per question: verdict, key comparison, scope; where to use the simulator and where not yet |
| 23 | Outlook | limitations, each paired with its future work |
| 24–25 | | references (22 entries, numbered in order of first use, `assets/refs.tex`); thank you |

Until the pre-registered analysis has written `assets/numbers_confirm.tex` with its results, slides 19, 20 and 22 show
the confirmation as pending (grey pills, a placeholder panel instead of the per-stock figure); no number is shown
before it exists. The switch is automatic (`\ifcfready` in `main.tex`).

The previous paper-style deck (seven paper sections, 26 pages) is kept in `archive/main_paper_style.tex` and `.pdf`,
with its theme in `archive/theme_paper_style.tex` (also still in `assets/theme.tex`). To rebuild it, copy it back
next to `main.tex`.

## Theme

The pages are 16:10 (160 x 100 mm), so they fill a 16:10 laptop screen; on a 16:9 projector they get thin side bars.
The look follows BRACE: a navy top bar with a green accent, the title in navy, a hairline under it, and a light footer
with the short title, the authors and the slide number. The title and closing slides are navy, with a decorative
candle strip (a seeded random walk, not data) and the event logo on a white card. The colours keep one meaning on every
slide and in every figure: real data = blue, our simulator = orange, classical baselines = grey; green and red are
verdicts, and gold marks the literature and exploratory material. All plots share one style (`figstyle.py`).

## Where the numbers come from

- `assets/numbers_static.tex`: numbers from Stages 6–8, including the Experiment 14 impact probes. Each macro names
  its source report in a comment.
- `assets/numbers_exp5.tex` and `.json`, `figures/fig_fill.pdf` (and `fig_pass.pdf`, no longer shown): EXP-5, written by
  `make_assets.py` from the EXP-5 results.
- `assets/numbers_inc7.tex` and `.json`, `figures/fig_toward.pdf`: the under-fill diagnosis, written by
  `make_assets_inc7.py` from `runs/stage8_inc7/`. This covers the decomposition, the replay fill types, the no-order
  control, the attribution and the M6 check.
- `figures/fig_impact.pdf`: the paired live/dry impact probes of Experiment 14, written by `make_fig_impact.py` from
  `runs/stage7_inc5/probe_labc.json` (with agents) and `probe_m3qdr.json` (order flow alone).
- `figures/fig_ladder.pdf` and `fig_heldout.pdf`: the baseline comparisons, written by `make_fig_wins.py` from numbers
  copied out of `reports/stage7_increment2.md`, `3.md`, `10.md` and the increment 8 held-out screen (sources in the
  script header).
- `assets/numbers_m7.tex`: the fill tests rerun with queue-sized market orders (`make_assets_m7.py`).
- `assets/numbers_confirm.tex`, `figures/fig_venues.pdf` (and `fig_confirm_ll.pdf`, `fig_confirm_j.pdf`): the
  confirmation study, written by `make_assets_confirm.py` and `make_fig_confirm.py` from `runs/confirm/`.
- `assets/numbers_exp5oot.tex`: the secondary fill tests on the later days (one line on slide 19, shown only once both
  agent folds are analysed), written by `make_assets_exp5oot.py` from `runs/confirm/exp5_oot_f{0,1}/exp5_results.json`,
  with the development days of 2025–26 as the like-for-like yardstick.
- `assets/refs.tex`: the references, in order of first use; `assets/logo_iitkgp.png`: the event logo.
- `assets/title_art.tex`: drawing data of the previous deck's title slide (`make_title_art.py`); not used by the
  current deck.

The slides and the speaker script use the same macros, so they cannot disagree. The four figure scripts import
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
# 1d. baseline comparison figures
/home/s24124/venv/bin/python make_fig_wins.py
# 1e. queue-sized market orders and the confirmation study
/home/s24124/venv/bin/python make_assets_m7.py
/home/s24124/venv/bin/python make_assets_confirm.py
/home/s24124/venv/bin/python make_fig_confirm.py
# 2. slides
PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH latexmk -pdf main.tex
# 3. speaker script (the narration lives in make_speaker_script.py)
cd speaker_script
/home/s24124/venv/bin/python make_speaker_script.py
PATH=/home/s24124/fin_cer/.tools/.TinyTeX/bin/x86_64-linux:$PATH latexmk -pdf speaker_script.tex
```

The figures use the Fira fonts in `/home/s24124/fin_cer/final_presentation/fonts`. The colour palette passed the
colour-vision check from the dataviz skill.

The speaker script gives a time for each slide, from its word count at 140 words per minute. It also has presenter
notes, a Q&A section and a plain-words glossary. The narration is written for judges and a mixed audience: each idea
comes first as a plain picture, then with its technical name and number. The talk runs to about 17.5 minutes (about
16 minutes at 150 words per minute); the script says what to cut for 10 minutes.
