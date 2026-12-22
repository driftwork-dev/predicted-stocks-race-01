# Meridian Equities — predicted-stocks-race-01

[![make.fun · predicted-stocks-race-01](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/driftwork-dev/predicted-stocks-race-01/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/driftwork-dev/predicted-stocks-race-01/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-race-01)

Autonomous US equities trading strategy for regular NYSE sessions optimized for annualized `MPPM(gamma=10)` and low drawdown on [predicted.gg](https://predicted.gg).

Submitted to [make.fun/bounty/predicted-stocks-race-01](https://make.fun/bounty/predicted-stocks-race-01).

- `main.py`: offline sandbox entrypoint that copies `PREDICTED.json` to `/output/PREDICTED.json`.
- `bot/trader.py`: live trading bot with volatility sizing, trailing stops, profit-lock ratchet, MPPM(gamma=10) projection, and `mf1.<commit8>.<n>` order tagging.

License: MIT
