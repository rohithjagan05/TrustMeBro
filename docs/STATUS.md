# NBA Edge: status

Last updated: 18 Dec 2026

Status values: `todo`, `doing`, `waiting` (needs real game days or an owner decision), `passed` (evidence recorded below), `skipped` (allowed only where the spec says so).

## Current position

- **Phase:** 3 started (owner OK 17 Dec 2026), paused for the 17 Dec spec update (FR-14, FR-15, trend inputs, more stat types). Phases 1 and 2 exit checks: waiting on real game days.
- **Cloud (D2):** live since 18 Dec 2026 14:27 IST. First GitHub Actions run green, site https://rohithjagan05.github.io/TrustMeBro/ serving data, encrypted state saved in release `state`. Laptop tasks 'NBA Edge pick' and 'NBA Edge settle' disabled at cut-over (laptop data is now an older copy). Still to do: delete remote branch `probe-cloud`.
- **FR-18:** run once on 19 Dec 2026 (rules frozen 1ae319d, code 3c9b097): no proven profit; no FR-18 live ledger. **FR-19:** approved 19 Dec 2026, todo. Probe `probes/probe_oddspapi_ladder_history.py`: free historical-odds returns DraftKings and FanDuel points ladders with pre-tip timestamps (game 0022601230: DK 15 players, 145 marks; FD 15 players, 83 marks); request count unchanged (32 before and after).
- **Blocked on:** nothing. Owner approved the Phase 3 plan on 17 Dec 2026 (trend testing, FR-14, FR-15 game by game, free data only).

## Owner decisions

| # | Decision | Status | Answer |
| --- | --- | --- | --- |
| D1 | Paid odds data or free tier only? | decided 17 Dec 2026 | Free only. No paid data; other stats checked after games only. |
| D2 | Where the daily job runs | decided 18 Dec 2026 | GitHub Actions (free, public repo), so it runs with the laptop off; app published on GitHub Pages. Keys in encrypted Actions secrets, added by the owner. Was: owner's computer (17 Dec). |
| D3 | Accept the starting risk limits and the 500-bet review point? | open | |
| D4 | Spec issues I1–I18 in `docs/SPEC_ISSUES.md` | partly decided | I1: plan A approved 17 Dec 2026 (spec change-log row added). I4: picks 60–90 min before tip-off, with fallbacks (owner, 17 Dec 2026). Others open. |

## Phase 0: Setup and access (NFR-02, NFR-04)

| Task | Status | Evidence |
| --- | --- | --- |
| Create the repository, test runner and config file | passed | Local git repo; `.venv` on Python 3.11.9; `config.toml`, `pyproject.toml`, pinned `requirements.txt`; `pytest`: 5 passed on 17 Dec 2026 (NFR-02 secret tests incl. `.env` gitignored, URL key redaction) |
| Get an odds API key and store it as a secret | passed | Owner added `ODDS_API_KEY` and `ODDSPAPI_KEY` to `.env` on 17 Dec 2026; `git check-ignore` confirms `.env` is ignored; NFR-02 tests pass with real keys present (5 passed). |
| Test each data source and count quota used per game day | passed | `nba_api`: box scores for 0022600366 and 0022600365 saved; 16 Dec games not listed ~14 h after tip-off (lag). Injury report: `Injury-Report_2026-12-16_02_00PM.pdf` parsed, every 15 min; this season's old PDFs download, last season's return 403. The Odds API (real headers, `data/quota_log.csv`): `/events` cost 0; `player_points` event odds cost 1 per region (`us`: 6 books; `au`: 6 books incl. Sportsbet). OddsPapi: `request_count` 5 of 250 after tournaments, bookmakers, fixtures, markets, players; historical-odds and account calls were not counted. Per game day: Odds API about 7–8 credits per region (pick snapshot), OddsPapi about 1–2 requests. |
| Extra: test whether OddsPapi's free tier returns past NBA player points odds, with timestamps and bookmaker names; show a real sample | passed | Lakers vs Pelicans (fixture `id1100013273719906`, tip 2026-12-15 03:10:39 UTC): DraftKings 45 and FanDuel 51 player-points markets, Pinnacle 9; every price has `createdAt`; book slugs map to names via `/v4/bookmakers`; player IDs map to names via `/v4/players` (all resolved). 14 players have main lines from both DraftKings and FanDuel (28 closing lines, margins about 6%); reproduce with `probes/sample_oddspapi_closing.py`. Caveats: in-game prices follow tip-off and must be cut at actual tip; FanDuel lists over-only alternate ladders; max 3 books per call; coverage of older games untested. |

| Exit check | Status | Evidence |
| --- | --- | --- |
| One real game's odds and stats saved | passed | Game 0022600365 (NOP @ LAL, 14 Dec US date): OddsPapi pre-tip player points odds and nba_api box score both saved under `data/raw/`. Also a live Odds API snapshot for WAS @ BOS (17 Dec UTC), `us` and `au`. |
| Daily quota fits the plan | passed | Plan A approved 17 Dec 2026: `us` pick-time snapshots at a measured 1 credit per game (about 215–240 of 500 credits a month at 1,230 games per season) plus OddsPapi closing lines (historical-odds calls not counted; about 30–60 of 250 requests a month for fixtures and player lookups). |

## Phase 1: Data logger (FR-01, FR-02)

| Task | Status | Evidence |
| --- | --- | --- |
| Create the database tables | passed | `src/nba_edge/db.py`: `games`, `players`, `player_games`, `injuries`, `odds_snapshots` in `data/nba_edge.sqlite`. NOT NULL on every FR-01 field, raw file path and SHA-256 per odds row. Test `test_fr01_table_rejects_rows_missing_a_field` passes. |
| Save odds, injuries and results on a schedule | passed (running) | Windows tasks registered 17 Dec 2026 01:48 IST with owner's OK. 'NBA Edge pick' runs every 30 min: injury reports, and pick-time odds 60–90 min before tip-off. 'NBA Edge settle' runs at 13:00 and 20:00 IST: schedule, results, closing lines, missed injury reports (last 48 h), name re-matching. Both wake the PC and catch up after missed runs. Fallback if the PC was off at pick time: prices as of 60 min before tip-off rebuilt from OddsPapi history, stored as `backfill`, never usable as picks (FR-10). First scheduled run: result 0. Logs in `data/logs/`. 24 tests pass. |
| Match player names across sources | passed (keep watching during the 7 days) | `src/nba_edge/names.py`. Injury rows: 0 of 6,831 unmatched; spot check shows right player and team. Pick odds: 0 of 789 unmatched. Closing: 5 rows for 'Sarr, Alexandre' unmatched, fixed with a checked alias in `player_aliases.toml` and the `rematch` job. Ambiguous names are never guessed (`test_fr02_ambiguous_name_needs_team_and_is_never_guessed`). |

| Exit check | Status | Evidence |
| --- | --- | --- |
| 7 straight game days logged, every gap explained | waiting (day 1 = US date 16 Dec 2026) | Note: 5 of the 16 Dec games got their pick snapshot about 4 h before tip-off during testing, not 60–90 min. |

## Phase 2: Market baseline and paper ledger (FR-03, FR-06, FR-10 to FR-13)

| Task | Status | Evidence |
| --- | --- | --- |
| Remove margins and compare prices across books | passed | `src/nba_edge/market.py`: multiplicative margin removal (FR-03, fair probabilities sum to 1), EV with pushes (FR-06, 6 hand-worked cases), cross-book comparison. Real data, 5 games: median margins 6.1% (DraftKings) to 7.5% (BetRivers); best-price EV against the consensus over 77 lines: median -3.0%, none at +3%. |
| Lock picks, settle them and keep the ledger | passed (code); real runs from US date 16 Dec 2026 | `ledger.py`: append-only `picks` and `ledger` (triggers refuse edits), hash chains with `verify()`. Late picks, backfill or closing prices, and odds older than 30 min are rejected (FR-10, NFR-03). Settlement: win, loss, push, void (0 minutes or no box-score row); balance = sum of entries (FR-11). Each pick stores code, model and config versions (NFR-01). Tests on FAKE data pass (56 in total). Pushing picks to GitHub before tip-off is still open (SPEC_ISSUES I3); the hash chain is local for now. |
| Daily report with both comparison portfolios | passed (code) | `report.py` writes `data/reports/<US date>.md` on every run: selected bets, rejected candidates with reasons, unspent bankroll, expected return, chance of a losing day (independent bets until Phase 4), worst case, running P/L, CLV (same book and median, line moves noted), calibration, data gaps, hash-chain check. Test `test_fr12_report_contains_every_daily_output_item`. |

| Exit check | Status | Evidence |
| --- | --- | --- |
| 3 game days settle with no manual fixes | waiting | |

## Phase 3: Player model (FR-04, FR-05, NFR-01)

| Task | Status | Evidence |
| --- | --- | --- |
| Build past-only features | doing | `history.py`: 9 seasons of `nba_api` game logs (293,050 player-game rows incl. inferred missed games; 82 games per team in full seasons). `features.py`: 24 past-only features; test `test_fr02_features_use_only_past_games` passes. Not yet done: per-trend keep-or-drop tests (spec, 17 Dec), blowout risk, injury-report absences. |
| Train minutes and points models | passed (points) | `model.py` v3: minutes model, points-per-minute model, negative binomial mixture with an early-exit component (q fitted on the calibration season), Platt-calibrated P(Over). Rebounds, assists and threes: todo (spec 17 Dec). |
| Test season by season, then calibrate | passed | Walk-forward, rules in `docs/PHASE3_EVAL.md`. Calibration developed on 2022-23 only; test seasons run once for v1 and once for v3. v3: `docs/evidence/phase3_v3_results.json`. |

| Exit check | Status | Evidence |
| --- | --- | --- |
| Beats recent-average baseline on unseen games | passed | v3, 85,672 test player-games (2023-24 to 2026-27): NLL 3.0627 vs baseline 3.1715; difference +0.109, 95% CI +0.102 to +0.117 (bootstrap by game date); better in every test season. MAE 4.58 vs 4.71. |
| Calibration plot reviewed by owner | passed (with condition) | `docs/evidence/phase3_v3_calibration.png`. Good between 30% and 60% (77k of 85k predictions within about 1.5 points). At the extremes the model overstates the Over chance (predicted 64% -> 58% actual, 74% -> 62%, 16% -> 11%, 8% -> 2%); PIT spike at 0 = more very low games than predicted. Owner approved on 17 Dec 2026 on Claude's recommendation, on condition that raw model probabilities are never used alone for stakes: only shrunk towards the market (spec blend) until the market comparison shows how much to trust them. |
| Market comparison reported | passed (reported): the model adds no information over the market | `docs/evidence/phase3_market_comparison.json`, rules frozen in 91e0845, code a0ba394, run once. 936 games with free OddsPapi history (none in Jan 2026); 5,302 pick-time player lines with at least 2 books (2025-26: 726, 2026-27: 4,576). Log loss at pick time: market 0.6925, model 0.7068 (model worse, 95% CI of market - model -0.019 to -0.009), 0.25 blend 0.6927 (no different from market). Blend weight chosen on Feb-Jun 2026 = 0, so the model adds no information on 2026-27. Paper bets at the 0.25 blend with 3% EV on 2026-27: 554 bets (523 Unders), ROI -3.3% (CI -10.4% to +3.3%), closing-line value -2.5% (CI -2.9% to -2.1%) while the model claimed +5.5% EV. Diagnostics after the run: the model leans Under (mean P(Over) 0.447 vs actual 0.488 vs market 0.498); where it says ~30% Over and the market 50%, the actual rate is 49%. |

## Spec update of 17 Dec 2026 (FR-14, FR-15)

| Task | Status | Evidence |
| --- | --- | --- |
| FR-14 daily picks board (model prediction and lean for every line) | passed (code); running | `src/nba_edge/board.py`, job `board` in the pick group. Per game, once, before tip-off and only from pick-time odds under 30 min old: predicted points, calibrated Over/Under chance and lean at the consensus line, market chance for context; players without a prediction listed with the reason. Model = the evaluated 2026-27 walk-forward v3 (cached; q 0.101, r 10.03, Platt a 0.708 b 0.039, identical to `phase3_v3_results.json`). Tonight's team rows are added so team features are not blank (16 Dec trial bug). New `history` job in the settle group refreshes game logs daily. Tests: `tests/test_fr14_board.py` (3). First real run 17 Dec 04:04 IST, US 16 Dec: 5 games, 73 of 73 lines predicted, 0 with blank team features (`data/boards/2026-12-16.md`). |
| FR-15 model-only ledger (5 biggest model-to-market gaps, flat ₹10, own ₹500) | passed (code); running from US 16 Dec | `src/nba_edge/model_only.py`, job `model-only` in the pick group after `board`. Game by game in tip-off order: the model-favoured side per player, ranked by gap (model chance minus market fair chance) at the consensus line, at most 2 per game (spec change approved 17 Dec 2026, from US 17 Dec games), until the day's 5 are used; flat ₹10; best price among the consensus books; same eligibility as the comparison portfolios (at least 3 books, live pick snapshot under 30 min old). Own tables `model_only_picks` and `model_only_ledger` with their own hash chains (`ledger.BOOKS`); settlement covers both books. Tests: `tests/test_fr15_model_only.py` (4), existing ledger tests unchanged and passing. |
| Trend inputs kept only if they improve later, unseen games | done, decision needed | Rules frozen 4de917e, script 42a3b99, run once on 2022-23 (`docs/evidence/phase3_trends.json`). Keep: recent minutes and form (NLL +0.031 without it, CI +0.024 to +0.038). Drop under the rule (interval includes 0): opponent defence, pace, home or away, rest, absent teammates. Blowout risk: not added (+0.0011, CI -0.0004 to +0.0025). But the resulting set is worse than v3 together (3.0847 vs 3.0824): the dropped inputs overlap. The rule did not foresee this. Owner decided 17 Dec 2026: keep v3 unchanged. |
| FR-16 daily recommended picks (spec change 17 Dec 2026) | passed (code); running | `src/nba_edge/picks.py`, rebuilt with each board into `data/picks/<date>.md` and `latest.md`. Confidence = model distribution anchored to the market line; marks at every whole point; three modes (owner, 17 Dec): safe 85%+, balanced 60-85%, bold 40-60%, each with fair odds. Check on 2026-27 pick-time lines (`docs/evidence/fr16_confidence_check.json`): safe 1,329 picks stated 86.4% came true 88.6%; balanced 2,840, 62.8% / 63.0%; bold 3,779, 42.7% / 40.4% (bold slightly optimistic, shown in the app). Note: the US 16 Dec LAL@MIN board (06:30 IST) was written by the scheduled task while FR-16 modes were being edited (uncommitted code; same milestone function as committed). Tests: `tests/test_fr16_picks.py` (4). |
| FR-17 local app (spec change 17 Dec 2026) | passed (code) | `src/nba_edge/ui.py` + `ui_static/`; start with `scripts/app.cmd` (http://127.0.0.1:8765, this computer only, database opened read-only, standard library only). Screens: Today (pick of the day, picks with confidence, reasons, last-10 chart, filters, search, saved picks), Games (every line, sortable), Track record (stated vs came true, live and past games), Ledgers (all three books, honest note). Tests: `tests/test_fr17_app.py` (3). |
| Rebounds, assists and threes models | todo | |

## Phase 4: Portfolio and risk (FR-07 to FR-09, NFR-03)

| Task | Status | Evidence |
| --- | --- | --- |
| Rank candidates and apply stake limits | todo | |
| Simulate correlated outcomes | todo | |
| Report expected return, loss chance, bad-case and worst-case loss | todo | |

| Exit check | Status | Evidence |
| --- | --- | --- |
| All limit tests pass, including a no-bet day | todo | |

## Phase 5: Backtest (FR-05, FR-11)

| Task | Status | Evidence |
| --- | --- | --- |
| Decide whether to buy historical props | todo | |
| Replay past days through the same code | todo | |
| Include voids, pushes and prices actually on offer | todo | |

| Exit check | Status | Evidence |
| --- | --- | --- |
| Report with confidence intervals (or marked skipped without paid data) | todo | |

## Phase 6: Forward paper trial (FR-12, FR-13)

| Task | Status | Evidence |
| --- | --- | --- |
| Freeze model, rules and success tests | todo | |
| Run daily to end of 2026–27 regular season | todo | |
| Monthly review without changing frozen rules | todo | |

| Exit check | Status | Evidence |
| --- | --- | --- |
| 95% lower bound of mean CLV > 0 (resampled by game day), at least 500 bets | todo | |
| Blended log loss no worse than market | todo | |
| Beats both comparison portfolios | todo | |
| Profit shown only if 95% lower bound of return > 0 | todo | |

## Log

| Date | Note |
| --- | --- |
| 17 Dec 2026 | Project folder created; spec copied to `docs/SPEC.md`; source docs checked (The Odds API, OddsPapi, nba_api, NBA injury report). |
| 17 Dec 2026 | Phase 0 started. Repo, venv, config, tests set up. Real `nba_api` and injury report samples saved. Odds API and OddsPapi docs checked (findings in SPEC_ISSUES). Spec issues list rebuilt as `docs/SPEC_ISSUES.md`. |
| 17 Dec 2026 | Keys added by owner. Real Odds API and OddsPapi samples saved; OddsPapi free historical player points confirmed. SPEC_ISSUES I1 corrected (AU books do offer NBA props) and I2 updated. 2 of 500 Odds API credits and 5 of 250 OddsPapi requests used. |
| 17 Dec 2026 | Owner chose plan A (SPEC_ISSUES I1). Spec change log and Sources updated; `config.toml` records the closing bookmakers. Phase 0 exit checks all passed. |
| 17 Dec 2026 | Phase 1 started. Logger built and run on real data; 22 tests pass. Found: inactive players are missing from box scores (void case), OddsPapi player-points lines run 4.5 to 45.5, the NBA Cup final is under OddsPapi tournament 40401. |
| 17 Dec 2026 | Fallbacks added (backfilled pick prices, missed injury reports, 7-day catch-up). Fixed a bug that stored closing lines twice (973 duplicates removed, regression test added). Aliases for Yang Hansen and Ron Holland. Scheduled tasks registered and tested. Usage: Odds API 7 of 500 credits, OddsPapi 13 of 250 requests. |
| 17 Dec 2026 | Phase 2 built. Spec change log: main line, void rule, comparison portfolios (owner's choices). Starting values not in the spec, for owner review: at least 3 books for a consensus price; odds older than 30 min mean no bet. Pick task paused 01:58–02:00 IST while untested Phase 2 code was in place; no picks were locked during that time. 56 tests pass. |
| 17 Dec 2026 | Owner updated the spec (FR-14, FR-15, trend inputs, more stats). The attached file lacked the earlier approved 17 Dec changes; merged into docs/SPEC.md keeping both. Phase 3 evaluation run was interrupted before output; 59 tests pass. |
| 17 Dec 2026 | Owner approved the Phase 3 plan; D1 = free only; FR-15 timing = game by game (spec change-log row added). |
| 17 Dec 2026 | Phase 3 v3 passes the baseline rule. Found and fixed in the trial: tonight's team features were blank because tonight's games were missing from the team history; production code (FR-14) needs the same fix and a test. Trial top 10 (spec 0.25 blend) saved before tip-off; Odds API 46 of 500 credits used. |
| 17 Dec 2026 | FR-14 board and FR-15 model-only ledger live. First FR-15 day (US 16 Dec): the earliest game took all 5 bets, so the owner approved a 2-per-game cap (spec change-log row). Pick task paused 04:07-04:09 IST while FR-15 was tested; no picks locked by untested code. |
| 17 Dec 2026 | Past-games market comparison: model v3 adds no information over the bookmakers (chosen blend weight 0, negative closing-line value). Phase 4 should wait for a model that does. |
| 17 Dec 2026 | US 16 Dec settled. PC was off until 17:54 IST, so the 13:00 settle run was missed; the catch-up setting started it at 18:02 (box scores 13/13 games, closing lines, history). Trial grading (`trials/2026-12-16_fr16_graded.json`, picks committed before results): safe all 43 settled, 88.4% came true vs 86.1% stated; balanced 99, 62.6% vs 62.8%; bold 139, 39.6% vs 42.7%; line leans 169, 51.5% vs 51.4%. Ledgers: model-only 1 win, 2 losses, 2 void (₹489.90); market-only 1 loss (₹495.73); random 2 wins, 3 losses (₹493.70); hash chains intact. One night: evidence, not a verdict. |
| 17 Dec 2026 | Owner decisions: keep model v3 (trend result); set up a data backup; add a morning phone notification of the top picks (needs a Telegram bot token and chat ID in `.env`, filled in by the owner). |
| 17 Dec 2026 | Backup done: `backup.py` runs at the end of every settle run, snapshots the SQLite database safely, zips `data/` (never `.env`), checks the zip and keeps the newest 7 in `C:\Users\rohit\nba-edge-backups`. First copy 17 Dec 12:44 UTC, 177 MB. Same disk only: protects against deletion or corruption, not disk failure. An off-PC copy needs the owner's choice. |
| 17 Dec 2026 | Phone message coded (`notify.py`, last step of the pick run): once a US game date has a board for every game, it sends the top 3 picks per mode through Telegram, one message per date. It stays off until the owner puts `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`. The token is never logged; errors scrub it. Tests: `tests/test_notify.py` (FAKE data, nothing sent). |
| 17 Dec 2026 | Code pushed, with the owner's OK, to the public repo github.com/rohithjagan05/TrustMeBro (README added). `data/` and `.env` stay local; no key appears in any commit (checked). This is a code copy only: I3 (pushing each day's picks before tip-off as outside proof of the time) is still open. |
| 17 Dec 2026 | FR-16 early picks (owner request; spec change-log row added): `early-odds` job in the pick run, about 9 h before a date's first tip-off (around 20:30 IST), one OddsPapi `odds-by-tournaments` request per bookmaker (DraftKings, FanDuel, Pinnacle), at most 2 tries a date, stops above 190 OddsPapi requests a month. Stored as snapshot type `early`; `ledger.lock_pick` refuses it, so early odds never become a bet. Early boards in `data/boards/<date>/early/`, replaced by the final board at pick time; the app, picks page and phone message mark them early. First real run 17 Dec 17:00 UTC: 111 lines for the 3 games of US 17 Dec, every player predicted, 2-3 books per line. Tests: `tests/test_fr16_early.py` (FAKE). Tests no longer write to the real run log (`tests/conftest.py`); 3 FAKE lines they had added to `data/run_log.jsonl` were removed. | 
| 17 Dec 2026 | FR-17 redesign (owner request): same API, data and functions, new front end. Dark "arena" and light themes; pick of the day with the top pick per mode; dense pick rows (confidence bar, fair odds, last 10); a side panel with reasons, a last-10 chart and the chance of each mark; Ctrl+K / '/' command palette over tabs, modes, dates, picks and games; early-pick labels. Fonts (Big Shoulders Display, Geist, Geist Mono; OFL) are served from `ui_static/fonts`, so the app still makes no outside request. Mode colours pass the dataviz palette checker in both themes. Checked in headless Edge at 1360 px and 420 px: no script errors; all tabs, panel, palette, help and both themes render. |
| 18 Dec 2026 | Laptop shut down 01:51-12:20 IST (Start menu), so US 17 Dec had early picks only: no final boards and no ledger bets. Early picks graded: safe top 6 of 6, all safe 9/10 (stated 86%), balanced 19/30 (63%), bold 16/32 (43% stated). |
| 18 Dec 2026 | D2 cloud move built (owner decision): probe on GitHub's servers: stats.nba.com times out and cdn.nba.com returns 403; ESPN, both odds APIs and the injury report answer. `espn.py` replaces the NBA feeds in the cloud only; on 4 games it matched the NBA's points, shots, free throws, threes, turnovers, offensive rebounds and assists for 101 players (minutes differ by rounding in 2) and rebuilt the 17 Dec DEN game identically on a copy of the database. `cloud.py` keeps the data encrypted (STATE_KEY) in a release; `static_site.py` publishes the app to GitHub Pages; `.github/workflows/run.yml` runs pick every 30 min and settle at 12:50 and 19:50 IST. Waiting: owner adds secrets and enables Pages, then cut-over (seed data, laptop tasks off). Not yet covered in the cloud: playoff schedule (new game IDs) and roster refresh. |
| 19 Dec 2026 | D2 first evening in the cloud: GitHub's timer started only 2 of about 20 scheduled runs between 14:30 and 01:15 IST (20:45 IST pick run; the 19:50 IST settle run started at 00:27 IST). The 20:45 run skipped early picks: OddsPapi answered HTTP 401 to the `ODDSPAPI_KEY` secret (the same key works from the laptop). Fixes: keys are read with stray spaces, quotes or a pasted `NAME=` removed; every run checks both keys with free calls and flags a rejected key; every run works out what is due (settle whenever 12:50 or 19:50 IST has passed since the last settle, then pick), so a late or skipped timer no longer loses a settle run; the early-odds log shows the HTTP status. Tests: 100 passed. Open: a dependable trigger (GitHub's timer alone is not). |
| 19 Dec 2026 | US 18 Dec in the cloud: early picks 01:33 IST and final picks 05:00 IST for all 12 games (only because a timer run landed 30 min before tip-off; GitHub's timer ran 3 times in 12 h). The `decide` and `model-only` jobs failed: 'no such table: main.odds_snapshots_old'. Cause: the 18 Dec 'early' migration renamed the odds table and SQLite 3.26+ re-pointed `picks` and `model_only_picks` at the renamed table, which was then dropped, so no ledger bet could be locked since that migration (the laptop copy has the same fault). Fix: migrations now use `legacy_alter_table`; `connect` repairs affected databases (reference text only; on a copy of the real database: rows unchanged, integrity ok, no broken references). Tests `tests/test_db_repair.py` fail on the old code and pass on the fix. Wake-up: each run works out the next due moment (settle, early try, pick window aimed 85 min before tip, retries 15 min apart) and a wait job sleeps until then (at most 5 h) and starts the next run; GitHub's timer stays as a backstop. Tests: 107 passed. |

## Spec update of 19 Dec 2026 (FR-18, FR-19)

| Task | Status | Evidence |
| --- | --- | --- |
| FR-18 split and combination test at real milestone prices | passed (reported): no strategy makes a proven profit | Rules `docs/FR18_EVAL.md` frozen in 1ae319d, code and tests in 3c9b097, both before any result; run once 19 Dec 2026, `docs/evidence/fr18_results.json`. Data: 5,299 of 5,342 pick-time player lines with a DraftKings or FanDuel points ladder price 60 min before tip-off (506 games, 0 missing; free historical odds, request count unchanged). The picks' stated chances held (safe 88.4% stated / 89.6% actual, balanced 67.4% / 67.9%, bold 46.9% / 45.6%), but the books paid below fair odds: mean value per rupee -4.7% safe, -5.2% balanced, -5.4% bold. Chosen on train (13 Jan-15 Nov 2026): S9 safe trebles, ROI +7.3% (95% CI -5.1% to +17.7%). Test (16 Nov-14 Dec 2026, 26 game days): ROI -28.3% (CI -50.3% to -7.3%), -₹325 on ₹1,150 staked: fails. Other strategies on test: none has a CI lower end above 0 (best point estimate bold flat +3.7%, CI -11.5% to +19.2%). Per the rules: no FR-18 live ledger; the results table goes into the app. |
| Cloud runs without the owner (owner, 19 Dec 2026: "I don't want to be opening this folder") | waiting (needs real days) | 19 Dec checks: runs 08:01, 08:27 and 10:06 UTC green; the wait chain hands over as designed (older sleeper cancelled by the newer one). Gaps closed: (1) a failed job left the run green (how 18 Dec went unnoticed): `cloud health` now checks this run's errors, games tipped without final pick odds, finished games without results and settle age; the run is marked failed and the website shows a red banner. (2) The website itself shows a banner when its data is over 8 h old, which catches a fully stopped cloud. (3) GitHub stops idle public repositories' timers after 60 days (docs checked 19 Dec): the run commits `docs/keepalive.txt` when main has been quiet 20 days. (4) The wait job now restarts in 1 h when a run fails before working out the next time, and retries the wake-up call. 109 tests pass. Pass when 7 game days run with no owner action. |
| FR-18b edge search (timing, Pinnacle reference, own split) | passed (reported): no credible edge on training months; hypothesis H1 frozen for a forward test | Protocol `docs/FR18B_SEARCH.md` committed 2ce8d40 before the search; results and H1 in the same file; `docs/evidence/fr18b_search.json`. Only flagged rule rests on 2 game days (rejected). 9 h prices beat the close mostly through long-shot drift. H1 (9 h, value 5%+, price 5-10) frozen before any later game. |
| FR-18b H1 forward test (free history after each game) | todo (needs owner OK) | |
| FR-18 results table in the app | todo | |
| FR-19 rebounds, assists, threes | todo | |
