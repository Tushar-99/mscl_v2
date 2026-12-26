# Passive-fill bias: fix and confirmation. Protocol (addendum to the ranking study)

Status: written 22 Dec 2026, after the sealed ranking result and the development work of §2–3, and frozen before
any confirmation run of §4. SHA-256 of this file and of the code it names: `runs/rank/FIX_FROZEN.sha256`. Anything
added after the freeze goes to `runs/rank/NOTES_AFTER_FREEZE.md` (section "Fix") with its time. Everything in the
original protocol (`reports/ranking_protocol.md`) not changed here stays as written.

## 1. Problem

On the 24 sealed stocks every simulator made resting tactics too cheap relative to crossing at once, by 1–2 bp
(ranking study, S2). The question here: does a change to the background order-flow model, estimated without any
fill or ranking data, reduce this bias on stocks it was not chosen on, without making the tactic ranking worse?
Rule kept from the earlier work: no parameter is fitted to fills (no fill-specific parameters).

## 2. Diagnosis (development stocks AMD, INTC, MSFT, NVDA only)

* **Where the bias sits** (`scripts/rank/diag_passive.py`, development Part A pilot). For `join_30` the real chance
  of a passive fill is 0.87 against 0.95 in ours, and a passive fill costs 0.53 bp in the real market against 0.03 bp
  in ours (the real price moves away more often before the fill). For `static_30` the cost when the order has to
  cross at its deadline is 4.84 bp real against 3.67 bp in ours.
* **Queue race** (`python -m mscl_v2.rank.diag race`, 60 s after each entry, no strategy). Volume traded at the best
  before it moves, as a share of the queue at entry: real 0.55, ours 0.78, Hawkes QR 0.85, QR 1.15, Poisson 2.44.
* **Price paths** (same runs). RMS mid move at 60 s: real 9.66 bp, ours 6.6 bp. Variance ratio at 1 s / 5 s: real
  0.99 / 0.99, ours 0.60 / 0.81. Size of the first mid move and its value 30 s later: real 1.56 → 1.63 bp (moves
  persist), ours 1.25 → 1.02 bp (moves partly revert). The Hawkes and queue-reactive baselines are worse on all three.
* **Not the cause.** Best-price flicker (share of best-price changes undone within 1 s) is close to real (new level
  0.78 against 0.71); the agent layer leaves trade-sign persistence where it was (lag-10 autocorrelation 0.012–0.031
  with agents against 0.021–0.064 real).

Conclusion: in the simulator the short-term mid is too calm and mean-reverting, so a resting order is filled by a
price that comes back, where in the real market the price more often moves on and the order has to chase or cross.

## 3. Candidates and selection (development stocks only)

Each candidate is the paper model's leave-one-day-out fit plus existing components estimated from the same training
days (`scripts/rank/variants.py`, `scripts/rank/slowfit.py`); none uses fills or rankings:

* `f` follow covariate (add and market-order rates depend on whether they follow the last mid move);
* `r` refill of gaps opened by a trade or cancellation, on every stock-era (the paper model uses it on one-tick
  stocks of 2019–21 only);
* `bh` level-formation burst with hits at a new best level;
* `frbh` all three;
* `s` slow memory: Hawkes decay grid extended from 1 s to 100 s (0.1 and 0.01 per second), refitted by maximum
  likelihood; held-out arrival log-likelihood +0.0023 per event, better on 67 of 75 days;
* `s_r` slow memory plus refill.

Screens, all on the development days: book realism J (the Stage 7 closed-loop screen, 13 book moments, full days, 2
seeds; `scripts/rank/jscreen.py`), price paths (§2), and Part A with the frozen tactics on the stock-days all
candidates completed (66 stock-days, 3 432 entries; NVDA 2025–26 partly missing). Gap error = bias of `cross` minus
the mean bias of the nine resting tactics (bp; 0 = right trade-off between crossing and resting).

| Model | J (paper model 3.125) | VR 1 s | First move → +30 s (bp) | ρ | PDE (bp) | Gap error (bp) |
|---|---|---|---|---|---|---|
| paper model | 3.125 | 0.60 | 1.25 → 1.02 | 0.60 | 0.52 | +0.75 |
| `f` | 3.087 | 0.61 | 1.25 → 1.02 | – | – | – |
| `r` | 2.968 | 0.64 | 1.35 → 1.10 | 0.59 | 0.41 | +0.57 |
| `bh` | 3.946 | 0.75 | 1.34 → 1.21 | 0.58 | 0.48 | +0.70 |
| `frbh` | 3.904 | 0.80 | 1.44 → 1.20 | 0.53 | 0.39 | +0.52 |
| `s` | 3.127 | 0.53 | 1.19 → 0.99 | 0.65 | 0.46 | +0.62 |
| `s_r` | **2.945** | 0.61 | 1.25 → 1.06 | 0.61 | **0.37** | **+0.50** |
| real | – | 0.99 | 1.56 → 1.63 | – | – | 0 |

(Gap error here is the per-stock mean used in §4, computed by `scripts/rank/fixtest.py`; `f` was not run in Part A
because it left the price paths unchanged.)

**Selection rule** (set while these development runs were in progress, applied to development data only): among the
candidates whose J is not above the paper model's, the lowest development PDE; the gap error must also be lower than
the paper model's. `bh` and `frbh` are out on J (the levels become too sticky, as in Stage 7); `s` is level with the
paper model on J (3.127) and its prices are calmer; `r` and `s_r` pass, and `s_r` has the lower PDE (0.37
against 0.41 bp; lower on 3 of 4 stocks, level on MSFT).

**Selected: `s_r` (slow memory plus refill everywhere), arm name `ours_sr`, params `m3qdrktv_s_r`.** On the
development data it removes a third of the gap error (0.75 → 0.50 bp, lower on 4 of 4 stocks) and lowers PDE on
4 of 4 stocks (0.52 → 0.37 bp), with ρ unchanged (0.60 → 0.61) and a higher regret (0.62 → 0.73). Its price paths
are no closer to real than the paper model's (variance ratio at 1 s 0.61, moves still revert), so whatever it gains
does not come from fixing the calm, mean-reverting mid. It is a partial fix: the development data already say it
will not remove the bias.

Recipe of `s_r` per stock-day (as for the development stocks): `slowfit.py SYM` (per stock-era an EM fit of the
excitation and arrival baseline on all days of the era, used only as the starting point; then, per held-out day,
200 EM iterations on the other days from that fold's M2 fit; the paper model's recipe, `m1_screen.prep23`, differs
only in the grid), then `variants.py build m3qdrktv_s r` (refill estimated from the training days).

## 4. Confirmation

* **Stocks.** The 20 Nasdaq instruments of the ingest never used to build or choose the simulator's model
  (AAPL, ADBE, AMZN, AVGO, CMCSA, COST, CSCO, EA, FB/META, GOOG, MU, NFLX, PEP, PFE, PYPL, QCOM, SBUX, T, TSLA, VZ;
  `FB` in era A, `META` in era C), both eras, the 19 days of the original study: 380 stock-days, 39 stock-eras.
  Their book statistics, likelihoods and book moments were read once before, by the 10 Dec 2026 confirmation study;
  no execution tactic, fill test or ranking has been run on them, and nothing in §2–3 used them.
* **Models.** Frozen leave-one-day-out fits of each day (ours `m3qdrktv`, Hawkes QR `m3qr`, QR `m1`, Poisson `m0`)
  and the selected `m3qdrktv_s_r`, built by the recipe of §3 (`slowfit.py`, then `variants.py build m3qdrktv_s r`).
  The fits run after this freeze with the frozen code; the SHA-256 of the 380 parameter files is written to
  `runs/rank/FIX_PARAMS.sha256` before the first confirmation run.
* **Runs.** As the original protocol §4 (104 entries per stock-day, the same entry generator, seeds 1–4, common
  random numbers, `nokids`, 100 shares, both sides), arms `real, ours, ours_sr, hqr, qr, pois`
  (`python -m mscl_v2.rank.diag place`, `RANK_EXTRA=ours_sr=m3qdrktv_s_r`, `scripts/rank/diag_job.sh`). Output
  `res/placeA_ooi` in `/wd/users/s24124/mscl_v2_fix`.
* **Primary** (`python scripts/rank/fixtest.py RUN_DIR OUT ours_sr`; unit = stock-era, stock = mean of its units,
  20 stocks):
  * **F1 gap error.** Per stock |g(ours)| − |g(ours_sr)| > 0, g = bias(`cross`) − mean bias of the nine resting
    tactics, bias = mean over entries of c_arm − c_real (bp).
  * **F2 pairwise error.** Per stock PDE(ours) − PDE(ours_sr) > 0.
  * Each: one-sided Wilcoxon signed-rank over stocks, Holm over {F1, F2} at 0.05, and the 95 % percentile bootstrap
    CI (2 000 resamples, seed 0) of the mean difference above 0. **The fix is confirmed if F1 and F2 both pass.**
    Reported with the share of the gap removed, 1 − mean g(ours_sr) / mean g(ours); "the bias is removed" is said
    only if the CI of mean g(ours_sr) contains 0.
* **Secondary, stated now, descriptive unless a rule is given.**
  * The original rule P1–P4 (`analyze.rule`) for ours and, separately, for `ours_sr` in place of ours, against
    Hawkes QR, QR and Poisson on these 20 stocks (a replication of the original study on new stocks).
  * ρ, regret and decisive pairs, `ours_sr` against ours (per-stock differences, CI and Wilcoxon, no rule).
  * Per-tactic bias, tick class, spread state, entry-level correlation and the split-half comparison with real
    data of other days, as in the original §7.
  * Book realism on the new stocks: J of ours and `ours_sr` on the 380 stock-days (`jscreen.py` with
    `RANK_SYMS` set to these stocks, `JS_SET=_ooi`), reported per stock-era and as a mean; read as a check that
    the fix does not make the book less realistic, no rule.
* **Before/after on the earlier test stocks** (not confirmatory: their tactic costs were analysed in the sealed
  ranking test). The 24 sealed stocks and BKNG, 475 stock-days, arm `ours_sr` only, built by the same recipe
  (`/wd/users/s24124/mscl_v2_fixseal`, data linked read-only to the seal tree), pooled with the stored sealed runs
  (`scripts/rank/merge_runs.py`; same entries and random keys), analysed with the same script, BKNG apart.

Each analysis is run once; a partial pass is reported as such.

## 5. Known limits

The fix is chosen from existing model components, not designed for the bias; the development data already show it
removes only part of it. A fill-calibrated correction (fitting the passive-fill rate or the post-fill price move to
real fills) would likely remove more but breaks the no-fill-parameter rule and is a decision for the user. All limits
of the original protocol (one lot, L1, one latency profile, Nasdaq, no fees) apply.
