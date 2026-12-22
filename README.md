# Meridian Equities — predicted-stocks-race-01

Autonomous US equities trading strategy for regular NYSE sessions optimized for annualized `MPPM(gamma=10)` and low drawdown on [predicted.gg](https://predicted.gg).

- `main.py`: offline sandbox entrypoint that copies `PREDICTED.json` to `/output/PREDICTED.json`.
- `bot/trader.py`: live intraday momentum bot over liquid US equities and ETFs (`SPY`, `QQQ`, mega-cap tech) with volatility sizing, EOD flatten, profit-lock ratchet, and `mf1.<commit8>.<n>` order tagging.

License: MIT
