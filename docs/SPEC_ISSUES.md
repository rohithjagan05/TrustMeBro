# Spec issues (decision D4)

Rebuilt on 17 Dec 2026. The first list, from an earlier session, was not saved. Nothing here changes the spec until the owner approves it. Each approved fix gets a change-log row in `docs/SPEC.md`.

Facts below come from the providers' docs as read on 17 Dec 2026, or from real responses saved under `data/raw/`.

## Blocking or near-blocking

**I1. Odds quota: two regions cost twice as much, and closing snapshots don't fit (NFR-04).**
Measured on 17 Dec 2026, The Odds API charges 1 credit per game per region for `player_points`; `/events` is free. AU books do offer NBA player points: Sportsbet, PointsBet AU, BetRight and Neds all returned prices. (The first version of this item guessed they didn't, which was wrong.) The free plan gives 500 credits a month, and the 2026–27 season has 1,230 games, about 215–240 a month.
- Pick-time snapshot only: `us` about 215–240 credits a month, `us,au` about 430–480.
- Pick-time plus closing snapshot from The Odds API, both regions: about 860–960 a month, which does not fit.
- OddsPapi's free historical odds include player points with timestamps (see the Phase 0 extra in STATUS). Its past-odds calls did not raise the request count, so closing lines from there cost nothing. One limit: at most 3 bookmakers per call, and OddsPapi does not list Sportsbet.
- Proposal: pick-time snapshots from The Odds API, `us` only, about 240 credits a month, leaving room for retries. Closing lines from OddsPapi (DraftKings, FanDuel, Pinnacle). Results from `nba_api`, not `/scores`. Adding `au` fits only without retries, and its closing lines would need Odds API credits. Your call.

**I2. Historical props are paid-only on The Odds API (Phase 5).**
Both its pricing page and its guide say historical data is on paid plans only. Player props start 3 May 2023. Historical calls cost 10× the normal rate. OddsPapi might fill part of the gap for free. It says its history starts January 2026 and covers settled games only, which would mean Jan–Apr 2026 and Oct 2026 onwards. Only one December 2026 game has been tested, so coverage of older games is unverified. Phase 5 may therefore be possible on free data, with one partial season. That is a test to run, not a promise.

**I3. "Pushed to GitHub before tip-off" conflicts with "ask before pushing".**
Hash-chained picks need an automatic push every game day. Proposal: you give a standing OK for the scheduled job to push only the `picks` and `ledger` export to one named private repository, and nothing else. Until then the hash chain stays local and is pushed by hand.

**I4. Your computer must be awake at pick time and at closing time.**
Tip-offs at 7–10:30 pm ET fall at about 5:30–9:00 am IST. A sleeping PC means no snapshot. Under NFR-03 that means no bet, logged as a gap. Proposal: a Windows Task Scheduler job with "wake to run", set up only with your OK. Phase 1's "every gap explained" check will show whether this is reliable.

## Undefined terms that block later phases

**I5. "Cautious probability" (portfolio rules) and "lower bound" (FR-07) are not defined.** Proposal: the 10th percentile of the blended probability across bootstrap refits. Must be fixed before Phase 4.

**I6. The comparison portfolios (FR-13) and "beats them" (Phase 6) are not defined.**
- Random portfolio: proposal is a random side of a random eligible candidate, under the same count and stake rules.
- Market-only portfolio: once the margin is removed, a market-only model has no edge against its own book. The only possible edge is line shopping, meaning the best price across books against the consensus fair price. Proposal: define it as exactly that.
- "Beats": proposal is a higher mean CLV, with a 95% interval from resampling by game day.

Both need fixing before the Phase 6 freeze.

**I7. The blend weight is "fitted on past data only", but free data has no past lines.**
Proposal: keep w = 0.25 until the logger has N game days (owner sets N), fit w on logged data from Phases 2–5, then freeze it for Phase 6.

**I8. Phase 3 market comparison and calibration need past lines.**
Without paid history, calibrate the full points distribution on past games, for example with a PIT histogram and probabilities at the player's typical lines. Compare to the market only on logged game days, and report how many there were.

**I9. 500 bets may not be reached this season.**
The regular season ends in mid-April 2027. Phase 1 alone needs 7 game days, so Phase 6 may start around February, leaving about 55–65 game days. That needs about 8 bets a day under a 15% daily cap, a 3% per-bet cap and one bet per player. Proposal: decide now whether the trial carries on into the playoffs or the 2027–28 season, or ends as "inconclusive".

**I10. Settlement rules are missing (FR-11).**
- Void rule: proposal is that the bet is void if the player records 0 minutes, which matches common US book rules. Check it against each book you log.
- Minimum stake and rounding: proposal is ₹0.01, with no minimum.

**I11. CLV's "fair closing probability" has no named source.**
It could be the same book's de-margined close or a consensus. Proposal: the same book's close, plus the median across books, reported side by side. "Closing" means the last snapshot before tip-off, taken at a fixed T − 15 min.

**I12. "Stop and review" at a 30% drawdown has no defined action.** Proposal: no new picks until you record a review decision in STATUS. Settlement carries on.

## Smaller points

**I13. Injury history is short (FR-02).**
Official injury report PDFs for this season still download. A 1 Nov 2026 report returned HTTP 200, but a 15 Dec 2025 report returned 403. Past seasons' reports are gone, so features using injury status as known at the time can only come from forward logging. Reports come out every 15 minutes with ET timestamps.

**I14. The FR-01 timestamp is ambiguous.**
The Odds API deprecated its bookmaker-level `last_update` and now gives it per market. Proposal: store both our fetch time in UTC and the market's `last_update`.

**I15. The spec's open-decisions list is stale.**
It still lists "where the job runs", which you decided on 17 Dec (your computer). This needs a change-log row.

## Found in Phase 1 (17 Dec 2026)

**I16. Inactive players are missing from the box score (FR-11).**
Terrence Shannon Jr., Payton Pritchard and Keegan Murray had closing lines but no box-score row at all. `nba_api`'s box score lists "DNP" players but leaves out inactive ones. The void rule in I10 should therefore read: void if the player has no minutes **or** no box-score row.

**I17. Pick-time snapshots include alternate ladders.**
Bovada, for example, returns several lines per player in the main market, each with both sides priced. Phase 2 must define the "main line" used for a pick. Proposal: the line whose two prices are closest to even, per book.

**I18. OddsPapi defines full-game player points lines only from 4.5 to 45.5.**
Lines below 4.5 have no closing data from OddsPapi. That affects only bench players.

## Decisions

| Date | Issues | Decision |
| --- | --- | --- |
| 17 Dec 2026 | I1 | Plan A: US books at pick time, closing lines from OddsPapi |
| 17 Dec 2026 | I4 | Picks 60–90 min before tip-off; backfill and catch-up fallbacks |
| 17 Dec 2026 | I10, I16 | Void if 0 minutes or no box-score row; minimum stake and rounding still open |
| 17 Dec 2026 | I17 | Main line = closest to even, per book |
| 17 Dec 2026 | I6 | Market-only uses the same 3% rule; random = 5 picks a day at ₹5 until the model exists. "Beats" (Phase 6) still open |
