"""Option quotes for contract selection and exits.

Order of sources (fetch_chain):
  1. Alpaca free market data (ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY): indicative bid/ask plus greeks. Indicative quotes are
     derived from OPRA, not actual exchange quotes, so every row carries source="alpaca-indicative".
  2. Cboe delayed chain (free, ~15 minutes late). Since about 2026-11-23 cdn.cboe.com redirects to a host that answers
     automated clients with a Cloudflare 403, so this is kept only in case it comes back.
Optional Tradier (TRADIER_TOKEN) still overrides the bid/ask of the picked contract when it answers.
"""
import datetime as dt
import re
import requests

from . import alpaca_options as alp

CBOE = "https://cdn.cboe.com/api/global/delayed_quotes/options/{}.json"
CHAIN_DAYS = 45   # rules use at most 10 sessions to expiry; open positions expire within ~3 weeks


def _alpaca_spot(root):
    try:
        return alp.stock_last(root)
    except Exception:  # noqa: BLE001 - fall back to Yahoo's last price
        from . import data
        return data.last_level(root)


def fetch_alpaca(root="SPY", today=None):
    """-> (spot, rows) in the same row format as parse_cboe, from Alpaca's option snapshots."""
    today = today or dt.date.today()
    rows = []
    for r in alp.chain(root, exp_gte=today, exp_lte=today + dt.timedelta(days=CHAIN_DAYS)):
        if r["root"] != root:
            continue
        rows.append(dict(occ=r["occ"], exp=r["exp"], cp=r["cp"], K=r["K"], bid=r["bid"], ask=r["ask"], iv=r["iv"] or 0.0,
                         delta=(r["delta"] if r["delta"] is not None else 0.0), oi=0.0, vol=r["volume"], source=r["source"]))
    if not rows:
        raise RuntimeError(f"Alpaca returned no {root} contracts")
    return float(_alpaca_spot(root)), rows


def fetch_chain(root="SPY"):
    """Alpaca first (if keys are set), then Cboe. Raises RuntimeError naming every failure."""
    errs = []
    if alp.have_keys():
        try:
            return fetch_alpaca(root)
        except Exception as e:  # noqa: BLE001
            errs.append(f"Alpaca: {e}")
    else:
        errs.append("Alpaca: no keys set")
    try:
        return fetch_cboe(root)
    except Exception as e:  # noqa: BLE001
        errs.append(str(e))
    raise RuntimeError("; ".join(errs))


def quote_contract(occ):
    """Current bid/ask for one contract from Alpaca, as a chain row, or None."""
    if not alp.have_keys():
        return None
    r = alp.snapshots([occ]).get(occ)
    if not r:
        return None
    return dict(occ=occ, exp=r["exp"], cp=r["cp"], K=r["K"], bid=r["bid"], ask=r["ask"], iv=r["iv"] or 0.0,
                delta=r["delta"] or 0.0, oi=0.0, vol=r["volume"], source=r["source"])


def settle_close(occ, day):
    """Historical closing trade price of a contract on `day` from Alpaca, or None."""
    if not alp.have_keys():
        return None
    try:
        return alp.daily_bar_close(occ, day)
    except Exception:  # noqa: BLE001
        return None
_OCC = re.compile(r"^SPY(\d{6})([CP])(\d{8})$")


def parse_cboe(payload, root="SPY"):
    """-> (spot, rows). rows: dict(occ, exp, cp, K, bid, ask, iv, delta, oi, vol). Non-standard roots (e.g. B1SPY) are ignored."""
    d = payload["data"]
    spot = d.get("current_price") or d.get("close")
    pat = re.compile(rf"^{root}(\d{{6}})([CP])(\d{{8}})$")
    rows = []
    for o in d["options"]:
        m = pat.match(o["option"])
        if not m:
            continue
        e = m.group(1)
        rows.append(dict(occ=o["option"], exp=dt.date(2000 + int(e[:2]), int(e[2:4]), int(e[4:6])), cp=m.group(2), K=int(m.group(3)) / 1000.0,
                         bid=float(o.get("bid") or 0), ask=float(o.get("ask") or 0), iv=float(o.get("iv") or 0), delta=float(o.get("delta") or 0),
                         oi=float(o.get("open_interest") or 0), vol=float(o.get("volume") or 0)))
    return float(spot), rows


def fetch_cboe(root="SPY"):
    last = None
    for _ in range(3):
        try:
            r = requests.get(CBOE.format(root), timeout=60)
            r.raise_for_status()
            return parse_cboe(r.json(), root)
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"Cboe chain fetch failed: {last}")


def tradier_base(env):
    return "https://sandbox.tradier.com/v1" if (env or "").lower() == "sandbox" else "https://api.tradier.com/v1"


def tradier_quotes(symbols, token, env=None):
    """Read-only quote endpoint. Returns {symbol: dict(bid, ask, last, iv, delta)}. Raises on HTTP errors."""
    r = requests.get(tradier_base(env) + "/markets/quotes", params={"symbols": ",".join(symbols), "greeks": "true"},
                     headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=30)
    r.raise_for_status()
    q = (r.json().get("quotes") or {}).get("quote")
    if q is None:
        return {}
    if isinstance(q, dict):
        q = [q]
    out = {}
    for x in q:
        g = x.get("greeks") or {}
        out[x["symbol"]] = dict(bid=float(x.get("bid") or 0), ask=float(x.get("ask") or 0), last=x.get("last"), iv=g.get("mid_iv"), delta=g.get("delta"))
    return out


def occ_symbol(root, exp, cp, K):
    return f"{root}{exp.strftime('%y%m%d')}{cp}{int(round(K * 1000)):08d}"
