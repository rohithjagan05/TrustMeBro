# Phase 3 evaluation rules (FR-04, FR-05)

Written on 17 Dec 2026, **before** any model result existed. These rules are not changed after results are seen. Any change needs the owner's approval and a dated note below.

## What is predicted

For each player-game in which the player plays (minutes > 0), the model gives a probability for every points total from 0 to 80. These probabilities sum to 1 (FR-04).

Games the player misses are left out. A bet on a player who doesn't play is void, so his chance of playing does not change a bet's result.

## Baseline to beat

**Recent average:** a negative binomial distribution whose mean is the player's average points over his last 10 games played. Its dispersion is fitted on the same training seasons as the model.

## Data split (FR-05)

Walk-forward by season. For each test season S in 2023-24, 2024-25, 2025-26 and 2026-27 (to date):
- train on every season before S;
- test on S.

All test dates are later than all training dates.
- Calibration settings (the dispersion) are fitted on the last training season only, with the rest of the model trained on the seasons before it.
- A test row needs at least 5 earlier games played by that player in the data, for the model and the baseline alike.

## Pass rule: "beats the recent-average baseline on unseen games"

**Primary metric:** mean negative log-likelihood (NLL) of the actual points under each distribution. Lower is better.

**Pass:** the model's NLL is lower than the baseline's in the pooled test set, and the 95% confidence interval of the difference (baseline − model) is above 0.
- The interval comes from a bootstrap of 2,000 resamples by game date.
- The model must also not be worse in any single test season.

**Also reported, not part of the pass rule:**
- mean absolute error of the predicted mean;
- log loss and Brier score for Over/Under at a reference line (the baseline mean rounded down, plus 0.5).

## Calibration (for owner review)

- Reliability plot of predicted Over probability at the reference line against the actual Over rate, in 10 bins.
- PIT histogram for the full distribution.

## Market comparison (reported, not a pass rule)

On logged game days that have closing lines and box scores, compare at the closing line:
- the model's Over probability;
- the de-margined closing probability (median across closing books);
- a 0.25 blend, the spec's starting weight.

Each gets log loss and Brier score against the outcome. The number of player-lines is stated. With few game days, this is evidence, not a verdict.

## Market comparison on past games (added 17 Dec 2026, before any result)

The logged game days are too few for a verdict, so the comparison above is also run on past games with free OddsPapi history. This is still reported, not a pass rule, but these are the rules for reading it.

**Games:** every NBA regular-season and NBA Cup game from 1 Jan 2026 (start of OddsPapi history) to the last settled game, where OddsPapi has a finished fixture that matches the teams and a tip-off within 3 hours. Unmatched games are counted and listed, not dropped silently.

**Lines:** DraftKings, FanDuel and Pinnacle, full-game player points, both sides active.
- Each book's main line = its line with prices closest to even. Consensus line = the main line most books share; ties go to the line nearer even.
- Market probability = median of the de-margined (multiplicative) Over probabilities of the books at the consensus line. At least 2 books are needed (only 3 books are available from this source; the portfolio rule's 3-book minimum still applies to real picks).
- Two time points: **pick time** (last prices before tip-off minus 60 minutes, as our picks would see them) and **closing** (last prices before the actual tip-off). Pick time is primary.
- A line that is a whole number and lands exactly is a push and is left out of log loss and Brier.
- Players who do not play (no minutes, or no box-score row) are left out, as the bets would be void.

**Model:** v3 exactly as committed in 48d5ba8, no refitting or tuning. Each game is predicted by the walk-forward model for its season (2025-26 games: trained before 2025-26; 2026-27 games: trained before 2026-27), using only games before that date. Rows where the model has fewer than 5 earlier games for the player are left out and counted.

**Compared:** at the same lines, the market probability, the model probability, and the blend market + w x (model - market).
- w = 0.25 (spec start) is reported on all games.
- The best w on a grid 0, 0.05, ..., 1 is found on 1 Jan to 30 Jun 2026 only, then checked once on 2026-27 games. The 2026-27 number is the honest one.

**Reading the result:**
- *The model adds information* if, on 2026-27 games, the blend with the 1 Jan to 30 Jun w has lower log loss than the market and the 95% bootstrap interval (2,000 resamples by game date) of (market - blend) is above 0. If the chosen w is 0, the answer is no.
- *Paper betting check* (also reported, not a pass rule): flat 1-unit bets wherever the blend gives at least 3% EV at the best of the books' prices on that line. Reported: number of bets, ROI with a 95% bootstrap interval by game date, and closing-line value (pick-time price against the closing market probability). An ROI interval that includes 0 is not evidence of an edge.
- Both seasons are also reported separately, and nothing is re-run after the results are seen except to fix a bug, which is recorded below with its effect.

## Change log

| Date | Change | Approved by |
| --- | --- | --- |
| 17 Dec 2026 | First version | - |
| 17 Dec 2026 | Record only, rules unchanged: model v1 was run once on the test seasons. It passed the NLL rule but was overconfident on high Over probabilities. Calibration fixes are developed on 2022-23 only (fit to 2020-21, calibrate on 2021-22), and the test seasons are run once more for the final version. | - |
| 17 Dec 2026 | Added the past-games market comparison rules, before any market comparison result. | Owner ("if you approve, I approve and you can move forward") |
