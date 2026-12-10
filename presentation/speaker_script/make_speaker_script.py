"""Speaker script of the MSCL v2 status talk (../main.tex): writes speaker_script.tex.

The narration uses the same number macros as the slides (../assets/numbers_static.tex, numbers_exp5.tex and
numbers_inc7.tex), so the script and the slides cannot disagree. Durations come from the spoken word count at 140 words per minute (a number
macro counts as one word). Re-run after `make_assets.py` / `make_assets_inc7.py` and compile with pdfLaTeX (twice).
"""

from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
WPM = 140

S = [
    dict(n=1, title="MSCL v2: an order-level market simulator, tested against the real queue", part="Opening",
         link=None,
         text=r"""Good morning. This talk is a status report on MSCL v2, the second version of our limit order book
simulator. The four boxes at the bottom of this slide are the whole story. We \stress{built} an exact exchange; we
\stress{calibrated} a crowd of other traders; we \stress{tested} the simulator's fills, order by order, against the
real queue of the Nasdaq order book; and we \stress{found} that simulated passive orders fill too slowly.
\pausecue{} The short answer is that the exchange is exact, the crowd is close, and execution is \stress{not yet
credible}. I will show you exactly where it fails.""",
         trans=r"""Let me start with why there is a second version at all.""",
         notes=r"""MSCL v2 lives in the repository mscl\_v2 (Rust workspace + Python package). Status as of 10 Dec 2026:
Stages 1--7 done, Stage 8 increments 1--7 done (increment 7: under-fill diagnosis); G8 kept open (user decision,
9 Dec). Title figure: the chart is AMD on 30 Dec 2019, real 10-minute candles of the mid price (decoration only). Box 1
shows the real AMD book at 11:00 that day; box 2 is a schematic of self-exciting order flow (not data); box 4 shows the
EXP-5 era A shares filled within 1\,s (\exFillAOneExact{} real, \exFillAOneSim{} simulated)."""),
    dict(n=2, title="The first simulator taught us where realism breaks", part="Motivation",
         link=r"""Why build a second simulator at all?""",
         text=r"""Our first simulator, MSCL-LOB, gave a market that reacted, but its impact was \stress{not realistic}
by the rule we had fixed in advance. Working on it taught us where realism breaks. Coarse price levels merged
\evSpread{} real ticks on small-tick stocks. And fills from naive rules, such as ``my price was touched'', were off by
up to two or three times on real data. \pausecue{} So version two follows four rules. Model every message and every
order. Validate against \stress{model-free} references. Put a firewall between the strategy and the exchange. And fix
the gates in advance, so that a failure is written down, never tuned away.""",
         trans=r"""Here is what the simulator is made of.""",
         notes=r"""EV-04 (median spreads 5--7 ticks on AMD, MSFT), EV-06 (touch rule doubles 1-s full-fill on small-tick
names; trade-through cuts it to a third on INTC), EV-09 (real orders' fills confounded by owners' cancels). v1
verdict: REPORT 6.18, MSCL not realistic by rule (late relaxation slope)."""),
    dict(n=3, title="An exact exchange, a calibrated crowd, and a firewall", part="Design",
         link=r"""What is the simulator made of?""",
         text=r"""At the centre is a matching engine with price--time priority, hidden orders and halts. Three sources
feed it: the \stress{real} Nasdaq data, a calibrated \stress{background flow}, and \stress{agents} such as executors and
market makers. A strategy, in Python or Rust, sees the market only through a firewall of latency and feeds. \pausecue{}
There are three modes: plain replay; replay with our orders injected into real queues; and the closed loop, where the
real book is the starting point and then the simulated crowd reacts. Everything is reproducible to the byte.""",
         trans=r"""None of this matters unless the exchange itself is right.""",
         notes=r"""Crates: mscl-core, book, engine, md (publisher), kernel (event loop, latency, RNG), flow (M0--M6),
agents (L-B executors, L-C market makers), py (PyO3), io, data, tools. Keyed Philox streams; event-log SHA-256; run
manifests."""),
    dict(n=4, title="The exchange reproduces every real message", part="Engine and data",
         link=r"""Can we trust the matching engine and the data under it?""",
         text=r"""We replayed \stress{\sxConfDays{} real stock-days}, \sxConfMsgs{} million messages, through the
engine. Not one message disagreed. The engine also survived \sxFuzz{} fuzzed messages and differential tests against
an independent Python engine. \pausecue{} The data are Nasdaq TotalView-ITCH: \sxRawDays{} days, \sxRawMsgs{} billion
messages, \sxSymDays{} clean symbol-days. We develop on four stocks, AMD and Microsoft with small ticks, Intel and
Nvidia with large ticks, in two eras: 2019 to 2021, and 2025 to 2026. The data tell us what the simulator must handle:
hidden executions are \evHidden{} percent of volume, and up to \evFleeting{} percent of cancelled orders live less
than a millisecond.""",
         trans=r"""With an exact exchange, the hard part is the crowd.""",
         notes=r"""Throughput \sxReplayRate{} M msg/s replay, \sxMatchRate{} M msg/s matching per core; kernel soak
\sxSoak{} M events over 32 seeds, 0 violations; \sxLobster{} M LOBSTER rows equal the independent BRACE rebuild;
strict FIFO explains \evFifo\,\% of executions (EV-07), so priority classes are needed."""),
    dict(n=5, title="Each step of the background model earns its place on held-out days", part="Background flow",
         link=r"""How is the crowd of other traders modelled?""",
         text=r"""The background is built as a ladder, and each step must pay for itself on days the model has not
seen. M zero is a Poisson baseline. M one adds queue-reactive arrival rates and cancellations by age: it gains
\sxMoneGain{} nats per event. M two stratifies the cancellation hazard at and behind the best, which repairs the drift
of queue sizes. M three adds Hawkes excitation: another \sxMthreeGain{} nats per arrival. \pausecue{} Out of sample,
Tier A failures fall from \sxTierAMone{} of 64 for M one to \sxTierAMthree{} for the M three family. Four more ideas
were built, tested in the closed loop, and dropped, because none improved it enough.""",
         trans=r"""The background alone still had one big failure: volatility.""",
         notes=r"""Tier A = the must-pass metrics of benchmark\_design.md (book state, order flow, execution, price
formation). M4 level-age multipliers (S7 inc. 7), M5 state-modulated excitation (inc. 8), M6 hit-queue market orders
(inc. 9), EV-20 level-formation burst (inc. 4)."""),
    dict(n=6, title="Agents bring back volatility; impact stays too large", part="Agents and impact",
         link=r"""Does adding strategic participants make the market realistic?""",
         text=r"""Simulated one-minute volatility was three to seven times too low. What fixed it was a layer of
agents: metaorder executors and a market maker, on top of the background, calibrated by simulated moments. On held-out
days the moment distance falls in \stress{\sxAgentWins{} of 8} stock-eras, for Intel 2019 from \sxJIntcBefore{} to
\sxJIntcAfter, and volatility reaches the real level in \sxVolOk{} of 8. \pausecue{} But the price response to a large
trader is \stress{not realistic}. The square-root law fails: the exponent is \sxImpDelta{} instead of about one half,
the amplitude \sxImpY{} instead of below one, and \sxImpLeft{} percent of the peak is still there after an hour. We
report this as a limit and do not tune it away.""",
         trans=r"""So did the crowd pass its gate?""",
         notes=r"""J = mean squared error of 13 closed-loop moments in units of the real across-day sd. Impact protocol:
a probe agent runs one TWAP metaorder; a dry twin on the same seed gives the counterfactual (Experiment 14). Background
alone: exponent 0.92, amplitude 13, no decay. price\_formation.md \S5 forbids tuning to the literature."""),
    dict(n=7, title="Stage 7 closed with its failures written down", part="Gate G7",
         link=r"""Did the calibrated crowd pass its gate?""",
         text=r"""No, not as written. The agents lower the held-out moment distance from \sxJBg{} to \sxJSel. But the
background alone passes \stress{more} Tier A checks: \sxTierABg{} of 64 against \sxTierASel. There were no runaways in
\sxRunawayRuns{} closed-loop runs. On synthetic data, the background's parameters come back within \sxBias{} percent,
but their intervals under-cover, and the agents' parameters are \stress{not identified}. \pausecue{} We closed the stage
as passed with documented failures. The agents trade order-flow realism for state realism, and that trade-off is
recorded, not hidden.""",
         trans=r"""Next: can a strategy cheat inside this market?""",
         notes=r"""reports/stage7\_increment10.md. Selected configuration per stock-era: the lower held-out J of
Experiments 12 and 13 (selection-optimistic). The agents lose 13 Tier A cells (sweep profile, cancel position, book
shape, imbalance), 8 of them on AMD C."""),
    dict(n=8, title="Strategies see only what a real trader would see", part="Firewall and accounts",
         link=r"""Can a strategy cheat inside the simulator?""",
         text=r"""A simulator that leaks information makes every strategy look better than it is. So we audit the
firewall by perturbation: each run is repeated with engine-only information changed, and every strategy input must stay
the same. \pausecue{} The audit \stress{found two leaks}: report sequence numbers counted hidden events, and shared
order ids counted orders the strategy never saw. Both are fixed, and with either fix undone the audit fails again.
Accounts are exact: cash plus position times price equals realised minus fees plus unrealised, in integers.""",
         trans=r"""With a sealed market, researchers need a way in.""",
         notes=r"""T-19 audit with probed strategies (MBO, MBP-5, L1; three latency profiles). Canary hidden orders of
sizes 7717, 31337, 4242, 9901 never reach a strategy. T-16: same engine stream (\sxTsixteen{} events) for strategy and
background orders. Pre-trade risk rejects are local, with no latency."""),
    dict(n=9, title="Strategies, scenarios and RL run from Python", part="Python and RL",
         link=r"""Can a researcher use it?""",
         text=r"""Everything runs from Python. A closed-loop set-up from Python gives the \stress{same event-log hash}
as the Rust tool. Seven reference strategies, from TWAP to an Avellaneda--Stoikov market maker, pass all \sxSmoke{}
smoke runs, including halts, an empty side of the book and binding risk limits. \pausecue{} For reinforcement learning
there is a Gymnasium environment. Its train, tune and test splits must use disjoint, time-ordered dates, and \stress{test
episodes are refused while training}.""",
         trans=r"""The tooling is ready. The question is whether its fills can be trusted.""",
         notes=r"""Reference strategies are probes of the simulator, not candidate strategies; parameters fixed, not
tuned. RL adapter: mscl\_v2.rl.MSCLEnv, tests RL-1--RL-7; phases train, tune, test move forward only (C-01)."""),
    dict(n=10, title="EXP-5: every simulated fill checked against the real queue", part="Execution validation design",
         link=r"""How do we validate execution without trusting any model?""",
         text=r"""We place a hypothetical order that never cancels into the \stress{real} queue, and replay the day: no
model is involved. Then we place the \stress{same order at the same moment} in the simulator, warm-started from the real
book, and compare. \pausecue{} The design covers \exDays{} stock-days with three thousand entry times each, and varies
side, size, placement and latency. That is \exRunsM{} million simulated runs. A trick makes it affordable: one warm pass
per day, forked at each entry, and we proved that a fork equals a fresh run. The rule was fixed in advance: the
simulated fill probability must lie within the day-to-day band of the replay on at least 90 percent of days.""",
         trans=r"""Here is the first result.""",
         notes=r"""Replay rules (EV-06): strict, exact and upper. Sizes 1 lot, median add size, 5x median; placement
join, one tick behind, inside (spread $\geq 3$ ticks); latency 0, 50 \textmu s, 1 ms; horizons 0.1, 1, 10, 60 s
(300 s for deep queues). 8 seeds, 256 for 300 entries per day (no posterior to draw parameters from). \exFailedRuns{}
failed runs; \exCpuH{} CPU-hours. Fork test: crates/mscl-tools/tests/fork.rs."""),
    dict(n=11, title="Simulated passive orders fill too slowly", part="Result 1",
         link=r"""Does a resting order fill as often in simulation as in the real queue?""",
         text=r"""This is the probability that an order joining the best queue has any fill within a horizon. Blue is the
real queue, orange the simulation. \pausecue{} In the first second, \stress{\exFillAOneExact} of real-queue orders fill
in era A, but only \stress{\exFillAOneSim} in simulation. In era C it is \exFillCOneExact{} against \exFillCOneSim. The
gap closes by one minute. So simulated passive orders fill \stress{too slowly}, most of all at short horizons.""",
         trans=r"""Is that a small miss, or a failure by our rule?""",
         notes=r"""Means over stocks, sizes and queue-ahead terciles (coarse cells). At 60 s: era A \exFillASixtyExact{}
vs \exFillASixtySim; era C \exFillCSixtyExact{} vs \exFillCSixtySim. The replay's strict--upper interval is narrower
than its line. Green dashed: the naive touch rule on the real replay."""),
    dict(n=12, title="Most cells fail the rule; markouts fail most", part="Result 2",
         link=r"""Is execution credible by the rule we fixed in advance?""",
         text=r"""By our rule, it is not. Across all fine cells and horizons, \stress{\exPass{} of \exCells} tests pass,
\exShare{} percent. Where fill probability fails, the simulation under-fills \exUnder{} times and over-fills
\exOver{} times. Markouts after a fill fail most: almost none pass at a tenth of a second. \pausecue{} Two more facts.
The background alone passes more fill tests than the configuration with agents, \exAnyBg{} against \exAnySel{} percent.
And some failures are cells where the real fill probability is zero on every day, so any simulated fill fails. So the
EXP-5 condition of gate G8 is \stress{\exMet{} as written}.""",
         trans=r"""Where does this error come from?""",
         notes=r"""Fine cell = placement x size x queue-ahead tercile x spread bin x volatility tercile; a cell needs
$\geq 3$ days with $\geq 5$ entries. Markouts pass \exMka{} at 0.1 s and \exMkd{} at 60 s. \exZeroBand{} of the
\exFailZeroOf{} failing fill-probability tests have a zero band. Holm and TOST in reports/stage8\_increment6.md."""),
    dict(n=13, title="On the real data, simple queue rules get fills right", part="Result 3",
         link=r"""So where does the simulator's error come from?""",
         text=r"""We put the naive rules through the same test, on the \stress{real} order flow. A simple
queue-position model passes \exNvMbpA{} percent of days, against \exNvSim{} percent for the simulation. So the matching
logic is not the problem. \pausecue{} And the simulated queue ahead of our order shrinks at about the real rate: after
ten seconds, \exAdvASim{} of it is left against \exAdvAReal{} in era A. So the missing fills come at the very end of the
queue. The error sits in the simulated order flow, and there are no fill parameters to tune.""",
         trans=r"""So what happens at the end of the queue?""",
         notes=r"""Mean absolute error against exact replay: simulation \exErrSim, touch \exErrTouch, trade-through
\exErrThrough, queue model n = 1 \exErrMbpA. Entry latency barely matters: P(fill $\leq$ 1 s) \exLatCZero{} at 0 and
\exLatCMs{} at 1 ms (era C, replay). Era C queue advance: \exAdvCSim{} sim vs \exAdvCReal{} real."""),
    dict(n=14, title="The simulated price does not trade through a resting order", part="Diagnosis",
         link=r"""Where do the missing fills go?""",
         text=r"""We followed every order through two steps: the queue ahead of it is used up, and then the order
trades. In era A, within one second, \ufAOneFReal{} of real-queue orders fill and \ufAOneFSim{} of simulated ones.
A real queue ends in a trade twice as often, and its last trades are small; a simulated queue is swept at once, or
left. \pausecue{} The clearest signal is the price. In the
real data, the price moves toward a resting order as often as away from it. In the simulation it rarely moves toward
it, and the missing fills are exactly those: \ufAOneTowFReal{} against \ufAOneTowFSim. \pausecue{} The figure shows
why. We ran the same simulations again without placing the order. Then the simulated price is symmetric, though it
moves less than the real one. With the order, moves toward it halve. The last order at a price \stress{waits}: in real markets thin levels end in a trade; in
our simulation they do not. And the candidate fix from Stage 7 does not close the gap.""",
         trans=r"""Let me put all of this together.""",
         notes=r"""Decomposition (selected configuration; join orders, 1 lot and median ADD; 76 stock-days), era A 1 s:
queue used up \ufAOneDReal{} real vs \ufAOneDSim{} sim; fill once used up \ufAOneFDReal{} vs \ufAOneFDSim; gap
\ufAOneGap{} = \ufAOneGapD{} (queue) + \ufAOneGapFD{} (fill after). Attribution (rerun, 76 stock-days), era A 1 s,
real / selected / background alone: queue ahead ended by a trade \atAOneDepXReal{} / \atAOneDepXSim{} /
\atAOneDepXBg; by a cancel \atAOneDepCReal{} / \atAOneDepCSim{} / \atAOneDepCBg; ending trade $\geq$ 1.5 $\times$ the
queue \atAOneSweepReal{} / \atAOneSweepSim{} / \atAOneSweepBg; fill within 1 s after a cancel ended the queue
\atAOneFaCReal{} / \atAOneFaCSim{} / \atAOneFaCBg. Era C 1 s: \ufCOneFReal{} vs \ufCOneFSim. The
figure and the no-order control use the background alone (paired runs): toward \ufAOneTowWithout{} without the order,
\ufAOneTowWith{} with it; away \ufAOneAwayWithout{} and \ufAOneAwayWith. Replay fills within 1 s, era A: trade at the
price \ufAOneInPlace, at a worse price \ufAOneThrough, opposite order crossing into the emptied price
\ufAOneCross{} (upper bound of the invisible-order artifact). M6 check (INTC 30 Dec 2019, in sample, background
alone): P(fill within 1 s) \msixINTCOneFPlain{} plain, \msixINTCOneFSix{} M6, \msixINTCOneFRep{} real. EV-25: real
market orders hit queues under 100 shares about 3 times a second; the simulated rate is flat at 0.3--0.5. Report:
reports/stage8\_increment7.md."""),
    dict(n=15, title="Where MSCL v2 stands", part="Status",
         link=r"""Which gates are passed, and which wait for a decision?""",
         text=r"""Design, data plan and metrics are done. The engine is done for Nasdaq. The crowd's gate is closed with
documented failures. For the strategy gate, the API, the firewall, the accounts, the strategies and the RL environment
pass; the execution validation does not pass as written. We kept that gate open and looked for the cause first. \pausecue{} Two gates wait for independent data:
confirmation and stress testing. Everything so far is \stress{development-grade}.""",
         trans=r"""Which brings me to the limitations.""",
         notes=r"""G6 leftovers: IEX / CHI-X converters, conformance vector files. G4 = data acquisition decision
(Databento / LOBSTER / CME). G9 = pre-registered confirmation; G10 = stress scenarios and E-7 shadow comparison."""),
    dict(n=16, title="Limitations and next steps", part="Limitations",
         link=r"""What does this not show yet?""",
         text=r"""Passive orders fill too slowly, because thin levels are not traded away, and markouts after fills are off. Impact is too large and too
permanent. The agents' parameters are not identified, and EXP-5 carries seeds but no parameter uncertainty. We have
four stocks on one exchange. \pausecue{} Next, we model the trades that end thin levels and rerun EXP-5, screened on
held-out days like every model; decide on a latent-liquidity layer for impact, tested on held-out data; acquire independent data and run a
pre-registered confirmation; and compare with a real strategy's fills before any deployment claim.""",
         trans=r"""Three things to remember.""",
         notes=r"""No fill-specific parameters exist to tune (calibration\_methodology.md \S7); failing cells narrow the
validated envelope."""),
    dict(n=17, title="Three takeaways", part="Conclusion",
         link=None,
         text=r"""First: the exchange is exact and the firewall holds. Second: the crowd is close in state, not yet in
execution; only \exShare{} percent of execution tests pass. Third: validate fills against the \stress{real queue}, not
against rules of thumb. Our failure points at one piece of the order flow, the trades that end thin queues, and the fix
has to come from the flow, tested on held-out data. \pausecue{} A simulator earns trust test by test, and MSCL v2 states exactly which tests it passes.""",
         trans=None, notes=None),
    dict(n=18, title="References", part="References (not spoken)", link=None, text="", trans=None, notes=None),
    dict(n=19, title="Thank you", part="Closing and Q\\&A", link=None,
         text=r"""Thank you. I am happy to take questions.""", trans=None, notes=None),
]

QA = [
    (r"""Why not tune the cancel model until the fills match?""",
     r"""Because that would fit the test, not the market. The rule was fixed in advance, and there are no fill-specific
     parameters. A fix must come from a better order-flow model that improves held-out days."""),
    (r"""Is the replay reference really model-free?""",
     r"""It assumes FIFO priority and that a small order changes nobody's behaviour. The strict--upper interval brackets
     the priority uncertainty; we checked the reference against an independent book rebuild from raw messages."""),
    (r"""Why does the background alone pass more tests than with agents?""",
     r"""The agents fix volatility and state moments, but they also change sweeps, cancel positions and book shape. Stage 7
     recorded that trade-off; EXP-5 shows it again in fills."""),
    (r"""Is the missing toward move just because your order is invisible in the replay?""",
     r"""Partly it could be, so we bounded it. The only fill the invisible order can create is an opposite order
     posted into the emptied price; without those the replay still fills \ufAOneNoCross{} within a second in era A,
     against \ufAOneFSim{} simulated. And we ran the simulation without the order: its price is then symmetric, so the
     asymmetry comes from the simulated flow meeting the order, not from the reference."""),
    (r"""Why not adopt M6, the thin-queue market-order model?""",
     r"""We checked it as a mechanism on two days. It moves market orders from thick queues to thin ones, so fewer trades
     reach the order's own level, and the fill probability does not rise. It also made the closed-loop moments worse
     in Stage 7. What is missing is the trade that ends a thin level at the order's price."""),
    (r"""How long does EXP-5 take?""",
     r"""About \exCpuH{} CPU-hours for \exRunsM{} M plus \exRunsBgM{} M runs; a few hours on the cluster, because one warm
     pass per day is forked at every entry."""),
]


def words(t: str) -> int:
    t = re.sub(r"\\(stress|emph|textbf)\{", "", t)
    t = re.sub(r"\\pausecue\{\}", " ", t)
    t = re.sub(r"\\[a-zA-Z]+(\{\})?", " N ", t)  # a number macro is spoken as one word
    t = re.sub(r"[{}$\\]", " ", t)
    return len([w for w in t.split() if re.search(r"[A-Za-z0-9]", w)])


def mmss(sec: float) -> str:
    return f"{int(sec // 60)}:{int(round(sec % 60)):02d}"


def main():
    rows, cum, total = [], 0.0, 0
    for s in S:
        w = words(s["text"]) + (words(s["trans"]) if s["trans"] else 0) + (words(s["link"]) if s["link"] else 0)
        sec = w / WPM * 60
        cum += sec
        total += w
        s["w"], s["sec"], s["cum"] = w, sec, cum
        rows.append(f"{s['n']} & {s['title']} & {s['part']} & {w} & {mmss(sec)} & {mmss(cum)}\\\\")
    L = [r"""% Speaker script for the MSCL v2 status talk. Generated by make_speaker_script.py; edit the narration there.
% Compile with pdfLaTeX (twice). Numbers come from the same macro files as the slides.
\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[sfdefault,lining]{FiraSans}
\usepackage[italic]{mathastext}
\usepackage{amsmath}
\usepackage[margin=2.2cm]{geometry}
\usepackage{xcolor}
\usepackage{booktabs}
\usepackage{array}
\usepackage{enumitem}
\usepackage[hidelinks]{hyperref}
\definecolor{navy}{HTML}{1C3557}\definecolor{ink2}{HTML}{5E6875}\definecolor{mechd}{HTML}{1A5FAF}
\setlength{\parindent}{0pt}\setlength{\parskip}{0.55em}
\newcommand{\stress}[1]{\textbf{\color{navy}#1}}
\newcommand{\pausecue}{\textcolor{ink2}{\small\,[pause]\,}}
\newcommand{\slidehead}[4]{\par\vspace{0.9em}{\large\bfseries\color{navy}Slide #1\quad #2}\par
  {\small\color{ink2}#3 \quad\textperiodcentered\quad about #4}\par\vspace{0.2em}}
\newcommand{\linkline}[1]{{\color{mechd}\textbf{Link from the previous slide.}}\ \emph{#1}}
\newcommand{\transline}[1]{{\color{mechd}\textbf{Transition.}}\ \emph{#1}}
\newenvironment{concept}{\par\begin{minipage}{\linewidth}\small\color{ink2}\textbf{Presenter note (not spoken).}\ }{\end{minipage}\par}
\input{../assets/numbers_static.tex}
\input{../assets/numbers_exp5.tex}
\input{../assets/numbers_inc7.tex}
\begin{document}
{\LARGE\bfseries\color{navy}Speaker script\par}
\vspace{0.4em}
{\large MSCL v2: an order-level market simulator, tested against the real queue\par}
\vspace{0.3em}
{\color{ink2}Tushar Chaturvedi and Manoj Thakur \textperiodcentered{} Indian Institute of Technology Mandi\par}
\vspace{1em}
""",
         r"""\textbf{How to use this script.} The narration is written to be spoken, not read off the slides. \stress{Bold
blue} marks words to stress; \pausecue{} marks a short pause (one breath). Each slide opens with the question it answers
and ends with a transition. Presenter notes give exact numbers and definitions for questions; they are not part of the
talk. Every number is the same macro as on the slides.""",
         f"""
\\textbf{{Timing.}} Durations come from the word count of the narration at {WPM} words per minute, a calm conference
pace. The script has {total} spoken words, about {mmss(cum)}; at 150 words per minute it takes about
{mmss(total / 150 * 60)}.
""",
         r"""\begin{center}\small\renewcommand{\arraystretch}{1.08}\begin{tabular}{@{}r>{\raggedright\arraybackslash}p{7.1cm}>{\raggedright\arraybackslash}p{3.0cm}rrr@{}}\toprule Slide & Title & Part & Words & Time & Cumulative\\\midrule""",
         *rows,
         f"\\midrule & \\textbf{{Total}} & & \\textbf{{{total}}} & & \\textbf{{{mmss(cum)}}}\\\\\\bottomrule\\end{{tabular}}\\end{{center}}",
         r"""\textbf{Adapting the length.}\begin{itemize}[leftmargin=1.2em,itemsep=0.2em]
\item \textbf{10 minutes:} say only the first sentence of slides 4 and 5; merge slide 9 into one sentence on slide 8;
on slide 15 say only the last sentence.
\item \textbf{20 minutes:} on slide 12, walk through the bars one by one; on slide 13, add the latency and queue-advance
notes; on slide 14, add the era C numbers and the M6 check.
\end{itemize}
\newpage"""]
    for s in S:
        L.append(f"\\slidehead{{{s['n']}}}{{{s['title']}}}{{{s['part']}}}{{{mmss(s['sec'])}}}")
        if s["link"]:
            L.append(f"\\linkline{{{s['link']}}}\n")
        if s["text"]:
            L.append(re.sub(r"\n", " ", s["text"]) + "\n")
        if s["trans"]:
            L.append(f"\\transline{{{s['trans']}}}\n")
        if s["notes"]:
            L.append("\\begin{concept}" + re.sub(r"\n", " ", s["notes"]) + "\\end{concept}\n")
    L.append(r"\section*{Questions you may get}")
    L.append(r"\begin{description}[style=nextline,leftmargin=1em,itemsep=0.5em]")
    for q, a in QA:
        L.append(f"\\item[{q}] {re.sub(r'\s+', ' ', a)}")
    L.append(r"\end{description}")
    L.append(r"\end{document}")
    (HERE / "speaker_script.tex").write_text("\n".join(L) + "\n")
    print(f"{total} words, {mmss(cum)} at {WPM} wpm")


if __name__ == "__main__":
    main()
