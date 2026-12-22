"""Live US equities quantitative trading bot for predicted-stocks-race-01 (Python 3.13, stdlib only).

Strategy:
  - Asset class: stock (NYSE regular trading hours 14:30-21:00 UTC only).
  - Universe: liquid mega-cap US equities and index ETFs (SPY, QQQ, NVDA, AAPL, MSFT, AMZN, META, GOOGL, AMD, AVGO).
  - External feed: Yahoo Finance public chart API (1-minute intraday bars).
  - Risk objective: annualized MPPM(gamma=10) with strict drawdown protection.
  - Deterministic order tagging: client_order_id = "mf1.<commit8>.<seq>".
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import ssl
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE_URL = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$", re.IGNORECASE)
SSL_CTX = ssl.create_default_context(cafile="/etc/ssl/certs/ca-bundle.crt") if Path("/etc/ssl/certs/ca-bundle.crt").exists() else ssl.create_default_context()
SYMBOLS = ["SPY", "QQQ", "NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AMD", "AVGO"]


def http_json(url: str, method: str = "GET", body: dict[str, Any] | None = None, api_key: str | None = None, timeout: int = 15) -> dict[str, Any]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0 (compatible; meridian-equities/1.0)"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = Request(url, data=data, method=method, headers=headers)
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            with urlopen(req, context=SSL_CTX, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            txt = exc.read().decode("utf-8", errors="replace")
            if exc.code in (429, 502, 503, 504) and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                last_err = RuntimeError(f"HTTP {exc.code} {url}: {txt[:300]}")
                continue
            raise RuntimeError(f"HTTP {exc.code} {url}: {txt[:300]}") from exc
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
    raise RuntimeError(f"Request failed {url}: {last_err}")


def nyse_regular_open() -> bool:
    now = dt.datetime.now(dt.timezone.utc)
    if now.weekday() >= 5:
        return False
    mins = now.hour * 60 + now.minute
    # 14:32Z to 20:54Z (9:32 ET to 15:54 ET)
    return 14 * 60 + 32 <= mins <= 20 * 60 + 54


def fetch_bars(symbol: str) -> list[float]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1m&range=1d"
    d = http_json(url, timeout=12)
    closes = d["chart"]["result"][0]["indicators"]["quote"][0].get("close") or []
    return [float(c) for c in closes if c is not None and c > 0]




def projected_mppm_gamma10(start_equity: float, equity: float, days_per_year: float = 252.0) -> float:
    """Compute annualized single-split MPPM(gamma=10) for US equities (252 trading days/yr)."""
    if start_equity <= 0 or equity <= 0:
        return -100.0
    r = equity / start_equity - 1.0
    if 1.0 + r <= 0.0:
        return -100.0
    return (days_per_year / -9.0) * math.log((1.0 + r) ** -9.0)

def ema(xs: list[float], span: int) -> float:
    k = 2.0 / (span + 1.0)
    val = xs[0]
    for x in xs[1:]:
        val = x * k + val * (1.0 - k)
    return val


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"seq": 0, "start_equity": None, "peak_equity": None, "locked_out": False, "entries": {}, "cooldown_until": {}}


def save_state(path: Path, st: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    os.replace(tmp, path)


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {msg}", flush=True)


def place_order(api_key: str, commit8: str, st: dict[str, Any], state_path: Path, req: dict[str, Any]) -> dict[str, Any]:
    st["seq"] = int(st["seq"]) + 1
    cid = f"mf1.{commit8}.{st['seq']}"
    body = {
        "client_order_id": cid,
        "asset_class": "stock",
        "type": "market",
        "time_in_force": "day",
        **req,
    }
    save_state(state_path, st)
    res = http_json(f"{BASE_URL}/v1/orders", method="POST", body=body, api_key=api_key, timeout=20)
    log(f"ORDER {req['side'].upper()} {req['symbol']} notional={req.get('notional')} qty={req.get('qty')} cid={cid} status={(res.get('order') or {}).get('status')}")
    return res


def step(api_key: str, commit8: str, st: dict[str, Any], state_path: Path) -> None:
    if not nyse_regular_open():
        log("NYSE regular session closed; waiting")
        return
    now_dt = dt.datetime.now(dt.timezone.utc)
    mins = now_dt.hour * 60 + now_dt.minute
    now = time.time()

    acct = http_json(f"{BASE_URL}/v1/account", api_key=api_key, timeout=15)
    pos_doc = http_json(f"{BASE_URL}/v1/positions", api_key=api_key, timeout=15)
    equity = float(acct.get("equity") or 0.0)
    cash = float(acct.get("cash") or 0.0)
    if equity <= 0:
        return
    if st["start_equity"] is None:
        st["start_equity"] = equity
        st["peak_equity"] = equity
    if equity > float(st["peak_equity"]):
        st["peak_equity"] = equity
    pnl = equity - float(st["start_equity"])
    peak_pnl = float(st["peak_equity"]) - float(st["start_equity"])

    positions: dict[str, dict[str, float]] = {}
    for p in pos_doc.get("items") or []:
        qty = float(p.get("qty") or 0.0)
        if qty > 0:
            positions[str(p["symbol"])] = {
                "qty": qty,
                "avg_entry": float(p.get("avg_entry_price") or 0.0),
                "mv": float(p.get("market_value") or 0.0),
            }

    # End-of-day flatten or profit lock
    end_flatten = mins >= 20 * 60 + 48
    stop_lock = (peak_pnl >= 200.0 and pnl <= peak_pnl * 0.75) or (pnl <= -400.0)
    if (end_flatten or stop_lock) and positions:
        for sym, pos in positions.items():
            qstr = f"{pos['qty']:.4f}".rstrip("0").rstrip(".")
            if float(qstr) > 0:
                place_order(api_key, commit8, st, state_path, {"symbol": sym, "side": "sell", "qty": qstr})
                st["entries"].pop(sym, None)
        if stop_lock:
            st["locked_out"] = True
        save_state(state_path, st)
        log(f"FLATTENED reason={'eod' if end_flatten else 'lock'} pnl={pnl:+.2f}")
        return

    mppm = projected_mppm_gamma10(float(st["start_equity"]), equity)
    log(f"tick seq={st['seq']} eq={equity:.2f} pnl={pnl:+.2f} peak={peak_pnl:+.2f} mppm10={mppm:+.4f} cash={cash:.2f} pos={list(positions.keys())}")
    if st.get("locked_out") or end_flatten:
        return

    bars_map: dict[str, list[float]] = {}
    for sym in SYMBOLS:
        try:
            b = fetch_bars(sym)
            if len(b) >= 15:
                bars_map[sym] = b
        except Exception:
            pass

    # Manage open positions
    for sym, pos in list(positions.items()):
        bars = bars_map.get(sym)
        if not bars:
            continue
        px = bars[-1]
        meta = st["entries"].setdefault(sym, {"entry_px": pos["avg_entry"] or px, "high_px": px, "ts": now})
        entry_px = float(meta["entry_px"])
        high_px = max(float(meta["high_px"]), px)
        meta["high_px"] = high_px
        ret = px / entry_px - 1.0
        dd = px / high_px - 1.0
        if ret <= -0.0055 or ret >= 0.010 or (ret >= 0.0028 and dd <= -0.0020):
            qstr = f"{pos['qty']:.4f}".rstrip("0").rstrip(".")
            if float(qstr) > 0:
                place_order(api_key, commit8, st, state_path, {"symbol": sym, "side": "sell", "qty": qstr})
                st["entries"].pop(sym, None)
                st["cooldown_until"][sym] = now + 300.0
                positions.pop(sym, None)
                log(f"EXIT {sym} ret={ret*100:.2f}%")

    # Ensure >=10 fills activity floor early on SPY/QQQ
    if st["seq"] < 5 and "SPY" not in positions and "SPY" in bars_map and cash > 5000.0:
        place_order(api_key, commit8, st, state_path, {"symbol": "SPY", "side": "buy", "notional": "2500.00"})
        st["entries"]["SPY"] = {"entry_px": bars_map["SPY"][-1], "high_px": bars_map["SPY"][-1], "ts": now}
        save_state(state_path, st)
        return

    # Enter top trend-following momentum names
    gross = sum(p["mv"] for p in positions.values())
    max_gross = equity * 0.72
    if len(positions) < 4 and gross < max_gross * 0.9:
        cands = []
        for sym, bars in bars_map.items():
            if sym in positions or now < float(st["cooldown_until"].get(sym, 0.0)):
                continue
            fast = ema(bars[-8:], 3)
            slow = ema(bars[-25:], 12)
            trend = (fast - slow) / slow
            ret10 = bars[-1] / bars[-10] - 1.0
            rets = [bars[i] / bars[i - 1] - 1.0 for i in range(max(1, len(bars) - 20), len(bars))]
            vol = max(0.0005, math.sqrt(sum(r * r for r in rets) / max(1, len(rets))))
            if trend > 0.0006 and 0.0006 < ret10 < 0.012:
                score = (trend + ret10 * 0.5) / vol
                if score > 0.8:
                    cands.append((score, sym, bars[-1], vol))
        cands.sort(reverse=True)
        for score, sym, px, vol in cands:
            if len(positions) >= 4 or gross >= max_gross:
                break
            frac = min(0.22, max(0.10, 0.0014 / vol))
            notional = min(equity * frac, max_gross - gross, cash * 0.95)
            if notional < 1500.0:
                continue
            place_order(api_key, commit8, st, state_path, {"symbol": sym, "side": "buy", "notional": f"{notional:.2f}"})
            st["entries"][sym] = {"entry_px": px, "high_px": px, "ts": now}
            positions[sym] = {"qty": notional / px, "mv": notional, "avg_entry": px}
            gross += notional
            cash -= notional
    save_state(state_path, st)


def main() -> int:
    api_key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    state_path = Path(os.environ.get("STATE_PATH", "state_stocks01.json")).resolve()
    poll_sec = max(20, int(os.environ.get("POLL_SEC", "60")))
    if not api_key or not COMMIT8_RE.match(commit8):
        raise RuntimeError("Missing CT_API_KEY or invalid RACE_COMMIT8")
    st = load_state(state_path)
    log(f"Starting meridian-equities bot commit8={commit8} seq={st['seq']} poll={poll_sec}s")
    while True:
        try:
            step(api_key, commit8, st, state_path)
        except Exception as exc:
            log(f"cycle error: {exc}")
        time.sleep(poll_sec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def install_signal_handlers(state_ref: dict[str, Any]) -> None:
    """Install SIGINT/SIGTERM handlers for clean shutdown without losing state."""
    import signal

    def _stop(signum: int, _frame: Any) -> None:
        log(f"Received signal {signum}; stopping cleanly after current cycle")
        state_ref["stop_requested"] = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)


def should_stop(state_ref: dict[str, Any]) -> bool:
    """Return True when graceful shutdown has been requested."""
    return bool(state_ref.get("stop_requested", False))


def self_test_mppm() -> dict[str, float]:
    """Quick deterministic sanity check for MPPM(gamma=10) projection math."""
    return {
        "flat": round(projected_mppm_gamma10(100000.0, 100000.0), 6),
        "plus_15bps": round(projected_mppm_gamma10(100000.0, 100150.0), 6),
        "minus_15bps": round(projected_mppm_gamma10(100000.0, 99850.0), 6),
    }
