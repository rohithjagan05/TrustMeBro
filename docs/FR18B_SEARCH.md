# FR-18b: searching for an edge in timing and price reference (protocol)

Written 19 Dec 2026, before the search. Owner asked on 19 Dec 2026 for Claude to make the picks and the split
its own way and find a way to profit. FR-18 showed that no split of the FR-16 picks can profit: every slice
of them loses about the book margin. So the search changes which bets are made and when, not only the split.

## Search (exploration), training months only

- **Data:** the 506 FR-18 games; only US dates 13 Jan to 15 Nov 2026 (the FR-18 train period). Games from 16 Nov
  2026 on are not loaded by the search code at all.
- **Bet times:** 24 h, 9 h, 3 h and 1 h before tip-off.
- **Reference chance (the "fair" chance a bet is judged by):** (a) the market consensus main line, as FR-16
  uses now; (b) Pinnacle's main line alone, margin removed. Either way the model's points distribution is anchored
  to that line, as in FR-16, and every mark's chance is read from it.
- **Prices:** best of DraftKings and FanDuel ladder ("T+ points") at the bet time; marks 10 and up.
- **Edge:** value = chance x price - 1. Candidate rules bet every mark with value at or above a threshold
  (0%, 3%, 5%, 8%).
- **Scores:** ROI, and closing-line value (CLV = bet price / the same book's last price before tip-off - 1),
  with 95% intervals by game day. CLV is the main score: it is much less noisy than wins and losses, and a
  rule that does not beat the closing price is treated as having no edge, whatever its ROI.
- **Split:** for a rule that shows an edge, stakes are a quarter of Kelly (value / (price - 1) / 4 of the
  bankroll), at most ₹15 a bet and ₹50 a day.

## Choosing

A rule is a candidate only if, on the training months, both its CLV interval and its ROI interval are above 0.
With 4 x 2 x 4 = 32 rules searched, some will look good by luck; that is why nothing is claimed from the search.

## Proof (confirmation), new games only

The best candidate, if any, is written into this file with its exact settings and frozen (commit) before any
new game is used. It then runs as its own virtual ₹500 ledger on games from the freeze date on, for at least 30
game days. It is reported as profitable only if, at that point, the lower end of the 95% CLV interval is above
0 and ROI is not below 0. The FR-18 test month (16 Nov to 14 Dec 2026) is not used: its results were seen.

If no rule is a candidate, the search is reported as finding no edge, and nothing runs.

## Search result (19 Dec 2026, training months only; `docs/evidence/fr18b_search.json`)

- 107,162 bet options on games up to 15 Nov 2026. No rule makes a credible profit.
- The one rule the criterion flags (24 h before tip-off, Pinnacle reference, value 8%+: ROI +3.4%, CLV +1.7%) rests
  on **2 game days** (ladders are rarely posted 24 h ahead), so its interval is meaningless. Rejected. The protocol
  should have required a minimum number of game days; noted here rather than changed after the fact.
- 9 h before tip-off, every rule beats the closing price (CLV about +5% to +7%, intervals above 0), but ROI
  intervals span roughly -25% to +40%. The bets are almost all long shots (price above 5). Long-shot ladder prices
  shorten towards tip-off in general (all marks with chance under 20%: CLV +3.7%, ROI -33%), so most of that CLV is
  drift, not skill. For picks with chance 40% and up, 9 h prices beat the close by under 1% and lose 2-9%.
- Pattern noticed while slicing (so not evidence): 9 h before tip-off, consensus reference, value 5%+, price 5 to
  10: 199 bets, stated 14.5%, hit 16.6%, ROI +36% (roughly ±37%), CLV +5.7%.

## Hypothesis H1, frozen 19 Dec 2026 before any game after this date is used

- **Bets:** for each game, from the early board (written about 9 h before the first tip-off of the date, from that
  evening's odds and its consensus line), every player's ladder mark of 10 points or more where chance x price
  - 1 is at least 5% and the price is between 5 and 10 (inclusive), price = best of DraftKings and FanDuel as it
  stood when the early odds were fetched; one bet per player (highest value).
- **Stakes:** a quarter of Kelly of a ₹500 bankroll, at most ₹15 a bet and ₹50 a day (scaled down to fit).
- **Test:** US dates from 19 Dec 2026 on, prices from free OddsPapi history after the games finish (the live
  early feed does not carry the ladder, so H1 cannot be bet live on free data). At least 30 game days.
- **Pass:** ROI 95% interval (bootstrap by game day) lower end above 0. Long shots are noisy: at about 7 bets a
  day, 30 days is unlikely to be enough to pass even if the edge is real; the result is reported either way.
