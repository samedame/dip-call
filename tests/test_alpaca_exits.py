"""Alpaca feed and missed-exit handling (added 2026-12-09 after the Cboe chain stopped answering and three positions froze)."""
import datetime as dt

from bot import chain as chainmod, ledger, nyse, run
from tests.conftest import load_bars, weak_last, add_day, make_svc, et

D = dt.date


def cfg(tmp):
    return run.Config(root=str(tmp), dry=False)


def bars_through(bars, end, close=705.0):
    d = bars["date"][-1]
    while True:
        d = nyse.add_sessions(d, 1)
        if d > end:
            return bars
        bars = add_day(bars, d, close, close + 3, close - 3, close)


def open_positions(tmp, chain_rows):
    bars = weak_last(load_bars())
    run.run_alert(make_svc(et(2026, 11, 12, 15, 50), bars, chain_rows), cfg(tmp))
    pos = ledger.load_state(str(tmp))["positions"]
    assert pos
    return bars, pos


def failing_chain():
    raise RuntimeError("Cboe chain fetch failed: 403")


def test_expired_positions_settle_without_a_chain(tmp_path, chain_rows, capsys):
    bars, pos = open_positions(tmp_path, chain_rows)
    today = D(2026, 12, 7)
    assert all(D.fromisoformat(p["expiry"]) < today for p in pos.values())
    b = bars_through(bars, today)
    svc = make_svc(et(2026, 12, 7, 15, 50), b, chain_rows)
    svc.chain = failing_chain
    first = sorted(pos.values(), key=lambda p: p["rule"])[0]
    svc.settle = lambda occ, day: 0.33 if occ == first["occ"] else None
    assert run.run_alert(svc, cfg(tmp_path)) == "ok"
    out = capsys.readouterr().out
    assert ledger.load_state(str(tmp_path))["positions"] == {}, "every expired position must be closed"
    tr = {t["rule"]: t for t in ledger.read_trades(str(tmp_path))}
    assert set(tr) == set(pos)
    t1 = tr[first["rule"]]
    assert float(t1["bid_out"]) == 0.33 and "Alpaca close on planned exit" in t1["source_out"] and t1["exit_date"] == first["exit_date_plan"]
    for rid, t in tr.items():
        assert t["late"] == "1"
        if rid != first["rule"]:
            assert "intrinsic at expiry" in t["source_out"] and t["exit_date"] == t["expiry"]
            spot = float(t["spot_out"])
            assert float(t["bid_out"]) == max(0.0, round(spot - float(t["strike"]), 4))
    assert "settled at" in out and "Option chain unavailable" in out


def test_unexpired_due_position_without_quote_is_kept_and_flagged(tmp_path, chain_rows, capsys):
    bars, pos = open_positions(tmp_path, chain_rows)
    today = D(2026, 11, 17)
    b = bars_through(bars, today)
    svc = make_svc(et(2026, 11, 17, 15, 50), b, chain_rows)
    svc.chain = failing_chain
    svc.quote = lambda occ: None
    run.run_alert(svc, cfg(tmp_path))
    out = capsys.readouterr().out
    kept = ledger.load_state(str(tmp_path))["positions"]
    due_unexpired = {r for r, p in pos.items() if p["exit_date_plan"] <= str(today) and p["expiry"] >= str(today)}
    assert due_unexpired and due_unexpired <= set(kept)
    assert "EXIT NOT PRICED" in out


def test_unexpired_due_position_uses_single_contract_quote(tmp_path, chain_rows):
    bars, pos = open_positions(tmp_path, chain_rows)
    today = D(2026, 11, 17)
    b = bars_through(bars, today)
    svc = make_svc(et(2026, 11, 17, 15, 50), b, chain_rows)
    svc.chain = failing_chain
    svc.quote = lambda occ: dict(occ=occ, bid=0.21, ask=0.25, source="alpaca-indicative")
    run.run_alert(svc, cfg(tmp_path))
    tr = ledger.read_trades(str(tmp_path))
    assert tr and all(t["source_out"] == "alpaca-indicative" and float(t["bid_out"]) == 0.21 for t in tr)


def test_alpaca_rows_are_used_and_labelled(tmp_path, chain_rows):
    spot, rows = chain_rows
    rows = [dict(r, source="alpaca-indicative") for r in rows]
    run.run_alert(make_svc(et(2026, 11, 12, 15, 50), weak_last(load_bars()), (spot, rows)), cfg(tmp_path))
    pos = ledger.load_state(str(tmp_path))["positions"]
    assert pos and all(p["source_in"] == "alpaca-indicative" for p in pos.values())


def test_fetch_chain_prefers_alpaca_then_cboe(monkeypatch):
    monkeypatch.setattr(chainmod.alp, "have_keys", lambda: True)
    monkeypatch.setattr(chainmod, "fetch_alpaca", lambda root: (1.0, [dict(source="alpaca-indicative")]))
    monkeypatch.setattr(chainmod, "fetch_cboe", lambda root: (2.0, [dict(source="cboe")]))
    assert chainmod.fetch_chain("SPY")[0] == 1.0

    def bad(root): raise RuntimeError("401")
    monkeypatch.setattr(chainmod, "fetch_alpaca", bad)
    assert chainmod.fetch_chain("SPY")[0] == 2.0

    def bad2(root): raise RuntimeError("Cboe chain fetch failed: 403")
    monkeypatch.setattr(chainmod, "fetch_cboe", bad2)
    try:
        chainmod.fetch_chain("SPY")
        assert False
    except RuntimeError as e:
        assert "Alpaca: 401" in str(e) and "403" in str(e)


def test_fetch_alpaca_maps_rows(monkeypatch):
    monkeypatch.setattr(chainmod.alp, "chain", lambda root, **kw: [
        dict(occ="SPY261218C00700000", root="SPY", exp=D(2026, 12, 18), cp="C", K=700.0, bid=1.0, ask=1.1, iv=0.2, delta=None,
             volume=5.0, source="alpaca-indicative"),
        dict(occ="SPYW261218C00700000", root="SPYW", exp=D(2026, 12, 18), cp="C", K=700.0, bid=1.0, ask=1.1, iv=0.2, delta=0.3,
             volume=5.0, source="alpaca-indicative")])
    monkeypatch.setattr(chainmod.alp, "stock_last", lambda s: 724.0)
    spot, rows = chainmod.fetch_alpaca("SPY", today=D(2026, 12, 9))
    assert spot == 724.0 and len(rows) == 1 and rows[0]["delta"] == 0.0 and rows[0]["source"] == "alpaca-indicative"
