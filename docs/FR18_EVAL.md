# FR-18 evaluation rules: splitting and combining the daily picks at real prices

Written and frozen 19 Dec 2026, before any FR-18 result was computed. Any change after results exist is
recorded in a change-log row in `docs/SPEC.md` with its reason, and both the old and new results are reported.

## Question

Can any fixed way of splitting a daily budget across the FR-16 picks, or combining them into parlays, make a
profit at the prices the bookmakers really offered? Virtual money only.

## Data

- **Games:** every game in `data/backtest/lines.csv.gz` with pick-time lines (`when = pick`, 60 minutes before
  tip-off, at least 2 books), US dates 13 Jan 2026 to 14 Dec 2026: 506 games, 74 game days. Points only.
- **Chances:** exactly as FR-16 states them live. For each player line, the walk-forward v3 model of that season
  (`board.load_model(season)`) gives the points distribution, `picks.milestones` anchors it to the market's fair
  Over chance at the consensus line, and each mark's chance is read from the anchored distribution.
- **Prices:** OddsPapi free historical odds, market type `players-points` (period `result`, the "T+ points"
  ladder), books DraftKings and FanDuel. For each player and mark, the last price created before tip-off minus
  60 minutes that is marked active. Where both books price a mark, the higher price is used (best price, as a
  bettor could). Raw answers are saved under `data/backtest/ladder/`.
- **Results:** points scored, from the box scores in `lines.csv.gz`. A player who did not play is void: stake
  returned, the bet counts as neither won nor lost. A parlay with a void leg is settled on its other legs.

## The picks offered each day

- A mark can be picked only if it has a price (the bettable marks) and is 10 points or more.
- Per player and mode, the pick is `picks.select` applied to the bettable marks only: the highest bettable mark
  whose chance lies in the mode's band (safe 85% and up, balanced 60-85%, bold 40-60%).
- Players listed Out or Doubtful are not in the past data, so no injury filter is applied.
- Each mode's daily list is ranked by stated chance, highest first (ties: higher mark first), with at most 2
  picks per game, as in the app (`picks.candidates`). The pick of the day is the first safe pick.
- Value = chance x price - 1 (expected return per rupee at the stated chance).

## Money

- Virtual bankroll ₹500. Daily budget ₹50, fixed (not compounding), so every day weighs the same.
- A day without any qualifying bet keeps its budget unspent. Stakes are rounded to whole rupees, at least ₹1.

## Strategies, fixed in advance

| # | Strategy | Bets each day |
| --- | --- | --- |
| S1 | Safe flat | The top 5 safe picks, ₹10 each |
| S2 | Balanced flat | The top 5 balanced picks, ₹10 each |
| S3 | Bold flat | The top 5 bold picks, ₹10 each |
| S4 | Pick of the day | The pick of the day, ₹50 |
| S5 | Fixed split | ₹25 over the top safe picks, ₹15 over the top balanced picks, ₹10 over the top bold picks, each share split equally over up to 3 picks of that mode |
| S6 | Value flat | Every pick in any mode with value of 3% or more, ₹50 split equally (at most 10, highest value first) |
| S7 | Value sized | The same picks as S6, each staked a quarter of the Kelly fraction of ₹500 (value / (price - 1) / 4 x 500), capped at ₹15 a bet; if the day's total exceeds ₹50 all stakes are scaled down to fit |
| S8 | Safe doubles | The top 4 safe picks from different games paired 1-2 and 3-4 into 2-leg parlays, ₹25 each |
| S9 | Safe trebles | The top 3 safe picks from different games in one 3-leg parlay, ₹50 |

A parlay's price is the product of its legs' prices; it wins only if every played leg wins.

## Train, choose, then test once

- **Train period:** US dates 13 Jan 2026 to 15 Nov 2026. **Test period:** 16 Nov 2026 to 14 Dec 2026.
- On the train period all 9 strategies are run and ranked by ROI (profit / staked). The single best one is the
  chosen strategy. Nothing is tuned: the bands, budget, sizes and thresholds above are fixed.
- The chosen strategy is run once on the test period. All 9 test results are also reported, but only the chosen
  one counts.
- **Uncertainty:** 95% interval of ROI by bootstrap over game days (10,000 resamples, seed 18).
- **It makes a profit** only if the lower end of the chosen strategy's test interval is above 0. Otherwise the
  result is "no proven profit", whatever the point estimate.
- Also reported per strategy and period: bets, staked, profit, ROI, hit rate, stated chance vs actual, mean
  price, worst day, biggest drawdown from the ₹500 start, share of 30-day windows that ended up.
- Book margin on the ladders is reported where both an Over and an Under mark exist; otherwise noted as unknown.

## Then

If the chosen strategy passes, it runs daily as its own virtual ₹500 ledger at real ladder prices (FR-18 live),
and the test result is checked again after 30 game days. If it fails, no strategy is presented as profitable;
the app shows the results table so the owner can see why.
