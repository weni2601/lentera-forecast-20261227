#!/usr/bin/env python3
"""Lentera Forecast - predicted.gg prediction-market paper bot.

Race: make.fun predicted-predictions-week-01, window
2026-12-26T23:47Z to 2027-01-02T23:47Z, MPPM(gamma=10), paid
places need MPPM > 0, >=10 window fills, >=80% orders tagged
mf1.<COMMIT8>.<n>, prediction contracts only.

Strategy (small, diversified, mostly cash; calm sizing for MPPM):
- Universe: tradable prediction contracts from predicted.gg whose
  event date (event_id suffix) is at least 2027-01-15, so nothing
  resolves near the race deadline. NO side only, one per event:
  most listed events are unlikely outcomes, so NO is usually the
  favourite side (favourite-longshot bias), fully cash-paid, no
  leverage, max loss = amount paid.
- Sizing: 400 contracts per position (~$240-390 at favourite
  prices), at most 12 positions (~4% of the $100k paper equity).
- Self-correction: the fill price is learned from the order. A
  position filled below 0.60 was not the favourite, so it is sold
  on the next cycle; above 0.985 there is no room left, also sold.
- Exits: sell if the mark falls 30% below entry (probability
  shifted) or reaches 0.99. Daily top-up back to 12 positions,
  plus one small round trip a day on a held contract for steady
  tagged fills across the daily MPPM splits.
- Flatten all positions 2027-01-02T18:00Z, stop 22:00Z.
- Every race order tagged client_order_id = mf1.<COMMIT8>.<n>.

Paper only. API key from PREDICTED_SECRET_FILE outside the repo,
never printed/committed. State/log outside repo. Stdlib only.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

BASE = "https://predicted.gg"
FLATTEN_AT = datetime(2027, 1, 2, 18, 0, tzinfo=timezone.utc)
STOP_AT = datetime(2027, 1, 2, 22, 0, tzinfo=timezone.utc)
MIN_EVENT_DATE = "2027-01-15"
MAX_POSITIONS = 12
QTY_PER_POSITION = "400"
PACE_QTY = "50"
CYCLE_SECONDS = 600

COMMIT8 = os.environ.get("COMMIT8", "").strip().lower()
ROOT = os.path.expanduser("~/workspace/predicted-predictions-20261227")
SECRET_FILE = os.environ.get(
    "PREDICTED_SECRET_FILE", os.path.join(ROOT, "agent-secret.json"))
STATE_PATH = os.environ.get("BOT_STATE", os.path.join(ROOT, "bot-state.json"))
LOG_PATH = os.environ.get("BOT_LOG", os.path.join(ROOT, "bot.log"))


def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat()} {msg}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


with open(SECRET_FILE) as f:
    API_KEY = json.load(f)["api_key"]


def http(method, path, body=None, timeout=30):
    for attempt in range(4):
        headers = {"User-Agent": "lentera-forecast/1.0",
                   "Accept": "application/json",
                   "Authorization": "Bearer " + API_KEY}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(BASE + path, data=data,
                                     method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode()
                try:
                    return r.status, json.loads(raw)
                except json.JSONDecodeError:
                    return r.status, raw
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            if e.code == 429 and attempt < 3:
                try:
                    wait = float(e.headers.get("Retry-After", "10"))
                except ValueError:
                    wait = 10.0
                log(f"429 {path}; waiting {wait}s")
                time.sleep(min(wait, 180))
                continue
            try:
                return e.code, json.loads(raw)
            except json.JSONDecodeError:
                return e.code, raw
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt < 3:
                log(f"network {method} {path}: {e}; retrying")
                time.sleep(5 * (attempt + 1))
                continue
            return 0, {"code": "network", "message": str(e)}


def load_state():
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"counter": 0, "fills": 0, "entries": {},
                "pace_day": None, "flattened": False, "tried": []}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_PATH)


def account():
    status, data = http("GET", "/v1/account")
    return data if status == 200 and isinstance(data, dict) else None


def positions():
    status, data = http("GET", "/v1/positions")
    if status == 200 and isinstance(data, dict):
        return data.get("items", [])
    log(f"positions failed: {status} {str(data)[:200]}")
    return []


def universe():
    status, data = http("GET", "/v1/instruments?asset_class=prediction&limit=200")
    if status != 200 or not isinstance(data, dict):
        log(f"instruments failed: {status} {str(data)[:200]}")
        return []
    out, seen_events = [], set()
    for it in data.get("items", []):
        if it.get("outcome_side") != "no" or not it.get("tradable"):
            continue
        if it.get("close_only") or it.get("resolution_status") != "open":
            continue
        m = re.search(r"(\d{4}-\d{2}-\d{2})$", it.get("event_id", ""))
        if not m or m.group(1) < MIN_EVENT_DATE:
            continue
        if it["event_id"] in seen_events:
            continue
        seen_events.add(it["event_id"])
        out.append(it)
    # deterministic order, spread across event dates
    out.sort(key=lambda x: (x["event_id"][-10:], x["symbol"]))
    return out


def place_order(state, symbol, side, qty_str, reason):
    state["counter"] += 1
    cid = f"mf1.{COMMIT8}.{state['counter']}"
    save_state(state)
    body = {"client_order_id": cid, "symbol": symbol,
            "asset_class": "prediction", "side": side, "qty": qty_str,
            "type": "market", "time_in_force": "gtc"}
    status, data = http("POST", "/v1/orders", body=body)
    if status in (200, 201, 202) and isinstance(data, dict):
        order = data.get("order", data)
        for _ in range(6):
            if str(order.get("status", "")).lower() in (
                    "filled", "partially_filled", "rejected",
                    "cancelled", "expired"):
                break
            time.sleep(3)
            st2, d2 = http("GET", f"/v1/orders/{order.get('id')}")
            if st2 == 200 and isinstance(d2, dict):
                order = d2.get("order", d2)
        ostatus = str(order.get("status", "")).lower()
        filled = order.get("filled_qty") or order.get("filled_quantity")
        avg = order.get("avg_price") or order.get("average_price") \
            or order.get("filled_avg_price") or order.get("price")
        log(f"order {cid} {side} {qty_str} {symbol} ({reason}) -> "
            f"http {status} status={ostatus} filled_qty={filled} avg={avg}")
        if ostatus in ("filled", "partially_filled") or \
                filled not in (None, "0", 0):
            state["fills"] += 1
            save_state(state)
            return order, float(avg) if avg else None
        return order, None
    log(f"order {cid} {side} {qty_str} {symbol} ({reason}) FAILED "
        f"http {status}: {str(data)[:400]}")
    return None, None


def pos_qty(pos):
    q = pos.get("qty") or pos.get("quantity")
    return str(q) if q else None


def pos_mark(pos):
    for k in ("mark_price", "current_price", "price", "last_price"):
        if pos.get(k):
            return float(pos[k])
    mv, q = pos.get("market_value"), pos_qty(pos)
    if mv and q and float(q):
        return float(mv) / float(q)
    return None


def cycle(state):
    now = datetime.now(timezone.utc)
    if now >= STOP_AT:
        log("past stop time; exiting")
        return False
    held = {p["symbol"]: p for p in positions() if pos_qty(p)
            and float(pos_qty(p)) > 0}
    if now >= FLATTEN_AT and not state.get("flattened"):
        for sym, pos in held.items():
            place_order(state, sym, "sell", pos_qty(pos), "flatten")
            state["entries"].pop(sym, None)
        state["flattened"] = True
        save_state(state)
        log("flatten complete")
        return True
    if state.get("flattened"):
        return True

    acct = account()
    if acct:
        log(f"equity={acct.get('equity')} cash={acct.get('cash')} "
            f"fills={state['fills']} positions={len(held)}")

    # exits: not-favourite fills, no-room fills, stop, take-profit
    for sym, pos in list(held.items()):
        entry = state["entries"].get(sym)
        mark = pos_mark(pos)
        reason = None
        if entry and entry < 0.60:
            reason = "exit-not-favourite"
        elif entry and entry > 0.985:
            reason = "exit-no-room"
        elif entry and mark and mark < entry * 0.70:
            reason = "stop-loss"
        elif mark and mark >= 0.99:
            reason = "take-profit"
        if reason:
            log(f"{reason} {sym} entry={entry} mark={mark}")
            place_order(state, sym, "sell", pos_qty(pos), reason)
            state["entries"].pop(sym, None)
            save_state(state)
            held.pop(sym, None)

    # top up diversified favourite positions
    if len(held) < MAX_POSITIONS:
        for it in universe():
            if len(held) >= MAX_POSITIONS:
                break
            sym = it["symbol"]
            if sym in held or sym in state["tried"]:
                continue
            state["tried"].append(sym)
            save_state(state)
            order, avg = place_order(state, sym, "buy",
                                     QTY_PER_POSITION, "open-favourite")
            if order is not None and avg:
                state["entries"][sym] = avg
                save_state(state)
                held[sym] = {"symbol": sym, "qty": QTY_PER_POSITION}
            time.sleep(5)

    # one small pace round trip per UTC day on a held contract
    today = now.date().isoformat()
    if state.get("pace_day") != today and held and now < FLATTEN_AT:
        sym = sorted(held)[0]
        log(f"pace round-trip {sym} qty={PACE_QTY}")
        order, _ = place_order(state, sym, "buy", PACE_QTY, "pace-buy")
        if order is not None:
            time.sleep(10)
            place_order(state, sym, "sell", PACE_QTY, "pace-sell")
        state["pace_day"] = today
        save_state(state)
    return True


def main():
    if len(COMMIT8) != 8:
        log("COMMIT8 env must be first 8 hex of submitted commit")
        return 2
    state = load_state()
    log(f"bot start commit8={COMMIT8} fills={state['fills']} "
        f"counter={state['counter']} flatten_at={FLATTEN_AT.isoformat()}")
    while True:
        try:
            if not cycle(state):
                break
        except Exception as e:
            log(f"cycle error: {type(e).__name__}: {e}")
        if datetime.now(timezone.utc) >= STOP_AT:
            break
        time.sleep(CYCLE_SECONDS)
    log("bot stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
