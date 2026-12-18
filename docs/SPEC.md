# NBA Edge: master spec

Dec 16, 2026 · @Diddy Kong

## Rules of use

This file is the single source of truth: if code and spec disagree, the code is wrong until the spec is changed here.

1. Every task and commit names a requirement ID (for example FR-05).
2. A phase is done only when all its exit checks pass.
3. Changes go in the change log first, with date and reason. Then the code changes.
4. Evaluation rules are frozen before Phase 6 results exist.
5. No real money, and no code that places bets.

For a coding assistant, export this as Markdown to `docs/SPEC.md` and tell it to read that file before every task.

## PRD: product requirements

NBA Edge tests, with a ₹500 virtual bankroll, whether a model can find mispriced NBA player props.

**User:** the project team, reviewing one report a day.

**Goals**

- Record every pick before tip-off and settle it afterwards.
- Say what to bet, what to skip, how much, and what could be lost.
- Show honestly whether the model beats the market.

**Daily output**

- Selected bets with line, odds, probability, expected value and stake.
- Rejected candidates with the reason.
- Unspent bankroll, expected return, chance of a losing day and worst case.
- Running profit or loss, closing line value and calibration.

**Scope of version 1:** pre-game player points, single bets only. Rebounds, assists and threes are added during Phase 3, once the points model works.

**Not in scope:** real money, live betting, parlays, automated bet placement, selling tips.

**Success:** “no edge found” is a valid result. Profit is a hypothesis to test, not a requirement.

## SRS: system requirements

Each requirement has a pass condition that an automated test can check.

| ID | The system shall | Passes when |
| --- | --- | --- |
| FR-01 | Save odds snapshots with book, line, both prices and UTC time | Every row has all fields; raw response is kept |
| FR-02 | Save player stats, schedule and injury status as known at the time | No feature uses data stamped after the pick |
| FR-03 | Remove the bookmaker margin | Fair over and under probabilities sum to 1 |
| FR-04 | Predict a probability distribution per player and stat | Probabilities over all outcomes sum to 1 |
| FR-05 | Calibrate on past games only | Test dates are all later than training dates |
| FR-06 | Compute expected value, including pushes | Matches hand-worked test cases |
| FR-07 | Rank candidates by expected value and uncertainty | Each shows estimate, lower bound and reason |
| FR-08 | Size stakes within the risk limits | No test case breaks a limit; zero bets is allowed |
| FR-09 | Simulate the portfolio with correlated outcomes | Same seed gives same result, at least 10,000 runs |
| FR-10 | Lock picks before tip-off | Late picks are rejected; edits are detectable |
| FR-11 | Settle win, loss, push and void | Ledger balance equals the sum of its entries |
| FR-12 | Produce a daily report and scoreboard | Contains every item in the PRD daily output |
| FR-13 | Run two comparison portfolios | Random and market-only are logged the same way |
| NFR-01 | Be reproducible | Each pick stores code, model and config versions |
| NFR-02 | Protect secrets | API keys are never in the repository |
| NFR-03 | Fail safely | Missing or stale data means no bet, with a logged reason |
| NFR-04 | Respect data limits | Request use stays within the plan’s quota |

## TRD: technical design

Version 1 is a Python batch pipeline with a local database and no web app.

**Stack:** Python 3.11, SQLite, pandas, scikit-learn, LightGBM, pytest, a GitHub repository and a scheduler.

**Data flow**

1. Ingest odds, stats, schedule and injuries.
2. Build features as of the pick time.
3. Predict, calibrate and blend with the market.
4. Select, size and simulate.
5. Lock, then capture closing odds, settle and report.

**Sources (access to be confirmed in Phase 0)**

- Odds: [The Odds API](https://the-odds-api.com/sports-odds-data/nba-odds.html), US books (`us` region) for pick-time player props snapshots.
- Closing lines: [OddsPapi](https://oddspapi.io/) free historical odds (DraftKings, FanDuel, Pinnacle), last active price before the actual tip-off.
- Stats: `nba_api`, an unofficial library.
- Injuries: the official NBA injury report.

**Tables:** `games`, `players`, `player_games`, `injuries`, `odds_snapshots`, `predictions`, `picks`, `ledger`, plus `model_only_picks` and `model_only_ledger` for FR-15. `picks` and `ledger` are append-only; each pick is hash-chained and pushed to GitHub before tip-off.

**Modelling**

- Predict minutes first, then points per minute, giving a count distribution.
- Baselines to beat: the player’s recent average and the fair market probability.
- Final probability = market + weight × (model − market). The starting weight is 0.25, then fitted on past data only.
- Measure with log loss, Brier score and calibration plots.

**Portfolio rules (starting values)**

| Rule | Value |
| --- | --- |
| Minimum expected value | 3%, and still above 0 at the cautious probability |
| Stake | Quarter-Kelly |
| Maximum per bet | 3% of bankroll |
| Maximum per game | 6% of bankroll |
| Maximum per day | 15% of bankroll |
| One player | One bet per day |
| Stop and review | Bankroll 30% below its peak |

**Main line:** for each book and player, the line whose Over and Under prices are closest to each other.

**Settlement (FR-11):** a bet is void (stake returned) if the player played 0 minutes or has no box-score row. A whole-number line that lands exactly is a push (stake returned).

**Comparison portfolios (FR-13):** each starts with its own ₹500 virtual bankroll.

- Market-only: best price across books at the consensus main line, against the consensus fair probability (median of the books' de-margined prices). Same minimum expected value and stake rules as the model.
- Random: 5 random eligible picks (random game, player and side) per game day at a flat 1% of the starting bankroll (₹5). Once the model exists, it copies the model's daily count and stake sizes instead.

**Correlation:** simulate each game with shared pace, blowout and teammate-minutes effects, estimated from past games.

**Closing line value:** taken decimal odds × fair closing probability − 1, at the same line. If the line moved, record the move and report those bets separately.

**Timing:** store UTC and show IST. Group picks by US game date, since games usually fall in the early morning in India.

## Implementation plan

Seven phases, in order. Daily paper simulation starts in Phase 2, before the model exists.

### Phase 0: Setup and access (NFR-02, NFR-04)

- [ ] Create the repository, test runner and config file
- [ ] Get an odds API key and store it as a secret
- [ ] Test each data source and count quota used per game day

**Exit:** one real game’s odds and stats saved, and the daily quota fits the plan.

### Phase 1: Data logger (FR-01, FR-02)

- [ ] Create the database tables
- [ ] Save odds, injuries and results on a schedule
- [ ] Match player names across sources

**Exit:** 7 straight game days logged, with every gap explained.

### Phase 2: Market baseline and paper ledger (FR-03, FR-06, FR-10 to FR-13)

- [ ] Remove margins and compare prices across books
- [ ] Lock picks, settle them and keep the ledger
- [ ] Produce the daily report with both comparison portfolios

**Exit:** 3 game days settle with no manual fixes.

### Phase 3: Player model (FR-04, FR-05, NFR-01)

- [ ] Build past-only features
- [ ] Train minutes and points models
- [ ] Test season by season, then calibrate

**Exit:** beats the recent-average baseline on unseen games, and the calibration plot is reviewed. Market comparison is reported too.

### Phase 4: Portfolio and risk (FR-07 to FR-09, NFR-03)

- [ ] Rank candidates and apply stake limits
- [ ] Simulate correlated outcomes
- [ ] Report expected return, loss chance, bad-case and worst-case loss

**Exit:** all limit tests pass, including a no-bet day.

### Phase 5: Backtest (FR-05, FR-11)

- [ ] Decide whether to buy historical props (available from May 2023)
- [ ] Replay past days through the same code
- [ ] Include voids, pushes and prices actually on offer

**Exit:** report with confidence intervals. Without paid data, mark this phase skipped, not passed.

### Phase 6: Forward paper trial (FR-12, FR-13)

- [ ] Freeze the model, rules and success tests
- [ ] Run daily to the end of the 2026–27 regular season
- [ ] Review monthly without changing frozen rules

**Continue if** all three hold after at least 500 bets:

- The 95% lower bound of average closing line value is above 0, resampling by game day.
- The blended model’s log loss is no worse than the market’s.
- It does better than both comparison portfolios.

**Profit is shown only if** the 95% lower bound of return is above 0. At a true 3% return this needs roughly 6,000 bets, so one season may not settle it.

## Daily picks board

The board gives a prediction for every player with a line, even when the main portfolio bets nothing.

| ID | The system shall | Passes when |
| --- | --- | --- |
| FR-14 | Show each player’s predicted stat, over/under chance and lean, from the model alone | Every line with enough data appears |
| FR-15 | Keep a separate model-only ledger: the 5 biggest model-to-market gaps each day, flat ₹10, own ₹500 bankroll | Never mixed with the main ledger |
| FR-16 | Each day, recommend picks with a confidence level and a short reason: the most likely points milestones (the model's distribution anchored to the bookmakers' line), the leans on the bookmakers' own lines, and one pick of the day | Stated confidence matches how often such picks came true on past games, and every pick shows its reasons |
| FR-17 | Show the picks, boards, track record and ledgers in a local app with filters, search, expandable reasons and saved picks | Runs on the owner's computer and as a public website rebuilt by each cloud run (18 Dec 2026), read-only on the data, and every number matches its source file or table |
| FR-18 | Test fixed ways of splitting a daily budget over the FR-16 picks and of combining them into parlays, at the bookmakers' real milestone prices, by the frozen rules in `docs/FR18_EVAL.md`; run the chosen way as its own virtual ₹500 ledger only if it passes | The result on the held-out period is reported once with its 95% interval, profit is claimed only if the whole interval is above 0, and the ledger never mixes with the others |
| FR-19 | Add rebounds, assists and threes picks (same three modes, fair odds and reasons as FR-16) | Each stat's model beats the recent-average baseline on unseen games, and its stated chances match how often such picks came true on past lines, before it is shown |

**Trends to test as model inputs:** recent minutes and form, opponent defence, pace, home or away, rest and back-to-backs, absent teammates and blowout risk. An input stays only if it improves predictions on later, unseen games.

Build FR-14 with the Phase 3 model and FR-15 straight after it.

**FR-16 probabilities:** the bookmakers' line is the most accurate single number found (Phase 3 market comparison), so every FR-16 confidence starts from it: the model's points distribution is shifted until its chance of going over the line equals the market's fair chance, and milestone chances (10+, 15+, 20+ points ...) are read from the shifted distribution. Leans on the bookmakers' lines use the market's fair chance and are labelled as near coin flips. Picks come in three modes, each player's pick being the highest mark (10+ points or more) he reaches with the mode's chance: safe 85% and up, balanced 60-85%, bold 40-60%. Each pick shows its fair odds (1 / chance) and the tested hit rate of its mode. FR-16 picks are predictions to follow, not bets, and never enter a ledger. **Early picks:** the evening before (IST), about 9 hours before a date's first tip-off, each game with lines gets early picks from that evening's odds (OddsPapi free live odds, DraftKings, FanDuel and Pinnacle) and the injury news known then, by the same rules. They are labelled early and replaced by the final picks when pick-time odds arrive 60-90 minutes before tip-off. Early odds are never used for a bet.

**FR-15 timing:** games tip off at different times, so FR-15 picks are taken game by game. When a game's pick-time odds arrive, its biggest model-to-market gaps are taken, at most 2 per game, until the day's 5 bets are used. Earlier games therefore have priority; the report says so. FR-15 picks and ledger use their own tables.

## Open decisions and change log

**Open decisions**

- [x] Paid odds data or free tier only? **Free only** (owner, 17 Dec 2026). Phase 5 is likely skipped, and rebounds, assists and threes are checked after games against free historical odds, not bet at pick time.
- [x] Where does the daily job run: GitHub Actions or your own computer? **Owner's computer** (17 Dec 2026).
- [ ] Accept the starting risk limits and the 500-bet review point?

**Change log**

| Date | Change | Reason |
| --- | --- | --- |
| 16 Dec 2026 | First version | Project start |
| 17 Dec 2026 | Odds source: US books only from The Odds API at pick time; closing lines from OddsPapi free historical odds (was: US and AU books) | Free quota: US+AU pick and closing snapshots need about 860–960 of 500 monthly credits; plan A uses about 240. Owner approved plan A (SPEC_ISSUES I1) on 17 Dec 2026 |
| 17 Dec 2026 | Added main-line, settlement (void) and comparison-portfolio rules | Were undefined (SPEC_ISSUES I6, I10, I16, I17); owner chose the recommended options on 17 Dec 2026. Real data: 3 late scratches had odds but no box-score row; best-price line shopping never reached +3% EV |
| 17 Dec 2026 | Added FR-14, FR-15 and trend inputs; more stat types in Phase 3 | More daily predictions |
| 17 Dec 2026 | Free data only; FR-15 picks taken game by game (earlier games first), own tables; open decisions updated | Owner chose free only and asked for the recommended FR-15 option. Taking all 5 at once would need about 450 of 500 monthly credits and stale odds for later games (NFR-03) |
| 17 Dec 2026 | FR-15: at most 2 bets per game (was: no per-game limit) | On the first live day (US 16 Dec) the earliest game took all 5 bets, so one game decided the day and the bets were correlated. Owner approved 17 Dec 2026; applies from US 17 Dec games |
| 17 Dec 2026 | Added FR-16 daily recommended picks with confidence and reasons | Owner asked for daily picks with a confidence level, a most likely pick and an explanation. The market comparison showed the model alone is less accurate than the market, so confidences are anchored to the market line; on 2026-27 lines, anchored milestone chances matched outcomes (85% said, 84% happened) |
| 17 Dec 2026 | Added FR-17 local app | Owner asked for a user interface with proper UI/UX that displays the information and allows interaction. Local only and read-only, so it adds no cost, account or outside service |
| 17 Dec 2026 | FR-16: safe, balanced and bold modes with fair odds; marks at every whole point (was: one list at 75%+, 5-point marks) | Owner saw that 90% picks are about 1.10 odds and asked to see all three modes. Tested on 2026-27 lines: safe stated 86.4% came true 88.6%, balanced 62.8% / 63.0%, bold 42.7% / 40.4% (bold slightly optimistic, shown in the app) |
| 17 Dec 2026 | FR-16: early picks the evening before, updated before tip-off | Owner needs the suggested picks the day before, not only 60-90 minutes before tip-off (05:30-08:30 IST). Probe of 17 Dec: OddsPapi's free live odds had player points lines for that night's games at 16:46 UTC (none yet 31 h ahead); one odds-by-tournaments request per bookmaker covers every game, about 3-6 of the 250 monthly requests a day. OddsPapi history is refused for games not yet started on the free plan (HTTP 403) |
| 18 Dec 2026 | Runs in GitHub Actions; app also published as a public website (GitHub Pages); keys also in encrypted Actions secrets (was: owner's Windows computer, keys only in .env) | The laptop was shut down on 18 Dec before tip-off, so no final picks or ledger bets were made. Owner chose GitHub Actions and a public website so the product works without the laptop. Raw responses and the database are stored encrypted, not public; the website shows only derived picks and results |
| 18 Dec 2026 | Planned: FR-18 split-strategy ledger at real milestone prices; FR-19 rebounds, assists and threes | Owner asked for the best way to split and combine picks, and for the other stat types. Free data has real milestone prices (DraftKings, FanDuel 'T+ points' ladders) and rebounds, assists, threes and combo lines from 3 books. Evaluation rules for FR-18 are written and frozen before any result is seen |
| 19 Dec 2026 | Added FR-18 (split and combination test, rules frozen in `docs/FR18_EVAL.md` before any result) and FR-19 (rebounds, assists, threes); FR-17 text updated for the public website | Owner approved the proposal of 18 Dec 2026 on 19 Dec ('move to the next step'). Free historical odds have DraftKings and FanDuel points ladders with pre-tip timestamps and do not count against the 250 monthly requests (probe 18 Dec 2026) |
