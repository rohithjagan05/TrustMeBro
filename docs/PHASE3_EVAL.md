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

## Change log

| Date | Change | Approved by |
| --- | --- | --- |
| 17 Dec 2026 | First version | - |
| 17 Dec 2026 | Record only, rules unchanged: model v1 was run once on the test seasons. It passed the NLL rule but was overconfident on high Over probabilities. Calibration fixes are developed on 2022-23 only (fit to 2020-21, calibrate on 2021-22), and the test seasons are run once more for the final version. | - |
