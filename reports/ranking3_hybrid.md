# Two hybrid engines for execution tactics: tried on development stocks, neither adopted

25 December 2026. Work of 24–25 December, third step of the ranking programme. Development work on 8 of the second test's stocks, which are
development data since that test was analysed. An adoption rule was written before any result
(`runs/rank2/NOTES.md`, 13:06 IST) and used unchanged for both designs and for a later look at the first design
with more runs per entry. It decided whether a hybrid would go to a
confirmatory test on 16 new stocks. That test's protocol and stock list were frozen at 14:09 IST
(`reports/ranking3_protocol.md`, `runs/rank2/FRESH3_STOCKS.md`). All numbers below are development results. None is
confirmatory.

## 1. Answer

**Neither hybrid is adopted, so the confirmatory test was not run.**

| | Ours | First hybrid | Second hybrid |
|---|---|---|---|
| What the transformer supplies | nothing | market orders | market orders and cancellations at the best |
| Rank agreement ρ | **0.885** | 0.82 | 0.81 |
| Error in cost differences (bp) | 1.37 | **0.87** | 1.04 |
| Stocks where the error is below ours | | 8 of 8 | 7 of 8 |
| Too-cheap bias of resting tactics cut by | | **61 %** | 35 % |
| Adopted | | no | no |

* Both hybrids size the cost differences between tactics better than our engine.
* Both order the tactics worse. The rule allowed a loss of at most 0.02 in rank agreement; they lost 0.06 and 0.07.
* The second design was meant to keep the first one's gain and win back the ranking. It did neither: the ranking
  stayed as bad and part of the cost gain was lost.
* A third look gave the first design and our engine 8 runs per entry instead of 2 (section 7). Half of the ranking
  gap turned out to be noise, but the rest (−0.031) still breaks the rule. Not adopted.

The 16 new stocks stay unseen. None of their outputs was read.

## 2. Why a hybrid

The second test found that no simulator is best at everything:

* our engine has the most realistic book, and ranks tactics about as well as the queue-reactive models;
* every parametric engine, ours included, makes resting orders 1–3 bp too cheap;
* the transformer has no such bias, but ranks tactics worse.

A fill diagnostic on the development stocks located the bias. Ours fills resting orders fully far more often than
the market, at about the real cost given a fill:

| Tactic | Ours | Real |
|---|---|---|
| Join, 30 s | 0.56 | 0.36 |
| One tick behind, 120 s | 0.67 | 0.33 |

The transformer's fill shares are close to real.

The hybrid therefore takes each part from the model that gets it right:

* our order-flow model places and cancels limit orders, with its own market orders switched off;
* the transformer supplies the market orders, drawn from their hazard given the event history. That history includes
  the strategy's own orders.

Both run in one matching engine. There is no fill or cost parameter.

## 3. First design: one setting, fixed on order flow

In the first runs the two generators fed each other. The transformer put the chance of a market order at 0.10 per
event, against a real 0.02. Each market order excites our model's flow, which gives the transformer more draws. So
each drawn market order is kept with one probability a, the same for every stock. It was chosen to match the real
market-order rate in 2-minute runs without a strategy (8 stocks × 4 days, every 8th entry, 2 seeds).

| a | Simulated / real market orders (median) | Simulated / real events |
|---|---|---|
| 0.1 | 0.12 | 0.44 |
| 0.2 | 0.26 | 0.47 |
| 0.3 | 0.42 | 0.50 |
| **0.5** | **0.88** | 0.57 |
| 0.7 | 1.64 | 0.77 |
| 1.0 | 4.80 | 1.39 |

The grid as first written ended at 0.3, which reaches only 42 % of the real rate. It was extended before any ranking
result existed, and the logged amendment kept the same rule, so a = 0.5. The event rate stays below real (0.57). Our
own full engine reaches 0.64 in the same set-up, so most of that gap is not caused by the hybrid.

## 4. First design: result on the development stocks

152 stock-days (8 stocks × 19 days, every 4th entry, seeds 1 and 2): 158 080 runs, none crashed, 9 hit the event cap.
Every other arm uses the second test's rows for the same entries.

| Arm | Rank agreement ρ | Error in cost differences (bp) | Regret (bp) |
|---|---|---|---|
| Hybrid | 0.82 | 0.87 | 0.16 |
| Ours | **0.885** | 1.37 | 0.09 |
| Transformer | 0.81 | **0.58** | 0.20 |
| Hawkes queue-reactive | **0.90** | 1.09 | 0.27 |
| Queue-reactive | 0.87 | 1.33 | **0.03** |
| Poisson | 0.70 | 4.79 | 0.49 |

**Adoption rule:**

| Condition | Required | Result | Verdict |
|---|---|---|---|
| Cost-difference error below ours | at least 6 of 8 stocks | 8 of 8 | pass |
| Rank agreement minus ours | not below −0.02 | −0.06 | **fail** |
| Crashed runs | at most 1 % | 0 | pass |

**Bias by tactic** (simulated minus real cost, bp; negative = too cheap):

| Tactic | Hybrid | Ours | Transformer |
|---|---|---|---|
| Cross | +0.09 | −0.06 | +0.22 |
| Join, 10 s | −0.32 | −1.27 | +0.10 |
| Join, 30 s | −0.86 | −2.36 | −0.12 |
| Join, 120 s | −1.10 | −2.47 | −0.02 |
| Static, 30 s | −0.64 | −2.17 | −0.14 |
| Static, 120 s | −0.79 | −2.80 | +0.37 |
| Behind, 30 s | −0.63 | −1.46 | −0.02 |
| Behind, 120 s | −1.01 | −1.83 | +0.43 |
| Improve, 30 s | −0.63 | −0.95 | +0.23 |
| Imbalance, 30 s | −0.02 | −0.53 | +0.11 |

## 5. First design: reading

* **The fix works on cost levels.** Taking the market orders from the transformer removes most of the too-cheap bias.
  The error in cost differences drops by a third.
* **It does not work on ranking.**
  * The hybrid orders the tactics worse than our engine.
  * The Hawkes queue-reactive model ranks better than the hybrid on all 8 stocks.
  * The transformer alone still sizes the cost differences best.
* **The trade-off.** Moving resting costs towards the transformer's also moved the ranking towards the transformer's.
  None of the engines built so far is best at both.
* **Limit.** All of this is on development stocks. Since the hybrid was not adopted, there is no confirmatory evidence
  either way.

## 6. Second design: the transformer also cancels at the best

Written before any of its code or results (`runs/rank2/NOTES.md`, 15:26 IST), after the first design failed.

* **Idea.** In the first hybrid the queue at the best still shrank by our model's cancellations, while the transformer
  saw and reacted to the strategy's order. Handing those cancellations to the transformer too lets the same model
  that decides when a resting order is hit also decide how fast the queue ahead of it disappears.
* **Design.** As the first hybrid, plus the transformer supplies cancellations at the same-side best. Our model's
  cancellations at the best are switched off; its cancellations behind the best stay. A drawn cancellation removes
  resting volume at the best (closest size, newest first). There is still no fill or cost parameter.
* **Two settings, fixed on order flow** by the same kind of rule: each drawn market order is kept with probability
  a_m and each drawn cancellation with probability a_c, chosen to match the real rates of both in 2-minute runs
  without a strategy (same 32 stock-days). Grid a_m ∈ {0.3, 0.5, 0.7} × a_c ∈ {0.1, 0.25, 0.5, 1.0}.

| a_m | a_c | Market orders / real | Cancels at the best / real |
|---|---|---|---|
| 0.3 | 1.0 | 0.53 | 0.54 |
| 0.5 | 0.5 | 1.20 | 0.36 |
| **0.5** | **1.0** | **1.07** | **0.78** |
| 0.7 | 1.0 | 2.00 | 1.10 |

The rule chose (0.5, 1.0): keep every cancellation the transformer draws. Even then they reach only 78 % of the real
rate. 384 calibration runs, none crashed.

**Result**, on the same 152 development stock-days as the first design (158 080 runs, none crashed, 7 hit the event
cap):

| Condition | Required | Result | Verdict |
|---|---|---|---|
| Cost-difference error below ours | at least 6 of 8 stocks | 7 of 8 | pass |
| Rank agreement minus ours | not below −0.02 | −0.07 | **fail** |
| Crashed runs | at most 1 % | 0 | pass |

**Bias by tactic** (simulated minus real cost, bp; negative = too cheap):

| Tactic | Second hybrid | First hybrid | Ours |
|---|---|---|---|
| Cross | +0.13 | +0.09 | −0.06 |
| Join, 10 s | −0.64 | −0.32 | −1.27 |
| Join, 30 s | −1.37 | −0.86 | −2.36 |
| Join, 120 s | −1.57 | −1.10 | −2.47 |
| Static, 30 s | −1.31 | −0.64 | −2.17 |
| Static, 120 s | −1.40 | −0.79 | −2.80 |
| Behind, 30 s | −1.25 | −0.63 | −1.46 |
| Behind, 120 s | −1.27 | −1.01 | −1.83 |
| Improve, 30 s | −1.07 | −0.63 | −0.95 |
| Imbalance, 30 s | −0.12 | −0.02 | −0.53 |

**Reading.**

* Resting orders became too cheap again, though less than in our engine. Why is not known: the design changes the
  queue at the best in more than one way (the transformer's cancellations reach only 78 % of the real rate, and they
  react to the strategy's order). This was not tested separately.
* Rank agreement did not recover (0.81 against the first design's 0.82). Who cancels at the best is not what costs the
  ranking.
* This was the second candidate tried on the same development stock-days. Choosing between candidates on them is
  what the confirmatory test guards against; with neither adopted, there is nothing to confirm.

## 7. Third look: the first design with 8 runs per entry

Written before any new run (`runs/rank2/NOTES.md`, 25 December, 10:56 IST), after both designs had failed.

* **Why.** With 2 runs per entry the first design's tactic order is noisy:
  * with 1 run per entry its ρ is 0.78 or 0.72, depending on the seed (ours: 0.88 or 0.87);
  * per stock, the tactic orders from the two seeds agree at 0.81 (ours: 0.97).

  The rule compared both engines at 2 runs, which penalises the noisier one.
* **What changed.** Only the number of runs: 8 per entry for the hybrid and for our engine, on the same 152 stock-days
  and entries. The candidate (a = 0.5), the thresholds and the analysis are unchanged, and the check was run once.
  Our engine's first seed reproduced the earlier rows exactly.
* **Runs.** 632 320 hybrid runs (none crashed, 45 hit the event cap) and 474 240 extra runs of ours (none crashed).

| | Hybrid, 8 runs | Ours, 8 runs | Hybrid, 2 runs | Ours, 2 runs |
|---|---|---|---|---|
| Rank agreement ρ | 0.852 | **0.883** | 0.820 | 0.885 |
| Error in cost differences (bp) | **0.72** | 1.28 | 0.87 | 1.37 |
| Regret (bp) | **0.007** | 0.084 | 0.155 | 0.087 |

The 2-run columns are seeds 1–2 of the same files. They match section 4.

**Adoption rule:**

| Condition | Required | Result | Verdict |
|---|---|---|---|
| Cost-difference error below ours | at least 6 of 8 stocks | 7 of 8 | pass |
| Rank agreement minus ours | not below −0.02 | −0.031 (95 % interval −0.070 to +0.007; hybrid better on 2 of 8) | **fail** |
| Crashed runs | at most 1 % | 0 | pass |

**Bias by tactic, 8 runs** (simulated minus real cost, bp; negative = too cheap):

| Tactic | Hybrid | Ours |
|---|---|---|
| Cross | +0.07 | −0.07 |
| Join, 10 s | −0.41 | −1.37 |
| Join, 30 s | −0.88 | −2.25 |
| Join, 120 s | −1.13 | −2.34 |
| Static, 30 s | −0.76 | −2.12 |
| Static, 120 s | −0.87 | −2.68 |
| Behind, 30 s | −0.72 | −1.48 |
| Behind, 120 s | −0.78 | −1.79 |
| Improve, 30 s | −0.74 | −1.03 |
| Imbalance, 30 s | −0.09 | −0.58 |

The eight resting tactics average −0.79 bp for the hybrid against −1.88 bp for ours, a 58 % cut.

**Reading.**

* **More runs closed half of the ranking gap** (−0.065 at 2 runs, −0.031 at 8). Part of the 2-run deficit was noise,
  as the diagnostic suggested.
* **The rest remains.** A rough extrapolation from the 1-run and 2-run results had predicted about 0.89 for both
  engines; that was too optimistic.
  * The 95 % interval just includes zero, so a small true gap cannot be ruled out in either direction.
  * The rule is on the mean, and the mean fails.
* **The cost side held up.** The error in cost differences fell further with more runs, and the bias cut stayed near
  60 %.
* **Regret is not part of the rule.** It fell to almost zero with more runs: the hybrid's cheapest tactic was nearly
  always the real cheapest. But it was better on only 3 of 8 stocks, and the interval includes zero.
* **Limit.** This is the third look at the same development stock-days, chosen after the first two. By the rule
  written beforehand, the 16 new stocks stay unseen and no further candidate is tried on these days.

## 8. State of the work

* **Paper.** The subsection "Two hybrid engines (development only)" in the ranking section reports both designs and
  the 8-run look. The abstract, conclusion and limitations cover them (26 pages).
* **New stocks.** The 16 new stocks are extracted but unread, so they can still serve a later test.
  * For the 8-run look, the parts of the test that do not depend on the hybrid were started before the decision, so
    that a pass would not lose time:
    * the simpler simulators' runs on n65 (8 runs per entry) finished;
    * on the GPU, 6 transformer fine-tunes had started and none had finished.

    The GPU jobs were cancelled at 12:32 on 25 December. Nothing from these runs was read.
  * The pipeline fault found on 24 December (the pretrained transformer file was missing from the test folder, so
    every fine-tune failed) is fixed.
* **Outputs.**
  * First design: `runs/rank2/hyb/calib.json`, `calib_ext.json`, `dev_out/`, `dev_eval.json`.
  * Second design: `runs/rank2/hyb2/calib.json`, `dev_out/`, `dev_eval.json`.
  * 8-run look: `runs/rank2/hyb/dev8_out/`, `dev8_eval.json`, `dev8_eval.txt`.
    * Our engine's extra runs: `/var/tmp/s24124/rank2/base8/out`.
    * Scripts: `scripts/rank/hyb/dev8_eval.py`, `place8.py`, `seed_noise_diag.py`.
  * Code: `python/mscl_v2/rank/hybrid_arm.py` (setting `HYB_MODE=mocb` for the second design; the default keeps the
    first design's sampling unchanged).
  * Log: `runs/rank2/NOTES.md`.
