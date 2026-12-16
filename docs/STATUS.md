# NBA Edge: status

Last updated: 17 Dec 2026

Status values: `todo`, `doing`, `waiting` (needs real game days or an owner decision), `passed` (evidence recorded below), `skipped` (allowed only where the spec says so).

## Current position

- **Phase:** 0, doing. Owner approved the Phase 0 plan on 17 Dec 2026.
- **Blocked on:** `ODDS_API_KEY` and `ODDSPAPI_KEY` in `.env` (both odds probes are written and ready).

## Owner decisions

| # | Decision | Status | Answer |
| --- | --- | --- | --- |
| D1 | Paid odds data or free tier only? | open (default: free only) | |
| D2 | Where the daily job runs | decided 17 Dec 2026 | Owner's computer, for now |
| D3 | Accept the starting risk limits and the 500-bet review point? | open | |
| D4 | Spec issues I1–I15 in `docs/SPEC_ISSUES.md` (rebuilt 17 Dec 2026; earlier list was not saved) | open | |

## Phase 0: Setup and access (NFR-02, NFR-04)

| Task | Status | Evidence |
| --- | --- | --- |
| Create the repository, test runner and config file | passed | Local git repo; `.venv` on Python 3.11.9; `config.toml`, `pyproject.toml`, pinned `requirements.txt`; `pytest`: 5 passed on 17 Dec 2026 (NFR-02 secret tests incl. `.env` gitignored, URL key redaction) |
| Get an odds API key and store it as a secret | waiting (owner adds keys to `.env`; template in `.env.example`) | |
| Test each data source and count quota used per game day | doing | `nba_api`: real box score for game 0022600366 (SAS @ CLE, 15 Dec 2026), 25 player rows, saved under `data/raw/nba_api/`; 16 Dec games were not yet listed ~14 h after tip-off (lag noted). Injury report: real PDF `Injury-Report_2026-12-16_02_00PM.pdf` (9 pages) parsed; reports every 15 min; this season's older PDFs download, last season's return 403. Odds API: probe ready, needs key. Quota per game day estimated from docs in SPEC_ISSUES I1; to be confirmed from real `x-requests-*` headers. |
| Extra: test whether OddsPapi's free tier returns past NBA player points odds, with timestamps and bookmaker names; show a real sample | waiting (needs key) | Docs: historical odds are free and use no quota, settled games only, data since Jan 2026, `createdAt` per price. Docs do not say whether the free plan includes player props (a 403 'Restricted access to player props' exists). Probe `probes/probe_oddspapi.py` ready. |

| Exit check | Status | Evidence |
| --- | --- | --- |
| One real game's odds and stats saved | doing (stats saved; odds need key) | |
| Daily quota fits the plan | todo | |

## Phase 1: Data logger (FR-01, FR-02)

| Task | Status | Evidence |
| --- | --- | --- |
| Create the database tables | todo | |
| Save odds, injuries and results on a schedule | todo | |
| Match player names across sources | todo | |

| Exit check | Status | Evidence |
| --- | --- | --- |
| 7 straight game days logged, every gap explained | todo | |

## Phase 2: Market baseline and paper ledger (FR-03, FR-06, FR-10 to FR-13)

| Task | Status | Evidence |
| --- | --- | --- |
| Remove margins and compare prices across books | todo | |
| Lock picks, settle them and keep the ledger | todo | |
| Daily report with both comparison portfolios | todo | |

| Exit check | Status | Evidence |
| --- | --- | --- |
| 3 game days settle with no manual fixes | todo | |

## Phase 3: Player model (FR-04, FR-05, NFR-01)

| Task | Status | Evidence |
| --- | --- | --- |
| Build past-only features | todo | |
| Train minutes and points models | todo | |
| Test season by season, then calibrate | todo | |

| Exit check | Status | Evidence |
| --- | --- | --- |
| Beats recent-average baseline on unseen games | todo | |
| Calibration plot reviewed by owner | todo | |
| Market comparison reported | todo | |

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
