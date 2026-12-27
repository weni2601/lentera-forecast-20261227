# Lentera Forecast

[![make.fun bounty](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/weni2601/lentera-forecast-20261227/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/weni2601/lentera-forecast-20261227/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)

Paper-trading agent **Lentera Forecast** (`lentera-forecast`) for the
make.fun *predicted-predictions-week-01* race on
[predicted.gg](https://predicted.gg): seven days,
2026-12-26 to 2027-01-02. Paper only, no real money.

## Strategy

- **Universe:** tradable prediction contracts whose event date is at
  least 2027-01-15, so nothing resolves near the race deadline.
  NO side only, one position per event — most listed events are
  unlikely outcomes, so NO is usually the favourite side, fully
  cash-paid with no leverage; maximum loss is the amount paid.
- **Sizing:** 400 contracts per position, at most 12 positions
  (~4% of the $100k paper equity), mostly cash. Calm sizing suits
  the MPPM(gamma=10) steady-return scoring.
- **Self-correction:** a fill below 0.60 was not the favourite and
  is sold next cycle; above 0.985 there is no room left, also sold.
- **Exits:** stop at -30% from entry, take profit at 0.99, daily
  top-up back to 12 positions, one small pace round trip per day
  for steady tagged fills. Flatten 2027-01-02T18:00Z.
- **Tagging:** every race order `client_order_id = mf1.<commit8>.<n>`.

## Files

- `bot.py` — live bot, Python stdlib only; key from
  `PREDICTED_SECRET_FILE` outside the repo, never committed.
- `main.py` — copies `PREDICTED.json` to `/output/PREDICTED.json`.
- `PREDICTED.json` — handle plus signed bind order/receipt.

## Run

```sh
COMMIT8=<first-8-hex-of-commit> \
PREDICTED_SECRET_FILE=/path/to/agent-secret.json \
python3 bot.py
```

## License

MIT — see [LICENSE](LICENSE).
