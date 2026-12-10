"""Speaker script of the research talk "Shock the Market, Not the Statistics" (../main.tex): writes speaker_script.tex.

The narration uses the same number macros as the slides (../assets/numbers_static.tex, numbers_exp5.tex and
numbers_inc7.tex), so the script and the slides cannot disagree. Durations come from the spoken word count at 140 words
per minute (a number macro counts as one word); backup slides are not timed. Re-run after `make_assets.py` /
`make_assets_inc7.py` and compile with pdfLaTeX (twice).
"""

from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
WPM = 140

S = [
    # ================================================================================================== title
    dict(n=1, title="Shock the Market, Not the Statistics", part="Title", link=None,
         text=r"""Good morning. This is joint work with Manoj Thakur at IIT Mandi. The title is our thesis: to stress-test a
trading strategy, we must \stress{shock the market}, not the statistics. The four cards at the bottom tell the story. Our \stress{target} is the market's reaction to our own orders. We \stress{build} a simulator from
mechanisms. We \stress{test} its reaction against the real queue and with paired impact probes, on days it has not
seen. And we \stress{find} that the market's state is close, but its reaction is still off. \pausecue{} I will show you
where, and why.""",
         trans=r"""Let me start with why the reaction matters.""",
         notes=r"""Subtitle: Mechanism-Space Control for Closed-Loop Interventional Limit Order Book Simulation. Chart:
AMD on 30 Dec 2019, real 10-minute candles of the mid price (decoration). Card 01 is a schematic (one path, then the
same shocks with and without our order); card 02 shows the real AMD book at 11:00 that day; card 03 is a schematic of a
real and a simulated queue; card 04 shows the era A shares filled within 1\,s (\exFillAOneExact{} real,
\exFillAOneSim{} simulated). Everything in this talk is development-grade: four stocks, development days, no
independent confirmation yet."""),
    # ================================================================================================== 1 introduction
    dict(n=2, title="A stress test is only as credible as the market's reaction", part="\\S1 Introduction",
         link=r"""Why does the reaction to our own orders matter?""",
         text=r"""Before a strategy goes live, we test it in a simulator. That test is only as credible as the simulated
market's response to the strategy's \stress{own orders}. Two reactions matter most. The first is \stress{impact}: a
large order, executed in pieces as a metaorder, moves the price roughly as the square root of its size, and after the
execution a third to a half of that move relaxes. The second is the \stress{fill}: a resting order fills only when the
queue ahead of it has been traded or cancelled away. \pausecue{} Today's neural order-book generators get the first one
wrong: reported impact exponents range from 0.63 to 1.21 instead of one half, with no relaxation.""",
         trans=r"""So what exactly is missing?""",
         notes=r"""Square-root law $I/\sigma_D \approx Y (Q/V_D)^{\delta}$ with $\delta \approx 1/2$, $Y$ of order 1
(Moro 2009, T\'oth 2011, Bouchaud et al.\ 2018). The 0.63--1.21 range is the figure quoted in our abstract for neural
generators; we did not rerun those models."""),
    dict(n=3, title="Outcome statistics do not pin down the market's reaction", part="\\S1 Introduction",
         link=r"""What exactly is the problem?""",
         text=r"""Scenario-controllable generators are steered by \stress{outcome statistics}: you ask for a trend, a
volatility, a level of liquidity. And simulators are mostly evaluated by whether their data \emph{look} right:
distributions and stylised facts. A stress test needs something else: the \stress{interventional law}, the distribution
of the market path $Y$ in scenario $c$ when we impose our order stream, do of $a$. \pausecue{} The sketch shows the
problem. Two simulators can match the same statistics and still react differently to the same order. So
outcome-space control cannot identify the reaction. This is not hypothetical: in section four, our own data will show
exactly this.""",
         trans=r"""Here is what we ask, and what we contribute.""",
         notes=r"""Huang et al.\ 2024 (diffusion-guided meta agent) is the scenario-controllable example; LOB-Bench (Nagy
et al.\ 2025) is the evaluation example. The ``our data'' pointer is slide 14: the simulated queue ahead shrinks at the
real rate (\exAdvASim{} vs \exAdvAReal{} left after 10\,s, era A), yet the order fills half as often."""),
    dict(n=4, title="We build the market from mechanisms and judge it by intervention", part="\\S1 Introduction",
         link=r"""What does this work ask, and what does it contribute?""",
         text=r"""We ask three questions. \stress{RQ1, state}: does the calibrated market reproduce real days it was not
fitted on? \stress{RQ2, reaction}: does it react to our orders as the real market does, in fills and in impact?
\stress{RQ3, cause}: when the reaction is wrong, which mechanism is responsible? \pausecue{} There are four
contributions. An \stress{exact exchange}, in which our order is a
real message in a real queue. \stress{Mechanisms}, each kept only if it helps on held-out days. \stress{Interventional
tests}: a model-free reference for fills and paired twins for impact. And a \stress{diagnosis} of the failure, under
rules fixed in advance.""",
         trans=r"""How does this relate to existing simulators?""",
         notes=r"""The answers point to \S4: RQ1 slide 10, RQ2a slides 11--12, RQ2b slide 13, RQ3 slides 14--15."""),
    dict(n=5, title="Simulators are judged by how data look, not by how markets react", part="\\S1 Introduction",
         link=r"""Where does this work sit?""",
         text=r"""Existing simulators fall into six families. Neural generators learn from data; controllable generators
are steered by outcome statistics; queue-reactive and Hawkes models fit event intensities; agent-based markets use agent
rules; transient-impact models have an impact kernel but no book; and replay back-testers have no closed loop at all.
\pausecue{} Most are judged by how the data look. Our position is the last row: control through \stress{mechanisms}, at
the order level, in a closed loop, and judged by \stress{the reaction itself}.""",
         trans=r"""Let me show you how the simulator is built.""",
         notes=r"""Neural: Coletta 2022, Nagy 2023. Queue-reactive / Hawkes: Cont, Stoikov and Talreja 2010; Huang,
Lehalle and Rosenbaum 2015; Hawkes 1971. Agent-based: ABIDES (Byrd 2020). Transient impact: Bouchaud 2004, Gatheral
2010, Obizhaeva and Wang 2013. Replay: hftbacktest. ``Mainly judged by'' is a characterisation of typical evaluations,
not of every paper."""),
    # ================================================================================================== 2 method
    dict(n=6, title="An exact exchange driven by mechanisms, not by statistics", part="\\S2 Method",
         link=r"""How is the simulator built?""",
         text=r"""At the centre is an exact matching engine.
The real Nasdaq data give the scenario: each run starts from the real book. From there two mechanisms drive the market:
\stress{Hawkes order flow} with cancellation hazards, and \stress{agents}, metaorder executors and a market maker. A
strategy, in Python or Rust, sends our orders, the do of $a$, and sees the market only through a firewall of latency
and feeds. \pausecue{} Two properties matter here. \sxConfDays{} real stock-days replay
with zero mismatches. And random streams are keyed, so a run with our order and its \stress{dry twin} share every other random
number.""",
         trans=r"""Which mechanisms, and how did they earn their place?""",
         notes=r"""\sxConfMsgs{} M messages in the conformance replay; \sxFuzz{} fuzzed messages; differential tests
against an independent Python engine. Keyed Philox streams; event-log SHA-256. Firewall audit: backup slide B1."""),
    dict(n=7, title="Each mechanism earns its place on held-out days", part="\\S2 Method",
         link=r"""Which mechanisms drive the simulated market?""",
         text=r"""The order flow is built in layers. A Poisson baseline fails lifetimes and sweeps. Queue-reactive rates
and cancellations by age gain \sxMoneGain{} nats per event on held-out days. A cancellation hazard at and behind the best
repairs queue drift. Hawkes clustering adds another \sxMthreeGain{} nats per arrival. On top sit the agents, fitted by simulated moments. \pausecue{} Every step was fitted on some days and
judged on others. Four more ideas were built and tested in the closed loop, and \stress{not adopted}, because they did
not help on held-out days.""",
         trans=r"""Now the hard part: how do we know what the real reaction is?""",
         notes=r"""Order flow: maximum likelihood, leave-one-day-out. Agents: CMA-ES on 13 closed-loop moments, 2 folds per
stock-era. Not adopted: level-formation bursts, level-age multipliers, state-modulated excitation, market orders
aimed at the queue they hit. Order-flow checks failed out of sample: \sxTierAMone{} of 64 with queue-reactive rates,
\sxTierAMthree{} with Hawkes clustering."""),
    dict(n=8, title="The reaction to our own orders needs stated assumptions", part="\\S2 Method",
         link=r"""What can public data tell us about the reaction to our orders?""",
         text=r"""Public data do not contain our own orders, so every reference rests on assumptions. For
\stress{fills}, we place a hypothetical order that never cancels into the \stress{real} queue and replay the day.
Real orders cannot serve, because their fills mix in their owners' cancellations. This rests on two assumptions: A1, a
small order draws no reaction from the real flow; and A2, the unknown priority lies between a strict and an upper rule.
\pausecue{} For \stress{impact} there is no real counterfactual: the data are
anonymous and real metaorders carry information. In the simulator, impact is the difference between a run with our
metaorder and its dry twin; against reality we only compare with the literature ranges: a \stress{diagnostic}, never a tuning target.""",
         trans=r"""With references in place, here is the protocol.""",
         notes=r"""Replay rules: strict (behind every hidden and unseen order), exact (FIFO on visible queue), upper
(optimistic). The reference was checked against an independent book rebuild from raw messages. Literature ranges for
A3: $\delta$ 0.4--0.7, $Y$ of order 1, $\tfrac12$--$\tfrac23$ of the peak remains (T\'oth 2011, Bacry 2015, Zarinelli
2015). price\_formation.md forbids tuning to these values without independent data."""),
    # ================================================================================================== 3 evaluation
    dict(n=9, title="Held-out days, and rules fixed before the results", part="\\S3 Evaluation",
         link=r"""How do we avoid fooling ourselves?""",
         text=r"""The data are Nasdaq TotalView-ITCH, \sxRawDays{} days and \sxRawMsgs{} billion messages. We work on
four stocks, two with small and two with large ticks, in two eras. \pausecue{} Each
question has a test and a rule, fixed \stress{before} we saw the results. For state: the held-out moment distance $J$
and 64 microstructure checks. For fills: \exDays{} stock-days with three thousand entries each; the simulated
fill probability must lie in the replay's day-to-day band on at least 90 percent of days. For impact: paired probes at
five sizes, compared with the literature. For the cause: we attribute every fill and rerun without the order.""",
         trans=r"""First question: the market's state.""",
         notes=r"""Era A 2019--21, era C 2025--26. $J$ = mean squared error of 13 closed-loop moments in units of the real
across-day sd. Fill tests use Holm across tests and TOST as an equivalence check. Design details: backup slide B3."""),
    # ================================================================================================== 4 results
    dict(n=10, title="With agents, the simulated state is close on held-out days", part="\\S4 Results: RQ1",
         link=r"""Does the calibrated market reproduce days it was not fitted on?""",
         text=r"""Order flow alone gives a held-out moment distance of \sxJBg; with the agents it falls to \sxJSel. It is
lower in \stress{\sxAgentWins{} of 8} stock-eras, and one-minute volatility reaches the real level in \sxVolOk{} of 8,
where order flow alone was three to seven times too calm. \pausecue{} There is a cost: order-flow checks fall from
\sxTierABg{} to \sxTierASel{} of 64. And on synthetic data, the flow parameters come back within \sxBias{} percent, but
the agents' parameters are \stress{not identified}. So RQ1 is mostly yes, for the state.""",
         trans=r"""But a close state is not yet a close reaction.""",
         notes=r"""Largest gain INTC A: \sxJIntcBefore{} $\to$ \sxJIntcAfter. \sxRunaway{} runaway windows in
\sxRunawayRuns{} closed-loop runs. The agents lose order-flow cells (sweep profile, cancel position, book shape,
imbalance), 8 of them on AMD C. Selected configuration per stock-era: the lower held-out $J$ of two calibration runs
(selection-optimistic)."""),
    dict(n=11, title="Simulated passive orders fill too slowly", part="\\S4 Results: RQ2a",
         link=r"""Does a resting order fill as often as in the real queue?""",
         text=r"""This is the probability that an order joining the best queue fills within a horizon $h$. Blue is the
real queue, orange the simulation. In era A, within one second, \stress{\exFillAOneExact} of real-queue orders fill, but
only \stress{\exFillAOneSim} in simulation; in era C it is \exFillCOneExact{} against \exFillCOneSim. \pausecue{} The
curves meet by one minute. So simulated passive orders fill \stress{too slowly}, most of all in the first second, where
an execution strategy cares most.""",
         trans=r"""How bad is that, by our rule?""",
         notes=r"""Means over stocks, sizes and queue-ahead terciles. At 60\,s: era A \exFillASixtyExact{} vs
\exFillASixtySim; era C \exFillCSixtyExact{} vs \exFillCSixtySim. Green dashed: the naive touch rule on the real
replay (\exFillAOneTouch{} at 1\,s, era A), which over-fills. The strict--upper interval is narrower than the line."""),
    dict(n=12, title="By the rule fixed in advance, \\exShare\\,\\% of execution tests pass", part="\\S4 Results: RQ2a",
         link=r"""Is execution credible by the rule fixed in advance?""",
         text=r"""By the rule fixed in advance, \stress{\exPass{} of \exCells} tests pass, \exShare{} percent, over
\exRunsM{} million simulated orders. Where fill probability fails, it is mostly under-fill: \exUnder{} against
\exOver. Markouts after a fill fail most. \pausecue{} Two details matter. Order flow alone passes more fill tests than
the configuration with agents. And \exZeroBand{} failures are cells where the real fill probability is the same on
every day, mostly zero, so the band has no width. Even so, RQ2a is \stress{not met as written}.""",
         trans=r"""The second reaction is impact.""",
         notes=r"""Fine cell = placement $\times$ size $\times$ queue-ahead tercile $\times$ spread bin $\times$ volatility
tercile; a cell needs $\geq 3$ days with $\geq 5$ entries. Markouts pass \exMka{} at 0.1\,s and \exMkd{} at 60\,s. Any
fill: order flow alone \exAnyBg\,\% vs \exAnySel\,\% with agents. \exFailedRuns{} failed runs, \exCpuH{} CPU-hours."""),
    dict(n=13, title="Impact grows too fast and barely relaxes", part="\\S4 Results: RQ2b",
         link=r"""Does a metaorder move the price as real metaorders do?""",
         text=r"""We ran a thirty-minute TWAP metaorder against its dry twin, at five sizes, on held-out days. On the left
is the impact at the end against size; the dashed line is the
square-root law with $Y$ equal to one. The simulated exponent is \stress{\sxImpDelta} with agents and \sxImpDeltaBg{}
for order flow alone, steeper than the 0.4 to 0.7 of the literature. At one percent of daily volume, impact is about
\sxImpTimes{} times the square-root curve. \pausecue{} On the right is relaxation: real impact keeps a half to two
thirds of its peak; ours keeps \sxImpLeft{} percent after an hour, and order flow alone almost all of it. So RQ2b is
\stress{no}.""",
         trans=r"""Why is the reaction wrong? Let us go back to the fills.""",
         notes=r"""Probe TWAP from 10:30, 8 stock-eras $\times$ 2 folds,
8 seeds $\times$ (1 dry + 5 sizes $\times$ 2 sides). Fitted amplitude $Y$ = \sxImpY{} with agents, \sxImpYBg{} for order
flow alone. Points shown only where the mean impact is at least 2 standard errors above zero; $\delta$ fitted on all
sizes. A latent-liquidity layer for impact is an open decision."""),
    dict(n=14, title="Queue statistics match; the reaction to our order does not", part="\\S4 Results: RQ3",
         link=r"""Is the error in matching, or in the order flow?""",
         text=r"""First, is it the matching? We put simple fill rules through the same test on the \stress{real} order
flow. A queue-position model reproduces exact replay on \exNvMbpA{} percent of days, against \exNvSim{} percent for the
simulation. So matching is not the problem. \pausecue{} Second, the queue itself. The simulated queue ahead of our
order shrinks at the real rate: after ten seconds, \exAdvASim{} of it is left, against \exAdvAReal{} in era A. That is an
outcome statistic, and it matches. Yet our order fills \stress{half as often}. This is the paper's thesis in our own
data: matching a statistic does not give the reaction.""",
         trans=r"""So where do the missing fills go?""",
         notes=r"""Mean absolute error against exact replay: simulation \exErrSim, touch \exErrTouch, trade-through
\exErrThrough, queue model $n = 1$ \exErrMbpA. Era C queue advance: \exAdvCSim{} simulated vs \exAdvCReal{} real.
Entry latency barely matters on the replay: P(fill $\leq$ 1\,s) \exLatCZero{} at 0 and \exLatCMs{} at 1\,ms (era
C)."""),
    dict(n=15, title="Our order changes the simulated flow: the last order at a price waits", part="\\S4 Results: RQ3",
         link=r"""Where do the missing fills go?""",
         text=r"""In era A, within one second, \ufAOneFReal{} of real-queue orders fill and \ufAOneFSim{} of simulated ones. A real queue ahead
ends in a trade twice as often; cancels match. And the missing fills are exactly those that come with the price moving
\stress{toward} the order. \pausecue{} The figure is the interventional test. We ran the same simulations, same seeds,
with the order placed and never placed. Without the order the simulated price is symmetric; with it, moves toward the
order halve. The last order at a price \stress{waits} for a sweep, while real
thin queues are traded down to their end. This is not a replay artefact: without the one channel through which the
invisible order could gain fills, the replay still fills \ufAOneNoCross.""",
         trans=r"""What, then, does the evidence support?""",
         notes=r"""Era A 1\,s: queue ahead ended by a trade \atAOneDepXReal{} real vs \atAOneDepXSim{} simulated; by a
cancel \atAOneDepCReal{} vs \atAOneDepCSim. Fills with the price moving toward the order \ufAOneTowFReal{} vs
\ufAOneTowFSim; other fills \ufAOneOthFReal{} vs \ufAOneOthFSim. Paired runs (order flow alone, \ufNoDays{}
stock-days): toward \ufAOneTowWithout{} without the order, \ufAOneTowWith{} with it; away \ufAOneAwayWithout{} and
\ufAOneAwayWith. The artefact bound: opposite orders crossing into the emptied price give \ufAOneCross{} of the replay's
fills. Era C 1\,s: \ufCOneFReal{} vs \ufCOneFSim. Real market orders hit queues under 100 shares about 3 times a
second; the simulated rate is flat at 0.3--0.5."""),
    # ================================================================================================== 5 discussion
    dict(n=16, title="What the evidence supports, and what threatens it", part="\\S5 Discussion",
         link=r"""How far can these results be trusted?""",
         text=r"""Three claims are supported. The exchange is exact and the firewall holds. Mechanism-level calibration
brings the market's \stress{state} close on held-out days. And outcome-level agreement does \stress{not} imply a
faithful reaction. \pausecue{} The threats are real. The agents' parameters
are not identified, and the fill test carries seeds but no parameter uncertainty. The fill reference holds for small orders
only. And we have four stocks, one venue and development days; impact is judged against the literature, not against
our own metaorders.""",
         trans=r"""Let me close with three points.""",
         notes=r"""Construct threat: \exZeroBand{} failing cells have a real fill probability that never varies across
days, so any simulated fill fails them. A confirmation run and stress scenarios wait for independent data."""),
    dict(n=17, title="Shock the market, then check how it reacts", part="\\S5 Conclusion",
         link=r"""What should you remember?""",
         text=r"""First: \stress{judge the reaction, not the statistics}. Our simulated queue matches the real
depletion, yet our order fills half as often. Second: mechanisms make the market's \stress{state} close, but not yet its
reaction; only \exShare{} percent of execution tests pass, and impact is too large and too lasting. Third:
interventional tests \stress{point at the missing mechanism}, the trades that end thin queues, and the fix must come
from the order flow, tested on held-out days. \pausecue{} Next, we are testing market orders sized by the queue they
hit; then a latent-liquidity layer for impact, independent data and a confirmation run. And one open
question: does interventional fidelity predict how strategies rank better than stylised facts do?""",
         trans=None,
         notes=r"""``Market orders sized by the queue they hit'' is screened on held-out days like every model; report it
only after the screen and the fill-test rerun."""),
    dict(n=18, title="References", part="References (not spoken)", link=None, text="", trans=None, notes=None),
    dict(n=19, title="Thank you", part="Closing and Q\\&A", link=None,
         text=r"""Thank you. I am happy to take questions.""", trans=None, notes=None),
]

BACKUP = [
    dict(n="B1", title="Strategies see only what a real trader would see", when="Can a strategy cheat in the simulator?",
         text=r"""We audit the firewall by perturbation: each run is repeated with engine-only information changed, and
every strategy input must stay the same. The audit found two leaks, report sequence numbers and shared order ids; both
are fixed, and with either fix undone the audit fails again. Accounts are exact in integers.""",
         notes=r"""Audit with MBO, MBP-5 and L1 feeds and three latency profiles; canary hidden orders never reach a
strategy. Same engine stream (\sxTsixteen{} events) for strategy and background orders. Accounts: cash + position
$\times$ price = realised $-$ fees + unrealised."""),
    dict(n="B2", title="Strategies, scenarios and RL run from Python", when="Can a researcher use it?",
         text=r"""Everything runs from Python, and a closed-loop set-up from Python gives the same event-log hash as the
Rust tool. Reference strategies pass all \sxSmoke{} smoke runs. The Gymnasium environment refuses test episodes while
training, and train, tune and test dates are disjoint and time-ordered.""",
         notes=r"""Reference strategies are probes of the simulator, not candidate strategies; their parameters are
fixed, not tuned."""),
    dict(n="B3", title="Fill test: every simulated fill checked against the real queue", when="How is the execution test run?",
         text=r"""The same order at the same moment, in the real replay and in the simulator warm-started from the real
book. \exDays{} stock-days, three thousand entries each, varying side, size, placement and latency: \exRunsM{} million
simulated runs. One warm pass per day is forked at each entry, and a fork equals a fresh run.""",
         notes=r"""Sizes 1 lot, median add size, 5$\times$ median; placement join, behind, inside; latency 0, 50\,\textmu s,
1\,ms; horizons 0.1, 1, 10, 60\,s. 8 seeds, 256 for 300 entries per day. \exCpuH{} CPU-hours; fork test
crates/mscl-tools/tests/fork.rs."""),
    dict(n="B4", title="Where the simulator stands", when="What is done, and what is still open?",
         text=r"""The engine and data are done for Nasdaq. Order flow and agents are done: the state is close, impact
is not. The strategy interface is done. Fill realism is not met: \exShare{} percent of tests pass. Confirmation and
stress tests wait for independent data.""",
         notes=r"""Open on the engine side: IEX and CHI-X converters. Getting independent data is a decision still to make."""),
]

QA = [
    (r"""Your simulated state matches. Why are outcome statistics not enough?""",
     r"""Because the same statistics can come from different mechanisms. Our queue-depletion rate matches the real one,
     \exAdvASim{} against \exAdvAReal{} left after ten seconds, yet our order fills half as often. Only an intervention,
     placing the order and comparing with the run without it, revealed the error."""),
    (r"""Is the replay reference really model-free?""",
     r"""It assumes that a small order changes nobody's behaviour (A1) and bounds the unknown priority (A2). The
     strict--upper interval is narrower than the gap we report, and we checked the reference against an independent
     book rebuild from raw messages."""),
    (r"""Why not tune the impact to the square-root law?""",
     r"""The literature measures other people's metaorders, under other conditions. Tuning to it would make the anchor
     circular, so it stays a diagnostic. Fixing impact needs a mechanism, such as latent liquidity, tested on held-out
     days, and ideally independent metaorder data."""),
    (r"""How does this compare with neural generators?""",
     r"""We did not rerun them. Our exponent, \sxImpDelta, falls inside the range reported for them, so mechanisms alone
     did not fix impact. What mechanisms give us is a diagnosis: we can name the piece of order flow that is missing."""),
    (r"""Why not tune the cancel model until the fills match?""",
     r"""Because that would fit the test, not the market. The rule was fixed in advance and there are no fill-specific
     parameters. A fix must come from a better order-flow model that improves held-out days."""),
    (r"""Is the missing toward move just because your order is invisible in the replay?""",
     r"""We bounded it. The only fill the invisible order can create is an opposite order posted into the emptied price;
     without those the replay still fills \ufAOneNoCross{} within a second in era A, against \ufAOneFSim{} simulated.
     And without the order the simulated price is symmetric, so the asymmetry comes from the simulated flow meeting the
     order."""),
    (r"""Why does order flow alone pass more tests than with agents?""",
     r"""The agents fix volatility and state moments, but they also change sweeps, cancel positions and book shape. The
     held-out checks recorded that trade-off; the fill test shows it again."""),
    (r"""What are you doing about the fills now?""",
     r"""We are testing market orders sized by the queue they hit, the piece that ends thin queues. It goes through the
     same held-out screen as every model, and the fill test is rerun with it. An earlier variant moved trades away
     from the order's level and was not adopted."""),
    (r"""How long does the fill test take?""",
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


def flat(t: str) -> str:
    return re.sub(r"\s*\n\s*", " ", t)


def main():
    rows, cum, total = [], 0.0, 0
    for s in S:
        w = words(s["text"]) + (words(s["trans"]) if s["trans"] else 0) + (words(s["link"]) if s["link"] else 0)
        sec = w / WPM * 60
        cum += sec
        total += w
        s["w"], s["sec"], s["cum"] = w, sec, cum
        rows.append(f"{s['n']} & {s['title']} & {s['part']} & {w} & {mmss(sec)} & {mmss(cum)}\\\\")
    L = [r"""% Speaker script for the research talk "Shock the Market, Not the Statistics". Generated by
% make_speaker_script.py; edit the narration there. Compile with pdfLaTeX (twice). Numbers come from the same macro
% files as the slides.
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
  {\small\color{ink2}#3 \quad\textperiodcentered\quad #4}\par\vspace{0.2em}}
\newcommand{\linkline}[1]{{\color{mechd}\textbf{Link from the previous slide.}}\ \emph{#1}}
\newcommand{\transline}[1]{{\color{mechd}\textbf{Transition.}}\ \emph{#1}}
\newenvironment{concept}{\par\begin{minipage}{\linewidth}\small\color{ink2}\textbf{Presenter note (not spoken).}\ }{\end{minipage}\par}
\input{../assets/numbers_static.tex}
\input{../assets/numbers_exp5.tex}
\input{../assets/numbers_inc7.tex}
\begin{document}
{\LARGE\bfseries\color{navy}Speaker script\par}
\vspace{0.4em}
{\large Shock the Market, Not the Statistics: Mechanism-Space Control for Closed-Loop Interventional Limit Order Book
Simulation\par}
\vspace{0.3em}
{\color{ink2}Tushar Chaturvedi and Manoj Thakur \textperiodcentered{} Indian Institute of Technology Mandi\par}
\vspace{1em}
""",
         r"""\textbf{How to use this script.} The talk follows the paper: \S1 introduction (slides 2--5), \S2 method (6--8),
\S3 evaluation (9), \S4 results by research question (10--15), \S5 discussion and conclusion (16--17). The narration is
written to be spoken, not read off the slides. \stress{Bold blue} marks words to stress; \pausecue{} marks a short
pause (one breath). Each slide opens with the question it answers (shown above its title) and ends with a transition.
Presenter notes give exact numbers and definitions for questions; they are not part of the talk. Every number is the
same macro as on the slides. Backup slides B1--B4 follow the thank-you slide and are shown only when asked.""",
         f"""
\\textbf{{Timing.}} Durations come from the word count of the narration at {WPM} words per minute, a calm conference
pace. The script has {total} spoken words, about {mmss(cum)}; at 150 words per minute it takes about
{mmss(total / 150 * 60)}.
""",
         r"""\begin{center}\small\renewcommand{\arraystretch}{1.08}\begin{tabular}{@{}r>{\raggedright\arraybackslash}p{7.1cm}>{\raggedright\arraybackslash}p{3.0cm}rrr@{}}\toprule Slide & Title & Part & Words & Time & Cumulative\\\midrule""",
         *rows,
         f"\\midrule & \\textbf{{Total}} & & \\textbf{{{total}}} & & \\textbf{{{mmss(cum)}}}\\\\\\bottomrule\\end{{tabular}}\\end{{center}}",
         r"""\textbf{Adapting the length.}\begin{itemize}[leftmargin=1.2em,itemsep=0.2em]
\item \textbf{10 minutes:} on slide 5 say only the last two sentences; on slide 7 say only the first and the last
sentence; merge slides 11 and 12 (say the fill numbers, then the pass rate); on slide 16 say only the three supported
claims.
\item \textbf{20 minutes:} show backup B3 after slide 9 (how the fill test is run) and B1 after slide 6 (the firewall audit);
on slide 12 walk through the bars one by one; on slide 15 add the era C numbers from the notes.
\end{itemize}
\newpage"""]
    for s in S:
        L.append(f"\\slidehead{{{s['n']}}}{{{s['title']}}}{{{s['part']}}}{{about {mmss(s['sec'])}}}")
        if s["link"]:
            L.append(f"\\linkline{{{s['link']}}}\n")
        if s["text"]:
            L.append(flat(s["text"]) + "\n")
        if s["trans"]:
            L.append(f"\\transline{{{s['trans']}}}\n")
        if s["notes"]:
            L.append("\\begin{concept}" + flat(s["notes"]) + "\\end{concept}\n")
    L.append(r"\section*{Backup slides (only if asked)}")
    L.append(r"Each backup slide answers one likely question. Answer in two or three sentences, then return to the "
             r"thank-you slide.")
    for b in BACKUP:
        L.append(f"\\slidehead{{{b['n']}}}{{{b['title']}}}{{Backup}}{{if asked: {b['when']}}}")
        L.append(flat(b["text"]) + "\n")
        L.append("\\begin{concept}" + flat(b["notes"]) + "\\end{concept}\n")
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
