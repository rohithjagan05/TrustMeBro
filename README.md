# TrustMeBro: NBA Edge

**Daily NBA player-points picks with an honest chance attached, and a paper-trading test of whether a model can beat the bookmakers.**

Virtual money only. This project places no bets and has no bookmaker accounts. Nothing here is betting advice.

## What it does

Every game day, on a Windows PC, it:

1. **Logs the market.** It saves player-points odds from US bookmakers shortly before tip-off, along with the official NBA injury reports.
2. **Predicts.** A LightGBM model of minutes and points per minute gives a full points distribution for each player. That distribution is then anchored to the bookmakers' fair line, so its chances match what the market already knows.
3. **Picks.** It lists the players most likely to reach a points mark (for example "Edwards 20+"), in three modes:

   | Mode | Chance of coming true | Tested on past games |
   |---|---|---|
   | **Safe** | 85% or more | said 86.4%, happened 88.6% (n = 1,329) |
   | **Balanced** | 60% to 85% | said 62.8%, happened 63.0% (n = 2,840) |
   | **Bold** | 40% to 60% | said 42.7%, happened 40.4% (n = 3,779) |

   Each pick shows its fair odds (1 / chance, with no bookmaker margin), up to five plain-language reasons, the player's last 10 games and a ladder of points marks.
4. **Locks and settles.** Picks are written before tip-off to append-only, hash-chained ledgers. After the games, results are pulled and every pick is graded.
5. **Shows it all** in a local web app: today's picks by mode, every game, the track record and the paper ledgers.

## The honest result so far

The original question was whether a model could find mispriced props and make money on a ₹500 virtual bankroll. On 4,576 past bets from the 2026-27 test set, it couldn't:

| Measure | Bookmakers | Model |
|---|---|---|
| Log loss (lower is better) | **0.692** | 0.707 |
| Best blend weight on the model | n/a | **0** |
| Return on 554 test bets | n/a | −3.3% |
| Closing-line value | n/a | −2.5% (95% CI −2.9% to −2.1%) |

The model adds no information the market doesn't already price in. "No edge found" was always an allowed outcome, and it's the one we got.

That finding changed the product. Instead of hunting for value bets, it now gives **well-calibrated picks**: when it says 85%, about 85% come true. The first live night (16 Dec 2026) matched: Safe 88.4% came true (stated 86.1%), Balanced 62.6% (62.8%), Bold 39.6% (42.7%). One night proves little. The live track record builds up in the app.

## How it's built

- **Python 3.11**, SQLite, pandas, LightGBM, scikit-learn and pytest.
- **Data, free tiers only:** [The Odds API](https://the-odds-api.com/) (pick-time odds), [OddsPapi](https://oddspapi.io/) (historical odds), [`nba_api`](https://github.com/swar/nba_api) (box scores and schedule) and the official NBA injury-report PDFs.
- **Model v3:** gradient-boosted minutes and points-per-minute models, a negative-binomial mixture with an early-exit component, and Platt calibration. Trained walk-forward by season, so test dates always come after training dates.
- **Ledgers:** append-only and hash-chained, so a pick can't be edited after the fact without it being detectable. They run side by side: the model's picks, a market-only portfolio and a random portfolio for comparison.
- **App:** a Python standard-library HTTP server on `127.0.0.1:8765`. It opens the database read-only, and the front end is vanilla JavaScript.
- **Automation:** Windows Task Scheduler runs a pick job every 30 minutes and a settle job twice a day. The settle job also makes a local backup.
- **Optional:** a daily Telegram message with the top picks.

```
src/nba_edge/   pipeline, model, picks, ledgers, app
tests/          pytest suite (fixtures labelled FAKE, never written to the ledgers)
docs/           SPEC.md (source of truth), STATUS.md (progress and evidence), evaluation rules
trials/         one-off trials, committed before results were known
scripts/        Windows launchers and the task-scheduler setup
```

## Run it yourself

These steps are for Windows; adapt the paths for other systems.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -e .
copy .env.example .env          # then add your own free API keys to .env
.venv\Scripts\python -m pytest  # the test suite needs no keys or network
```

Then:

- `.venv\Scripts\python -m nba_edge.logger history`: downloads past seasons of player game logs.
- `.venv\Scripts\python -m nba_edge.logger pick`: on a game day, logs odds and writes boards and picks. The model is fitted on first use, which takes a few minutes.
- `.venv\Scripts\python -m nba_edge.logger settle`: after the games, pulls results and settles the ledgers.
- `scripts\app.cmd`: opens the app at http://127.0.0.1:8765/.
- `scripts\register_tasks.ps1`: schedules the pick and settle jobs in Windows Task Scheduler (optional).

API keys live only in `.env`, which git ignores. Never commit them.

## Rules the project follows

- `docs/SPEC.md` is the source of truth. Spec changes are logged before the code changes.
- Evaluation rules are frozen and committed before results exist.
- Checks that need real game days are marked *waiting*, never *passed*.
- No invented data. No test threshold is ever loosened to make something pass.

## Disclaimer

This is a research and learning project. It uses virtual money, places no bets and offers no betting advice. Calibrated chances don't mean profit: bookmaker prices include a margin, and this project found no edge over them. If you gamble, set limits.
