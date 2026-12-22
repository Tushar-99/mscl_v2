"""Speaker script of the research talk "Shock the Market, Not the Statistics" (../main.tex): writes speaker_script.tex.

The narration uses the same number macros as the slides (../assets/numbers_static.tex, numbers_exp5.tex and
numbers_inc7.tex, numbers_m7.tex, numbers_confirm.tex), so the script and the slides cannot disagree. Durations come from the spoken word count at 140 words
per minute (a number macro counts as one word). Re-run after `make_assets.py` /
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
         text=r"""Imagine you have built a trading strategy. In the simulator it makes money. Live, it loses. \pausecue{} One
common reason: in the simulator, \stress{nobody reacted to you}. Your orders filled too easily, and the price never
moved against you. This work, with Manoj Thakur at IIT Mandi, is about that reaction. Our thesis is the title: to
stress-test a strategy, \stress{shock the market}, not the statistics. \pausecue{} The panel on the right is the talk in
one picture. The queue ahead of our order shrinks exactly as in the real market: \stress{the statistics agree}. Yet our
order fills half as often: \stress{the reaction does not}. Finding out why, and fixing it, raised the share of fill tests
that pass from \exShare{} to \mqShare{} percent.""",
         trans=r"""Here is the road map.""",
         notes=r"""Subtitle: Mechanism-Space Control for Closed-Loop Interventional Limit Order Book Simulation. Idea
panel, era A (2019--21), held-out days: share of the queue ahead left after 10\,s, real \exAdvAReal{} vs simulated
\exAdvASim; share filled within 1\,s, real \mqFillAOneExact, simulated \exFillAOneSim{} before and \mqFillAOneSim{}
after queue-sized market orders. Fill tests passing \exShare{} $\to$ \mqShare\,\% (\exDays{} stock-days, \exRunsM\,M
simulated orders). Candles at the bottom are decoration."""),
    # ================================================================================================== outline
    dict(n=2, title="Outline", part="Outline",
         link=None,
         text=r"""The talk has six parts. Why the market's reaction matters, and what the field is missing. How we build
the simulator and how we measure its reaction. The data, and the rules we fixed in advance. Then the results, as answers
to three questions: \stress{the state}, \stress{the reaction}, and \stress{the cause} of what is wrong. Then a
\stress{confirmation} on new stocks and later days, and finally what we can and cannot claim. \pausecue{} Throughout,
real data are \stress{blue}, our simulator \stress{orange}, and the classical baselines grey.""",
         trans=r"""Let me start with why the reaction matters.""",
         notes=r"""Short on time: say only ``four questions, then a confirmation on data we never touched'' and move on.
Verdict chips, for example YES, CLOSER or OPEN; evidence chips: our result, from the
literature, pre-registered, exploratory."""),
    # ================================================================================================== motivation
    dict(n=3, title="A stress test is only as credible as the market's reaction", part="Introduction",
         link=r"""Why does the reaction to our own orders matter?""",
         text=r"""A simulator test is only as good as how the simulated market \stress{responds to the strategy's own
orders}. Two responses matter. \pausecue{} The first is \stress{impact}. A fund buying a large block splits it into small
orders over half an hour: a \stress{metaorder}. Real markets follow the \stress{square-root law}: buy four times as
much, and the price moves only twice as far; afterwards, a third to a half of the move fades. \pausecue{} The second is
the \stress{fill}. A resting order is a place in a queue at a counter: it is served only when everyone ahead has traded
or left, so it depends on what the other traders do next. Both are reactions to \stress{our own orders}.""",
         trans=r"""Yet that is not how simulators are steered, or judged.""",
         notes=r"""Square-root law $I/\sigma_D \approx Y (Q/V_D)^{\delta}$ with $\delta \approx 1/2$, $Y$ of order 1
(Moro 2009, T\'oth 2011, Bouchaud et al.\ 2018): $4^{1/2} = 2$. The left panel is a schematic of the empirical laws,
not data: after the metaorder, $\tfrac12$--$\tfrac23$ of the peak remains."""),
    # ================================================================================================== problem
    dict(n=4, title="Outcome statistics do not pin down the market's reaction", part="Introduction",
         link=r"""What goes wrong when a simulator is steered by statistics?""",
         text=r"""Today's scenario generators are steered by \stress{statistics}: a trend, a volatility, a level of
liquidity. Benchmarks grade whether their data \emph{look} right. \pausecue{} The picture on the left is a schematic.
Two simulators produce \stress{the same statistics}. Yet when we send an order, one bends like the square-root law and
the other moves in a straight line. Think of two cars that look identical in every photograph. To learn how they brake,
you have to \stress{press the brake}. \pausecue{} So the target is the \stress{interventional law}: the market path, in
a scenario, when \emph{we} act. And this is not hypothetical. Our own data show it on slide fifteen: the queue looks
right, and our order still fills half as often.""",
         trans=r"""Where do existing simulators stand?""",
         notes=r"""Huang et al.\ 2024 (diffusion-guided meta agent) is the scenario-controllable example; LOB-Bench
(Nagy et al.\ 2025) is the evaluation example. The interventional law is $P^{*}(Y \mid c, \mathrm{do}(a))$: market
path $Y$, scenario $c$, our orders $a$. The schematic is drawn, not data."""),
    # ================================================================================================== related work
    dict(n=5, title="Simulators are judged by how data look, not by how markets react", part="Introduction",
         link=r"""Where does this work sit?""",
         text=r"""Six families of order-book simulators, by how each is controlled and how each is judged.
\stress{Neural generators} learn from data, and the scenario-controllable ones are steered by statistics; both are
judged by how their data look. \stress{Queue-reactive and Hawkes} models describe how orders arrive, and are judged by
book statistics. \stress{Agent-based markets} set trader rules. \stress{Impact models} describe the price move with no
book, and \stress{replay back-testers} replay history, so the market never reacts. \pausecue{} Our row differs in both
columns: controlled through \stress{mechanisms}, order by order, in a closed loop, and judged by \stress{the reaction}.
That is the gap.""",
         trans=r"""The gap gives four questions.""",
         notes=r"""Neural: Coletta 2022, Nagy 2023; evaluation: LOB-Bench (Nagy 2025). Queue-reactive / Hawkes: Cont,
Stoikov and Talreja 2010; Huang, Lehalle and Rosenbaum 2015; Hawkes 1971. Agent-based: ABIDES (Byrd 2020). Transient
impact: Bouchaud 2004, Gatheral 2010, Obizhaeva and Wang 2013. Replay: hftbacktest. ``Judged by'' characterises
typical evaluations, not every paper."""),
    # ================================================================================================== questions and contributions
    dict(n=6, title="Four questions, four contributions", part="Introduction",
         link=r"""What exactly do we ask, and what do we contribute?""",
         text=r"""Four questions. \stress{The state}: does the simulated market look like real days it never saw?
\stress{The reaction}: when we trade, does it respond like the real market, in fills and in impact? \stress{The
cause}: when it is wrong, which piece is to blame? And \stress{confirmation}: does it hold on stocks and days we never
touched? \pausecue{} Four contributions answer them: an \stress{exact exchange}, where our order is a real message in a
real queue; order flow and agents \stress{controlled through their mechanisms}, in a closed loop;
\stress{interventional tests} for fills and impact; and a \stress{diagnosis} of what is wrong, confirmed by tests
frozen before the new data were seen.""",
         trans=r"""Here is the machine.""",
         notes=r"""Answers: Q1 on slides 11--12, Q2 on 13--14, Q3 on 15--17, Q4 on 18--21; all four together on slide
22."""),
    # ================================================================================================== method
    dict(n=7, title="Mechanism-space control in a closed loop", part="Method",
         link=r"""How is the simulator built?""",
         text=r"""On the left, the \stress{mechanism space}: the knobs we turn are mechanisms, not statistics. How
orders react to the queues, when they cancel, how strongly one order triggers the next, how large market orders are,
and the \stress{agents}: funds executing metaorders, and a market maker. A scenario is a setting of these knobs, for
example the market maker walking away. \pausecue{} In the middle, an exact \stress{matching engine} with the Nasdaq
rules, started from the real morning book. We replayed \sxConfDays{} real stock-days through it: \stress{zero
mismatches}. On the right, our strategy. It sees only what a real trader sees, and its orders are real messages.
\pausecue{} The two loops are the point. Every order changes the book, and the book drives the next orders,
\stress{ours included}: the market reacts to us.""",
         trans=r"""So how do we know what the real reaction is?""",
         notes=r"""\sxConfMsgs{} M messages in the conformance replay; \sxFuzz{} fuzzed messages; differential tests
against an independent second engine; event-log SHA-256. Firewall audit: each run is repeated with engine-only
information changed and every strategy input must stay the same; two leaks were found and fixed."""),
    dict(n=8, title="How we measure the reaction to our own orders", part="Method",
         link=r"""How do we know the real reaction to an order that was never sent?""",
         text=r"""Public data never contain our orders, so every reference rests on \stress{assumptions we state}. For
\stress{fills}, we slip an imaginary order that never cancels into the \stress{real} queue and replay the day. Its
place in the queue is unknown, so we bound it between a strict rule and an optimistic one. The assumption: the order is
too small for anyone to react to it. \pausecue{} For \stress{impact}, a \stress{dry twin}: the same day, with the same
random numbers, without our metaorder. Whatever differs is exactly the market's reaction. Reality has no twin, so we
compare impact with published ranges: \stress{a check, never a tuning target}.""",
         trans=r"""Which mechanisms, exactly?""",
         notes=r"""Fill reference: exact = first come, first served on the visible queue; strict = behind every hidden
order; upper = the optimistic rule. Checked against an independent book rebuild from raw messages. Impact: one
30-minute TWAP metaorder against its dry twin on the same seed. Literature ranges: $\delta$ 0.4--0.7, $Y$ of order 1,
$\tfrac12$--$\tfrac23$ of the peak remains (T\'oth 2011, Bacry 2015, Zarinelli 2015); no real counterfactual exists
for one's own metaorder (informed-flow confounding, Lillo et al.\ 2005)."""),
    dict(n=9, title="The models compared", part="Method",
         link=r"""Which mechanisms drive the simulated market?""",
         text=r"""Each row adds one mechanism to the row above. \stress{Poisson}: orders arrive at random, at constant rates,
like raindrops; orders live too long. \stress{Queue-reactive}: traders respond to the queues. \stress{Cancel timing}: a
cancellation hazard near the best price stops the queues drifting. \stress{Hawkes clustering}: one order makes the next
more likely. Then market orders sized by the queue they hit, which I will come back to: that is \stress{our order
flow}. On top, the \stress{agents}. \pausecue{} Every row had to pass the same exam: fitted on some days, \stress{graded
on others}. Four more ideas failed it, and \stress{we dropped them}.""",
         trans=r"""Which days, and which rules?""",
         notes=r"""Held-out gains: queue-reactive over Poisson \sxMoneGain{} nats per event; Hawkes clustering
\sxMthreeGain{} nats per arrival. Order flow: maximum likelihood, leave-one-day-out. Agents: evolutionary search on 13 closed-loop
moments, 2 folds per stock-era. Dropped: level-formation bursts, level-age multipliers, state-modulated excitation,
market orders aimed at the queue they hit. Order-flow checks failed out of sample: \sxTierAMone{} of 64 with
queue-reactive rates, \sxTierAMthree{} with Hawkes clustering."""),
    dict(n=10, title="Data: Nasdaq order books, unseen days and new stocks", part="Data and protocol",
         link=r"""How do we avoid fooling ourselves?""",
         text=r"""\stress{Real data}: Nasdaq's full message feed, \sxRawMsgs{} billion messages, for AMD, Microsoft, Intel
and Nvidia, each in two periods, 2019 to 2021 and 2025 to 2026: eight test cases, which I call \stress{stock-eras}. On
them, fill tests over \exDays{} stock-days with \exRunsM{} million simulated orders, and paired impact probes.
\pausecue{} In green, the \stress{confirmation data}: twenty new stocks and three later days, touched only after the
plan was frozen. In gold, two other exchanges, an exploratory check. \pausecue{} And every pass mark was
\stress{written down before we saw a result}.""",
         trans=r"""First question: the state.""",
         notes=r"""\sxRawDays{} raw days decoded, covering large-tick books (spread nearly always one cent) and small-tick
books. Era A 2019--21, era C 2025--26. $J$ = mean squared error of 13 closed-loop moments in units of the real
across-day sd; 64 microstructure checks. Fill pass mark: the simulated fill probability inside the replay's day-to-day
band on at least 90\,\% of days; corrected for running many tests. Fill-test design: sizes 1 lot,
median add size, 5$\times$ median; placement join, behind, inside; latency 0, 50\,\textmu s, 1\,ms; horizons 0.1, 1,
10, 60\,s; 8 seeds; one warm pass per day, forked at each entry."""),
    # ================================================================================================== Q1
    dict(n=11, title="Each mechanism beats the model before it, in all 8 stock-eras", part="Q1: the state",
         link=r"""Does each mechanism earn its place against the classical models?""",
         text=r"""Each dot is a stock-era, with its 95-percent interval over unseen days. Left, queue state against Poisson:
every interval is above zero, a gain of \sxMoneGain{} nats per event. Each real event is \stress{2 to 15 times more
likely} under our model. Middle, Hawkes clustering adds \sxMthreeGain{} nats per arrival, \stress{16 to 60 times}: the
largest single gain we measured. Real orders come in bursts. \pausecue{} Right, what that means for the book. In the
real market, a \stress{quarter} of the orders that end up cancelled are gone within a millisecond. Poisson cancels
almost none that fast. Ours, in orange, lies \stress{on top of the real curve}.""",
         trans=r"""Better order flow is one layer. What do the traders add?""",
         notes=r"""Conversions (geometric-mean likelihood ratio per event): $e^{0.7} \approx 2$, $e^{2.7} \approx 15$;
$e^{2.8} \approx 16$, $e^{4.1} \approx 60$. Baselines are our own implementations, fitted and scored with the same
leave-one-day-out protocol. Left: all event types; cancellations carry most of the gain (+1.8 to +5.8 nats per
cancel). Middle: arrivals, Hawkes over the model before it. Right: AMD 2019--21, share still resting at 1\,ms / 1\,s /
60\,s: real 0.755 / 0.327 / 0.044, ours 0.762 / 0.312 / 0.036, Poisson 0.999 / 0.617 / 0.118. Cancel lifetimes pass
in \sxLifeOurs{} of 8 (Poisson \sxLifePoisson)."""),
    dict(n=12, title="With agents, held-out error falls in all 8 stock-eras", part="Q1: the state",
         link=r"""Does the calibrated market reproduce days it was not fitted on?""",
         text=r"""Now the full market, scored by \stress{J}: how far 13 statistics of the simulated day, such as order and trade
rates, spread, queue sizes and volatility, sit from the real day, in units of normal day-to-day variation.
\stress{Lower is better}. \pausecue{} Each row is a stock-era. Grey: order flow alone. Ring: with the traders. Dot: plus
market orders sized by the queue they hit. The traders lower the error in \stress{all eight}; on average from \sxJBg{}
to \stress{\sxJNew}, \stress{\sxJCut{} percent lower}. Volatility reaches the real level in \sxVolOk{} of 8, against
none without traders. The honest cost: detailed order-flow checks passed fall from \sxTierABg{} to \sxTierASel{} of 64.
So the first question, the state: \stress{yes}.""",
         trans=r"""The state is right. Now the reaction, starting with fills.""",
         notes=r"""The 13 moments: add, cancel and market-order rates per side; median best-queue size per side; mean
spread; trade-sign autocorrelation at lags 1 and 10; mid-price changes per minute; 1-minute realised variance.
$J$ = mean $z^2$. Mean path in the figure: \sxJBg{} $\to$ \sxJSel{} (agents) $\to$ \sxJNew{} (plus queue-sized market
orders, which help in \sxNewWins{} of 8). \sxRunaway{} runaway windows in \sxRunawayRuns{} closed-loop runs. Agents:
per stock-era the better of two calibrations (selection-optimistic; the confirmation uses one recipe). Volatility: real
level = $|z| \leq 0.9$. On synthetic data the flow parameters come back within \sxBias{} percent; the agent
parameters are not identified."""),
    # ================================================================================================== Q2
    dict(n=13, title="Passive fills: too slow in the first second", part="Q2: the reaction",
         link=r"""Does a resting order fill as often as in the real queue?""",
         text=r"""I will start with the reaction that is \stress{not yet right}. Take an order that joins the queue at the
best price. In the real queue, it fills within one second with probability \exFillAOneExact: about \stress{one order in
nine}. In our simulator: \exFillAOneSim, about \stress{one in twenty}. By one minute, the two curves meet. So our market
is too slow to fill in the first second. \pausecue{} By the pass mark we fixed in advance, \exShare{} percent of the
fill tests pass. We do not hide this result. We went after its cause, and the cause turned out to be the most
interesting finding of the work.""",
         trans=r"""But first, the other reaction: impact.""",
         notes=r"""2019--21 shown; 2025--26: \exFillCOneExact{} vs \exFillCOneSim{} at 1\,s. \exPass{} of \exCells{}
tests pass; fill-probability failures are mostly under-fill (\exUnder{} vs \exOver). Order flow alone passes more fill
tests than with agents (\exAnyBg\,\% vs \exAnySel\,\%). \exZeroBand{} failures are cells whose real fill probability
never varies. Green dashed: the naive touch rule on the real replay, which over-fills (\exFillAOneTouch{} at 1\,s)."""),
    dict(n=14, title="Agents move impact toward the square-root law", part="Q2: the reaction",
         link=r"""Does a metaorder move the price as real metaorders do?""",
         text=r"""We let a simulated fund execute a thirty-minute metaorder and compare with its dry twin, at five sizes,
on unseen days. Remember the square-root law: four times the size, about twice the move. \pausecue{} With order flow
alone, four times the size moves the price about \stress{three and a half} times as far, an exponent of
\sxImpDeltaBg, and almost nothing fades: \sxImpLeftBg{} percent is still there an hour later. With the traders, about
\stress{three times}, an exponent of \stress{\sxImpDelta}, and \stress{\sxImpLeft{} percent} remains. The green bands
are the published ranges. \pausecue{} Both numbers move the right way; neither is inside the range yet, and at one
percent of daily volume the impact is still about \sxImpTimes{} times too large. So question two: \stress{partly}.""",
         trans=r"""Back to fills: why are they too slow?""",
         notes=r"""Conversions: $4^{0.92} \approx 3.6$, $4^{0.78} \approx 3.0$, $4^{0.5} = 2$; the literature's
$\delta$ 0.4--0.7 gives 1.7--2.6. Probe TWAP from 10:30, 8 stock-eras $\times$ 2 folds, 8 seeds $\times$ (1 dry + 5
sizes $\times$ 2 sides), \sxImpPairs{} pairs per size. Fitted amplitude $Y$ = \sxImpY{} with agents, \sxImpYBg{} for
order flow alone. Literature: $\tfrac12$--$\tfrac23$ left. A latent-liquidity layer for impact is an open decision."""),
    # ================================================================================================== Q3
    dict(n=15, title="The statistics say the queue is right; the intervention disagrees", part="Q3: the cause",
         link=r"""Is the error in matching, or in the order flow?""",
         text=r"""Like a detective, we rule out suspects. \stress{Suspect one: the matching engine.} We feed it the
\stress{real} order flow, and a simple queue-position model reproduces the exact replay on \exNvMbpA{} percent of days.
Matching is innocent. \pausecue{} \stress{Suspect two: the queue.} On the right: the queue in front of our order shrinks
at exactly the real speed. After ten seconds, \exAdvASim{} of it is left in the simulator and \exAdvAReal{} in reality.
Any statistics-based test would pass this simulator. And yet our order fills \stress{half as often}. \pausecue{} This is
the car with the perfect photograph and the wrong brakes. Only the interventional test, actually placing the order,
reveals it.""",
         trans=r"""So where do the missing fills go?""",
         notes=r"""Days passing: simulation \exNvSim\,\%, touch \exNvTouch\,\%, trade-through \exNvThrough\,\%, queue model
\exNvMbpA\,\%. Mean absolute error against exact replay: simulation \exErrSim, touch \exErrTouch, trade-through
\exErrThrough, queue model $n = 1$ \exErrMbpA. 2025--26: \exAdvCSim{} simulated vs \exAdvCReal{} real left after
10\,s; \exFillCOneSim{} vs \exFillCOneExact{} filled within 1\,s."""),
    dict(n=16, title="In simulation, the last order at a price waits for a sweep", part="Q3: the cause",
         link=r"""Where do the missing fills go?""",
         text=r"""We traced every fill. In the real market, the queue ahead of us ends in a trade \stress{twice as often} as in
the simulator; cancellations match. The missing fills come with the price moving \stress{toward} our order. \pausecue{}
The figure is the experiment: same runs, same random numbers, order placed and never placed. Without our order, the
simulated price moves both ways equally. With it, moves toward the order \stress{halve}: our own order changes the
simulated flow. \pausecue{} Why? In a real market, when a few shares are left at a price, someone trades them out. In
ours, the last order at a price \stress{waits} for a sweep. The missing mechanism: \stress{the trade that ends a thin
queue}.""",
         trans=r"""So can we put that mechanism back?""",
         notes=r"""2019--21, 1\,s: \ufAOneFReal{} real vs \ufAOneFSim{} simulated filled; queue ahead ended by a trade
\atAOneDepXReal{} vs \atAOneDepXSim; by a cancel \atAOneDepCReal{} vs \atAOneDepCSim. Fills with the price moving toward
the order \ufAOneTowFReal{} vs \ufAOneTowFSim; other fills \ufAOneOthFReal{} vs \ufAOneOthFSim. Paired runs (order flow
alone, \ufNoDays{} stock-days): toward \ufAOneTowWithout{} without the order, \ufAOneTowWith{} with it. Not a replay
artefact: without orders crossing into the emptied price the replay still fills \ufAOneNoCross. Real market orders hit
queues under 100 shares about 3 times a second; the simulated rate is flat at 0.3--0.5."""),
    dict(n=17, title="The fix: market orders that take what the queue holds", part="Q3: the cause",
         link=r"""Can the missing mechanism be put back?""",
         text=r"""So we put it back. Each simulated market order now takes a \stress{share of the queue it meets}, and
that share is learned from real trades on the training days. No fill data, no tuning to the fill test. \pausecue{}
Three things happen. The order flow gets closer to unseen days in \stress{all eight} stock-eras. Within one second, the
fill rate in 2019--21 moves from \mqFillAOneBefore{} to \mqFillAOneSim, against \mqFillAOneExact{} in the real queue:
about \stress{\mqGapClosedA{} percent of the gap} closed. And the failures no longer lean one way. \pausecue{} By the
same pass mark, \stress{\mqShare{} percent} of the fill tests pass, up from \exShare. Closer, not yet right.""",
         trans=r"""All of this came from four stocks. Does it hold anywhere else?""",
         notes=r"""Failing fill-probability tests, too few vs too many fills: \mqUnderBefore\,/\,\mqOverBefore{} before,
\mqUnder\,/\,\mqOver{} now. 2025--26 at 1\,s: \mqFillCOneBefore{} $\to$ \mqFillCOneSim{} (real \mqFillCOneExact;
\mqGapClosedC\,\% of the gap). AMD and MSFT in 2025--26 now over-fill and lose passes; INTC and NVDA in 2025--26 keep
the earlier configuration because the held-out screen preferred it. Order-flow error \sxJBg{} $\to$ \sxJBgMseven{}
(mean of 8)."""),
    # ================================================================================================== Q4
    dict(n=18, title="We froze the recipe, then tested it on data it had never seen", part="Q4: confirmation",
         link=r"""Does it hold where nothing was chosen?""",
         text=r"""Everything so far comes from four stocks, and their held-out days also guided our choices. That makes
results look better than they are. So, \stress{before looking at any new data}, we wrote down one recipe and six tests,
and froze them. \pausecue{} Then new data: \stress{twenty stocks} we had never touched, from Apple to Verizon, in both
periods; \stress{three later trading days}, after every day we had used; and \stress{two other exchanges}. Two tests ask
whether the order flow is more likely than the simpler model; four ask whether the day's error falls. Each is one-sided
and corrected for running six at once. Whatever came out, we report it.""",
         trans=r"""Here is what came out.""",
         notes=r"""Frozen 10 Dec 2026, 13:06 IST, with its SHA-256 recorded; anything added later is labelled exploratory.
One recipe for every stock: cancellation prior capped at 3, the trade-gap refill when the mean spread is below 1.5
ticks, queue-sized market orders, agents calibrated the same way (an evolutionary search, 16 rounds, two folds).
Facebook is FB in 2019--21 and META in 2025--26. Tests: sign tests for the likelihood gains, Wilcoxon signed-rank for
$J$; corrected for running six tests, at 0.05 within each part. Units: stock-eras (new stocks), stocks (later days)."""),
    dict(n=19, title="Confirmation: results of the six tests", part="Q4: confirmation",
         link=None,
         text=r"""On the twenty new stocks, \stress{five of the six} tests are confirmed. Queue state and Hawkes clustering make
the real events more likely in all forty stock-eras. Our order flow beats Poisson and queue-reactive, and the
queue-sized market orders help: the median error is \cfIJCutMone{} percent below queue-reactive. \pausecue{} One test is
\stress{not confirmed}: the agents on the new stocks. They win in \cfIAgentsWins{} of 40, close to a coin toss.
\pausecue{} On the three later days, \stress{all six} are confirmed, the agents included, in \cfTAgentsWins{} of 24
stocks. That is the cleaner agent test: those days were never in any fit. \pausecue{} At the bottom, a secondary
check: on the later days the fill tests pass as often as on our development days from the same period.""",
         trans=r"""Now the same tests, stock by stock.""",
         notes=r"""Sign tests for the likelihoods, Wilcoxon signed-rank for $J$, corrected for running six tests within each part. New
stocks, wins and corrected $p$: queue state \cfILLoneWins/40 (\cfILLoneP), Hawkes \cfILLthreeWins/40 (\cfILLthreeP), ours vs Poisson
\cfIVsMzeroWins/40 (\cfIVsMzeroP), vs queue-reactive \cfIVsMoneWins/40 (\cfIVsMoneP), queue-sized market orders
\cfIMSevenWins/40 (\cfIMSevenP), agents \cfIAgentsWins/40 (\cfIAgentsP). Later days: \cfTLLoneWins/24 (\cfTLLoneP),
\cfTLLthreeWins/24 (\cfTLLthreeP), \cfTVsMzeroWins/24 (\cfTVsMzeroP), \cfTVsMoneWins/24 (\cfTVsMoneP),
\cfTMSevenWins/24 (\cfTMSevenP), agents \cfTAgentsWins/24 (\cfTAgentsP). Median $J$, new stocks: Poisson \cfIJMzero,
queue-reactive \cfIJMone, ours \cfIJBg, with agents \cfIJFull; later days \cfTJMzero, \cfTJMone, \cfTJBg, \cfTJFull.
Volatility at the real level ($|z| \leq 0.9$) on new stocks: with agents \cfIVolOkFull{} of 40, ours alone
\cfIVolOkBg, Poisson \cfIVolOkMzero, queue-reactive \cfIVolOkMone. The new-stock
agent test has a small leak in the agents' favour, noted before the results; it still did not confirm. Exploratory
sensitivity: with a robust error (median $|z|$) the queue-sized market orders on later days win 14 of 24 ($p = 0.19$)
and the agents 15 of 24 (0.076). Secondary fills on the later days (4 development stocks, \ooDaysFoldA{}
stock-days, pre-registered as descriptive): \ooPassFoldA/\ooCellsFoldA{} and \ooPassFoldB/\ooCellsFoldB{} tests pass
(\ooShareFoldA{} and \ooShareFoldB\,\%) for the two agent calibrations; development days of 2025--26:
\ooDevShareC\,\% (\ooDevShareCThree\,\% for tests with exactly 3 days, as here); the overall \mqShare\,\% includes
2019--21. Failing fill-probability tests lean to too many fills: \ooOverFoldA{} and \ooOverFoldB{} over, \ooUnderFoldA{}
and \ooUnderFoldB{} under. Within 1\,s: simulated \ooFillOneSimFoldA{} and \ooFillOneSimFoldB, real
\ooFillOneExactFoldA."""),
    dict(n=20, title="Confirmation, stock by stock", part="Q4: confirmation",
         link=r"""Is the result carried by a few stocks?""",
         text=r"""Each dot is one stock: its error divided by the comparison model's. Below the line, ours is closer to the real
day. Against Poisson and queue-reactive, most dots sit near \stress{a fifth} of the error. The agents' panel straddles
one on the new stocks: that is the test that failed. \pausecue{} And the triangles: in \cfIRunAny{} of 40 new
stock-eras the simulated \stress{spread runs away}. All are books whose spread is usually wider than one and a half
ticks; none of the \cfINarrow{} narrower books. The tests rank stocks, so a runaway counts once. But it is a failure,
and it tells us where to look next.""",
         trans=r"""Last, the exchange itself.""",
         notes=r"""Runaway: $J$ above 100, a threshold chosen after the results (descriptive). New stocks: ours \cfIRunBg{} of 40
(AMZN, AVGO, GOOG 2019--21; COST 2025--26), with agents \cfIRunFull{} (ADBE, AVGO, GOOG 2019--21; AVGO, MU 2025--26),
without queue-sized market orders \cfIRunNoMSeven, Poisson \cfIRunMzero, queue-reactive \cfIRunMone. Later days: ours
COST; queue-reactive PFE (volatility). The spread drives every runaway except PFE's. For AMZN and GOOG in 2019--21 the
simulated spread is hundreds of real day-to-day deviations too wide on every day: systematic, not one bad day."""),
    dict(n=21, title="Two more exchanges replay clean; one used a different rule", part="Q4: confirmation",
         link=r"""Is the exchange itself right on other venues?""",
         text=r"""This check is exploratory, added after the plan was frozen. We replayed two other Nasdaq exchanges, BX and PSX,
through the same engine: all \cfVenSymDays{} stock-days replay \stress{clean}. Our engine fills orders first come, first
served; on BX, \cfVenBXAll{} percent of trades hit the oldest order, as they should. \pausecue{} PSX is the interesting
one. Until November 2019 it \stress{shared each trade among the orders at a price in proportion to their size}. We wrote
down the prediction before looking: PSX should fall below the others before that date and catch up after. It does:
\stress{\cfVenPSXPre{} percent} before, \stress{\cfVenPSXPost{} percent} after. The check sees a matching rule it was
never told about.""",
         trans=r"""So, the answers.""",
         notes=r"""PSX allocated pro rata by size until 1 Nov 2019 (Nasdaq's PSX article, editor's note of 6 Nov 2019;
Federal Register 2020-07653). Six days before, two after; one-sided Mann--Whitney with days as units, $p = 0.036$, the
smallest possible with 6 + 2 days. Not near 0 under pro rata, because a price level with a single order is consistent
with any rule. Nasdaq \cfVenNasdaqForBX\,\%: the 1--2\,\% non-FIFO executions known from development."""),
    # ================================================================================================== answers
    dict(n=22, title="Answers to the four questions", part="Answers",
         link=r"""What, then, can we claim?""",
         text=r"""\stress{The state: yes.} Every mechanism beats the one before it in all eight stock-eras, and with the
traders the error falls by \sxJCut{} percent. \stress{The reaction: partly.} Impact moves toward the square-root law but
is still too large, and passive fills are too slow in the first second. \stress{The cause: found.} Matching the
statistics did not give a faithful reaction; the interventional test named the missing mechanism, and putting it back
moved the fill tests from \exShare{} to \mqShare{} percent. \stress{Confirmation: mostly.}
\the\numexpr\cfINConf+\cfTNConf\relax{} of twelve frozen tests hold on data we never touched; the agents are not
confirmed on new stocks, and on some wide-spread books the spread runs away. \pausecue{} In practice: use the simulator
today for strategies that depend on the market's state, and for order-level execution logic. Do \stress{not yet} trust
it for fill rates in the first second, or for the impact of very large orders; and on wide-spread books, first check
that the spread stays bounded.""",
         trans=r"""Those limits deserve their own slide.""",
         notes=r"""Use it for: order-flow and state studies, agent ablations, interventional diagnosis, paired comparisons
on identical random streams. Not yet for: passive-fill rates in the first second, impact above about 1\,\% of daily
volume."""),
    dict(n=23, title="Limitations and future work", part="Outlook",
         link=r"""What could make these results wrong, and what comes next?""",
         text=r"""Each limitation on the left has its next step on the right. Passive fills are \stress{still too slow} in
the first second, though closer since the fix; next, we find why the last order at a price still waits after cancels.
Impact is \stress{too steep} above about one percent of daily volume; next, a \stress{latent-liquidity layer}, the
buyers and sellers waiting off the book. On some wide-spread books the \stress{spread runs away}; next, we trace what
empties the book, and rerun the frozen tests. The traders help on the later days but are \stress{not confirmed} on new
stocks, and their parameters are not pinned down by the data. And we have no metaorders of our own, so impact is
checked against published studies.
\pausecue{} Then the goal in the title: \stress{shock the market itself}. A market maker walks away, volatility jumps,
and we measure how each strategy fares. Each step must pass the same exam on unseen days.""",
         trans=r"""To close.""",
         notes=r"""Construct threat: \exZeroBand{} failing fill cells have a real fill probability that never varies
across days, so any simulated fill fails them. The fill reference's strict--upper interval is narrower than the gap we
report. Stress scenarios report $P^{*}(Y \mid c, \mathrm{do}(a))$ per strategy. Open question: does interventional
fidelity predict how strategies rank, better than matching the statistics?"""),
    dict(n=24, title="References", part="References (not spoken)", link=None, text="", trans=None, notes=None),
    dict(n=25, title="Thank you", part="Closing and Q\\&A", link=None,
         text=r"""Thank you. In one line: do not just make the market \stress{look} real; make it \stress{react} like
the real one. I am happy to take questions.""", trans=None, notes=None),
]

QA = [
    (r"""What is new here, in one sentence?""",
     r"""A simulator of the exchange driven by mechanisms and judged by how it reacts to our own orders, not by how its
     data look; and an interventional diagnosis that names the mechanism behind a wrong reaction."""),
    (r"""Why should a trading firm care?""",
     r"""A back-test in which the market never reacts gets fills and impact wrong, and with them the strategy's
     profit. Our tests say where this simulator can be trusted today, and where not yet."""),
    (r"""Are the baselines fair?""",
     r"""They are our own implementations of the classical models, fitted on the same days with the same
     leave-one-day-out protocol and scored on the same held-out events, so each layer gets the same chance. We did not
     rerun neural generators; for them we only quote published impact exponents."""),
    (r"""What does ``nats per event'' mean?""",
     r"""It is the average log-likelihood gain per event on unseen days. A gain of 0.7 nats means the real event is
     about twice as likely under our model, $e^{0.7} \approx 2$; 2.7 nats means about 15 times."""),
    (r"""Can a strategy cheat inside the simulator?""",
     r"""No. It sees the market only through the firewall: latency, feeds and its own order ids. We audit
     this by rerunning with engine-only information changed; every strategy input must stay the same. The audit found
     two leaks, both fixed, and accounts are exact in integers."""),
    (r"""Can another researcher use it?""",
     r"""Yes. A strategy plugs in through one interface, including a reinforcement-learning environment that
     keeps training, tuning and test dates apart, and every run reproduces the same event log."""),
    (r"""Your simulated state matches. Why are outcome statistics not enough?""",
     r"""Because the same statistics can come from different mechanisms. Our queue shrinks at the real rate,
     \exAdvASim{} against \exAdvAReal{} left after ten seconds, yet our order fills half as often. Only an intervention,
     placing the order and comparing with the run without it, revealed the error."""),
    (r"""Is the replay reference really model-free?""",
     r"""It assumes that a small order changes nobody's behaviour and bounds the unknown queue position between a
     strict and an optimistic rule. That interval is narrower than the gap we report, and we checked the reference
     against an independent book rebuild from raw messages."""),
    (r"""Why not tune the impact to the square-root law?""",
     r"""The literature measures other people's metaorders, under other conditions. Tuning to it would make the check
     circular, so it stays a check. Fixing impact needs a mechanism, such as latent liquidity, tested on held-out
     days, and ideally independent metaorder data."""),
    (r"""How does this compare with neural generators?""",
     r"""We did not rerun them. Our exponent, \sxImpDelta, falls inside the range reported for them, so mechanisms alone
     did not fix impact. What mechanisms give us is a diagnosis: we can name the piece of order flow that is missing."""),
    (r"""Why not tune the cancel model until the fills match?""",
     r"""Because that would fit the test, not the market. The rule was fixed in advance and there are no fill-specific
     parameters. A fix must come from a better order-flow model that improves held-out days."""),
    (r"""Is the missing toward move just because your order is invisible in the replay?""",
     r"""We bounded it. The only fill the invisible order can create is an opposite order posted into the emptied price;
     without those the replay still fills \ufAOneNoCross{} within a second in 2019--21, against \ufAOneFSim{} simulated.
     And without the order the simulated price is symmetric, so the asymmetry comes from the simulated flow meeting the
     order."""),
    (r"""Why does order flow alone pass more tests than with agents?""",
     r"""The agents fix volatility and the day's statistics, but they also change sweeps, cancel positions and book
     shape. The held-out checks recorded that trade-off; the fill test shows it again."""),
    (r"""What are you doing about the fills now?""",
     r"""Market orders sized by the queue they hit, the piece that ends thin queues. On unseen days they lower
     the order-flow error in all 8 stock-eras, and the fill tests passing rose from \exShare{} to \mqShare{} percent.
     An earlier variant, aimed at the queue's level, moved trades away from the order and was not adopted. Next: why
     the last order at a price still waits after cancels."""),
    (r"""Why are the agents confirmed on later days but not on new stocks?""",
     r"""On the new stocks they win \cfIAgentsWins{} of 40, close to a coin toss, even with a small leak in their favour
     that we wrote down before the results. On the later days, never used in any fit, they win \cfTAgentsWins{} of 24.
     We report both. The honest reading: the agents help on some stocks and not on others, and we do not yet know
     which; their parameters are not identified, so that is the next question."""),
    (r"""What are the runaways, and why not fix them before reporting?""",
     r"""In \cfIRunAny{} of 40 new stock-eras the simulated spread blows out, all in books whose spread is usually wider
     than 1.5 ticks. The tests were frozen, so we report the result as it came out; changing the model after seeing
     these data would turn the confirmation into another development round. The fix goes through the same screen on
     held-out days, followed by a fresh confirmation."""),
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
    s = int(round(sec))
    return f"{s // 60}:{s % 60:02d}"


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
\definecolor{navy}{HTML}{0B2545}\definecolor{ink2}{HTML}{5E6875}\definecolor{mechd}{HTML}{1A5FAF}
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
\input{../assets/numbers_m7.tex}
\input{../assets/numbers_confirm.tex}
\input{../assets/numbers_exp5oot.tex}
\begin{document}
{\LARGE\bfseries\color{navy}Speaker script\par}
\vspace{0.4em}
{\large Shock the Market, Not the Statistics: Mechanism-Space Control for Closed-Loop Interventional Limit Order Book
Simulation\par}
\vspace{0.3em}
{\color{ink2}Tushar Chaturvedi and Manoj Thakur \textperiodcentered{} Indian Institute of Technology Mandi\par}
\vspace{1em}
""",
         r"""\textbf{How to use this script.} The talk has 25 slides: the title (1) and the outline (2); the introduction
(3--6): why the reaction matters, the problem, related work, and the four questions with the contributions; method and
data (7--10); then one block per question: Q1 the state (11--12), Q2 the reaction (13--14), Q3 the cause (15--17), Q4
confirmation (18--21); the answers (22), limitations and future work (23), references (24, not spoken) and the close
(25). The narration is written to be spoken, not read off the slides, for judges and a mixed audience: each
idea comes first as a plain picture, then with its technical name, then with the number. \stress{Bold blue} marks words
to stress; \pausecue{} marks a short pause (one breath). Each slide opens with the question it answers (in italics, not
on the slide) and ends with a transition. Presenter notes give exact numbers and definitions for questions; they are
not part of the talk. Every measured number is the same macro as on the slides; plain-language conversions (for
example ``2 to 15 times more likely'') are computed from them and shown in the presenter notes.

\textbf{The hooks.} Three images carry the talk; deliver them slowly, looking at the audience: the strategy that wins in
the simulator and loses live (slide 1); the photograph and the brake, that is, statistics against reaction (slides 4,
15 and 22); and the queue at a counter for fills (slide 3), which returns as the detective story of slides 15--16. The
title panel (slide 1) already shows the punchline: the statistics agree, the reaction does not.""",
         f"""
\\textbf{{Timing.}} Durations come from the word count of the narration at {WPM} words per minute, a calm conference
pace. The script has {total} spoken words, about {mmss(cum)}; at 150 words per minute it takes about
{mmss(total / 150 * 60)}.
""",
         r"""\begin{center}\small\renewcommand{\arraystretch}{1.08}\begin{tabular}{@{}r>{\raggedright\arraybackslash}p{7.1cm}>{\raggedright\arraybackslash}p{3.0cm}rrr@{}}\toprule Slide & Title & Part & Words & Time & Cumulative\\\midrule""",
         *rows,
         f"\\midrule & \\textbf{{Total}} & & \\textbf{{{total}}} & & \\textbf{{{mmss(cum)}}}\\\\\\bottomrule\\end{{tabular}}\\end{{center}}",
         r"""\textbf{Adapting the length.}\begin{itemize}[leftmargin=1.2em,itemsep=0.2em]
\item \textbf{10 minutes:} on slide 2 say one sentence; on slides 5 and 6 say only the gap and the four questions;
on slide 9 say only the first and last sentences; skip slide 11 (its numbers return on slide 22); on slide 21 say only
the PSX result; on slide 23 name the first two limitations and the stress-test goal.
\item \textbf{20 minutes:} on slide 7 add the firewall audit and on slide 10 the fill-test design, both from the notes;
on slide 12 walk through the stock-eras one by one; on slide 16 add the numbers from the notes.
\end{itemize}

\textbf{Plain words for the key terms} (for questions; the narration already uses them).

{\small\renewcommand{\arraystretch}{1.12}
\begin{tabular}{@{}>{\raggedright\arraybackslash}p{3.6cm}>{\raggedright\arraybackslash}p{12.2cm}@{}}
\toprule
Order book & the queues of resting buy and sell orders at each price \\
Resting order, fill & an order waiting in the queue at its price; it fills when the orders ahead are traded or cancelled \\
Metaorder & a large order split into many small ones over time, as a fund does \\
Square-root law & the price move grows as the square root of the size: four times the size, twice the move \\
Relaxation & the part of the move that fades after the metaorder ends (real: a third to a half) \\
Held-out day & a day not used for fitting: the exam question the model never saw \\
Stock-era & one stock in one period; four stocks in two periods give eight (forty in the confirmation) \\
Pre-registered test & a test written down and frozen before the data were seen, reported whatever the outcome \\
Large-tick, small-tick & the spread is nearly always one cent, or often several cents \\
Nats per event & log-likelihood gain per event on unseen days: 0.7 nats is about twice as likely, 2.7 about 15 times \\
Poisson, queue-reactive, Hawkes & orders at random at fixed rates; rates that respond to the queues; orders that
trigger more orders, in bursts \\
Agents & simulated traders: funds executing metaorders, and a market maker \\
Moment error $J$ & distance of 13 statistics of the day from the real day, in units of real day-to-day variation;
lower is better \\
Dry twin & the same simulated day, with the same random numbers, without our order \\
Interventional law, do($a$) & what the market does when we impose our orders: the brake test, not the photograph \\
Firewall & the strategy sees only what a real trader sees, with latency \\
\bottomrule
\end{tabular}}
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
