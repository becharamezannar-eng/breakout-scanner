"""Edit your portfolio (reports/holdings.csv) from the phone app.

The app sends a list of changes through a GitHub run (mode "holdings"); each change is one of
  {"op": "add",    "t": "SHOP.TO", "shares": 10, "price": 152.30}             bought at a price
  {"op": "add",    "t": "SHOP.TO", "shares": 10, "date": "2026-03-02"}         bought on a date: price is looked up
  {"op": "edit",   "t": "QQC.TO",  "shares": 200, "price": 49.10}              replace shares and/or cost
  {"op": "remove", "t": "CRAK"}
"add" on a ticker you already own adds to it (cost becomes the weighted average). "edit" sets the numbers.
For a date, the price is that day's closing price; on a weekend or holiday, the last trading day before it
(and the message says which day was used).

Run:  python portfolio_edit.py --outdir reports            (changes come from the HOLDING environment variable)
      python portfolio_edit.py --selftest
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys

COLS = ["Ticker", "Name", "Shares", "AvgCost", "Currency", "Type", "Note", "TrendTicker"]
CAD_SUFFIX = (".TO", ".V", ".NE", ".CN")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.=^-]{0,14}$")


# ---------------------------------------------------------------- market data (replaceable in tests)
class YahooData:
    """Prices and names from Yahoo Finance (yfinance)."""

    def history(self, t, start, end):
        import yfinance as yf
        d = yf.Ticker(t).history(start=start.isoformat(), end=end.isoformat(), auto_adjust=False)
        if d is None or not len(d):
            return []
        return [(i.date(), float(c)) for i, c in zip(d.index, d["Close"]) if c == c]

    def info(self, t):
        import yfinance as yf
        out = {}
        tk = yf.Ticker(t)
        try:
            out["currency"] = (tk.fast_info.get("currency") or "").upper()
        except Exception:
            pass
        try:
            i = tk.info or {}
            out["name"] = i.get("longName") or i.get("shortName") or ""
            out["currency"] = out.get("currency") or (i.get("currency") or "").upper()
        except Exception:
            pass
        return out


def today_et():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Toronto")).date()
    except Exception:
        return dt.date.today()


def _recent(src, t, today):
    return src.history(t, today - dt.timedelta(days=12), today + dt.timedelta(days=1))


def resolve_ticker(src, t, today):
    """The ticker as typed if Yahoo knows it; with no suffix, also try Toronto (.TO), NEO CDRs (.NE) and the
    Venture exchange (.V). Returns (ticker, note) or (None, error)."""
    t = t.strip().upper().replace(" ", "")
    if not TICKER_RE.match(t):
        return None, f"'{t}' doesn't look like a ticker (e.g. SHOP.TO or NVDA)."
    cands = [t] if "." in t else [t, t + ".TO", t + ".NE", t + ".V"]
    errors = 0
    for c in cands:
        try:
            if _recent(src, c, today):
                return c, ("" if c == t else f"{t} wasn't found on its own, so {c} was used.")
        except Exception:
            errors += 1
    if errors == len(cands):
        return None, f"{t}: Yahoo Finance didn't answer, so nothing was saved. Try again in a few minutes."
    return None, f"No prices found for {t}" + ("" if "." in t else " (also tried .TO, .NE and .V)") + \
        ". Check the ticker: Canadian listings end in .TO, e.g. SHOP.TO."


def price_on(src, t, day):
    """Closing price on `day`, or the last trading day before it. Returns (price, day_used) or (None, error)."""
    rows = src.history(t, day - dt.timedelta(days=10), day + dt.timedelta(days=1))
    rows = [(d, c) for d, c in rows if d <= day]
    if not rows:
        return None, f"No price for {t} on or just before {day:%b %-d, %Y} (was it listed then?)."
    d, c = rows[-1]
    return round(c, 4), d


def _num(x):
    try:
        v = float(str(x).replace(",", "").strip())
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _fmt(x):
    return f"{x:,.4f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------- the edit itself
def apply_changes(holdings, changes, src, today=None):
    """holdings: list of dicts (COLS). Returns (new_holdings, results) where results is one
    {"ok": bool, "msg": str} per change. Invalid changes are skipped; valid ones still apply."""
    today = today or today_et()
    rows = [dict(h) for h in holdings]
    results = []
    for ch in changes:
        try:
            ok, msg = _apply_one(rows, ch, src, today)
        except Exception as e:                       # one bad change must not lose the others
            ok, msg = False, f"{ch.get('t', '?')}: couldn't be saved ({type(e).__name__}: {str(e)[:120]})."
        results.append(dict(ok=ok, msg=msg, t=str(ch.get("t", "")).upper()))
    return rows, results


def _find(rows, t):
    for i, r in enumerate(rows):
        if str(r.get("Ticker", "")).strip().upper() == t:
            return i
    return None


def _apply_one(rows, ch, src, today):
    op = str(ch.get("op", "")).lower()
    raw_t = str(ch.get("t", "")).strip().upper()
    if op not in ("add", "edit", "remove"):
        return False, f"Unknown change '{op}'."
    if not raw_t:
        return False, "No ticker given."

    if op == "remove":
        i = _find(rows, raw_t)
        if i is None:
            return False, f"{raw_t} isn't in your portfolio."
        rows.pop(i)
        return True, f"{raw_t} removed."

    shares = _num(ch.get("shares"))
    price = _num(ch.get("price"))
    date_s = str(ch.get("date") or "").strip()
    if shares is not None and shares <= 0:
        return False, f"{raw_t}: the number of shares must be more than 0."
    if price is not None and price <= 0:
        return False, f"{raw_t}: the price must be more than 0."
    if op == "add" and shares is None:
        return False, f"{raw_t}: enter the number of shares."
    if op == "add" and price is None and not date_s:
        return False, f"{raw_t}: enter the price you paid or the date you bought."

    # ticker: an existing holding is used as is; a new one is checked against Yahoo
    i = _find(rows, raw_t)
    note = ""
    if i is None:
        if op == "edit":
            return False, f"{raw_t} isn't in your portfolio (use Add)."
        t, note = resolve_ticker(src, raw_t, today)
        if t is None:
            return False, note
        i = _find(rows, t)                          # typed SHOP, already own SHOP.TO
    else:
        t = raw_t

    # price from the date if no price was typed
    how = ""
    if price is None and date_s:
        try:
            day = dt.date.fromisoformat(date_s)
        except ValueError:
            return False, f"{t}: '{date_s}' isn't a date (use YYYY-MM-DD)."
        if day > today:
            return False, f"{t}: {day:%b %-d, %Y} is in the future."
        if day < dt.date(1990, 1, 1):
            return False, f"{t}: that date is too far back."
        price, used = price_on(src, t, day)
        if price is None:
            return False, used
        how = (f" (closing price on {used:%b %-d, %Y})" if used == day else
               f" (market closed on {day:%b %-d, %Y}; used the close of {used:%a %b %-d})")

    if op == "edit":
        r = rows[i]
        if shares is None and price is None:
            return False, f"{t}: nothing to change (enter shares, a price or a date)."
        if shares is not None:
            r["Shares"] = _fmt(shares)
        if price is not None:
            r["AvgCost"] = _fmt(price)
        return True, (f"{t} updated: {_fmt(_num(r['Shares']))} shares at {_fmt(_num(r['AvgCost']))}{how}.")

    # add
    if i is not None:
        r = rows[i]
        old_sh, old_cost = _num(r.get("Shares")) or 0.0, _num(r.get("AvgCost")) or 0.0
        new_sh = old_sh + shares
        new_cost = (old_sh * old_cost + shares * price) / new_sh
        r["Shares"], r["AvgCost"] = _fmt(new_sh), _fmt(round(new_cost, 4))
        return True, (f"Added {_fmt(shares)} {t} at {_fmt(price)}{how}. You now have {_fmt(new_sh)} shares, "
                      f"average cost {new_cost:.2f}.")
    info = {}
    try:
        info = src.info(t) or {}
    except Exception:
        pass
    cur = info.get("currency") or ("CAD" if t.endswith(CAD_SUFFIX) else "USD")
    if cur not in ("CAD", "USD"):
        cur = "CAD" if t.endswith(CAD_SUFFIX) else "USD"
    bought = f"Bought {date_s}" if date_s else "Added from the app"
    rows.append(dict(Ticker=t, Name=info.get("name") or t, Shares=_fmt(shares), AvgCost=_fmt(price), Currency=cur,
                     Type="hold", Note=f"{bought} ({today.isoformat()})", TrendTicker=""))
    return True, (f"{note + ' ' if note else ''}Added {_fmt(shares)} {t} at {_fmt(price)} {cur}{how}.").strip()


# ---------------------------------------------------------------- files
def read_holdings(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{c: (r.get(c) or "") for c in COLS} for r in csv.DictReader(f)]


def write_holdings(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLS})


def parse_request(text):
    """The app sends {"id": "...", "changes": [...]} (a single change object is accepted too)."""
    req = json.loads(text or "{}")
    if isinstance(req, list):
        req = {"changes": req}
    elif "changes" not in req and "op" in req:
        req = {"id": req.get("id", ""), "dry": req.get("dry", False), "changes": [req]}
    changes = req.get("changes") or []
    if not isinstance(changes, list) or not changes:
        raise ValueError("no changes in the request")
    if len(changes) > 30:
        raise ValueError("too many changes at once (30 max)")
    return str(req.get("id", ""))[:40], changes, bool(req.get("dry"))


def log_result(path, req_id, results, when):
    try:
        with open(path) as f:
            log = json.load(f)
    except Exception:
        log = {"items": []}
    log["items"] = ([dict(id=req_id, when=when, results=results)] + log.get("items", []))[:25]
    with open(path, "w") as f:
        json.dump(log, f, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="reports")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest() else 1)
    path = os.path.join(a.outdir, "holdings.csv")
    log = os.path.join(a.outdir, "holdings_log.json")
    when = dt.datetime.now(dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    try:
        req_id, changes, dry = parse_request(os.environ.get("HOLDING", ""))
    except Exception as e:
        log_result(log, "", [dict(ok=False, msg=f"The request couldn't be read: {e}", t="")], when)
        print("Request unreadable:", e)
        return
    rows, results = apply_changes(read_holdings(path), changes, YahooData())
    if dry:                                          # a test: check everything, change nothing
        results = [dict(r, msg="(test only, nothing saved) " + r["msg"]) for r in results]
    elif any(r["ok"] for r in results):
        write_holdings(path, rows)
    log_result(log, req_id, results, when)
    for r in results:
        print(("OK   " if r["ok"] else "SKIP ") + r["msg"])


# ---------------------------------------------------------------- tests (no internet)
class FakeData:
    def __init__(self):
        # SHOP.TO trades Mon-Fri; Mar 7-8, 2026 is a weekend; Mar 9 a Monday
        self.px = {"SHOP.TO": {dt.date(2026, 3, 5): 150.0, dt.date(2026, 3, 6): 152.5, dt.date(2026, 3, 9): 155.0,
                               dt.date(2026, 12, 18): 210.0},
                   "VFV.TO": {dt.date(2026, 12, 17): 160.0, dt.date(2026, 12, 18): 161.0},
                   "NVDA": {dt.date(2026, 12, 18): 190.0}}
        self.calls = []

    def history(self, t, start, end):
        self.calls.append(t)
        return sorted((d, c) for d, c in self.px.get(t, {}).items() if start <= d < end)

    def info(self, t):
        return {"VFV.TO": {"name": "Vanguard S&P 500 Index ETF", "currency": "CAD"},
                "NVDA": {"name": "NVIDIA Corporation", "currency": "USD"}}.get(t, {})


def selftest():
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))
        ok &= bool(cond)

    today = dt.date(2026, 12, 20)
    base = [dict(Ticker="QQC.TO", Name="Invesco NASDAQ 100", Shares="216.8738", AvgCost="50.77", Currency="CAD",
                 Type="hold", Note="", TrendTicker=""),
            dict(Ticker="L.TO", Name="Loblaw", Shares="7.2068", AvgCost="69.38", Currency="CAD", Type="trade",
                 Note="Breakout trade", TrendTicker=""),
            dict(Ticker="SHOP.TO", Name="Shopify", Shares="10", AvgCost="140", Currency="CAD", Type="hold", Note="",
                 TrendTicker="")]
    src = FakeData()

    class Down(FakeData):
        def history(self, t, start, end):
            raise ConnectionError("no network")
    _, res = apply_changes(base, [{"op": "add", "t": "NVDA", "shares": 1, "price": 5}], Down(), today)
    check("Yahoo down: says try again (not 'check the ticker')", not res[0]["ok"] and "Try again" in res[0]["msg"], res)

    rows, res = apply_changes(base, [{"op": "add", "t": "nvda", "shares": 3, "price": 180}], src, today)
    n = rows[-1]
    check("add with a price", res[0]["ok"] and n["Ticker"] == "NVDA" and n["Shares"] == "3" and n["AvgCost"] == "180"
          and n["Currency"] == "USD" and n["Name"] == "NVIDIA Corporation" and n["Type"] == "hold", (res, n))

    rows, res = apply_changes(base, [{"op": "add", "t": "VFV", "shares": 5, "date": "2026-12-17"}], src, today)
    n = rows[-1]
    check("add with a date looks up that close; bare ticker finds .TO",
          res[0]["ok"] and n["Ticker"] == "VFV.TO" and n["AvgCost"] == "160" and n["Currency"] == "CAD"
          and "Dec 17, 2026" in res[0]["msg"] and "VFV.TO was used" in res[0]["msg"], (res, n))

    rows, res = apply_changes(base, [{"op": "add", "t": "SHOP.TO", "shares": 10, "date": "2026-03-08"}], src, today)
    r = rows[2]
    check("weekend date uses the Friday close, and adding averages the cost",
          res[0]["ok"] and r["Shares"] == "20" and r["AvgCost"] == "146.25" and "Fri Mar 6" in res[0]["msg"]
          and len(rows) == 3, (res, r))

    rows, res = apply_changes(base, [{"op": "edit", "t": "QQC.TO", "shares": 200, "price": 49.1}], src, today)
    check("edit replaces shares and cost, keeps the rest",
          res[0]["ok"] and rows[0]["Shares"] == "200" and rows[0]["AvgCost"] == "49.1" and rows[0]["Name"] ==
          "Invesco NASDAQ 100", (res, rows[0]))

    rows, res = apply_changes(base, [{"op": "edit", "t": "L.TO", "shares": 9}], src, today)
    check("edit shares only keeps the cost and the trade type",
          res[0]["ok"] and rows[1]["Shares"] == "9" and rows[1]["AvgCost"] == "69.38" and rows[1]["Type"] == "trade",
          (res, rows[1]))

    rows, res = apply_changes(base, [{"op": "remove", "t": "shop.to"}], src, today)
    check("remove", res[0]["ok"] and [x["Ticker"] for x in rows] == ["QQC.TO", "L.TO"], res)

    rows, res = apply_changes(base, [
        {"op": "add", "t": "ZZZZ", "shares": 1, "price": 5},                       # unknown ticker
        {"op": "add", "t": "NVDA", "shares": 1, "date": "2027-01-05"},              # future date
        {"op": "add", "t": "NVDA", "shares": 0, "price": 5},                        # zero shares
        {"op": "add", "t": "NVDA", "shares": 2},                                    # no price or date
        {"op": "edit", "t": "TSLA", "shares": 2},                                   # not owned
        {"op": "remove", "t": "TSLA"},                                              # not owned
        {"op": "add", "t": "NVDA", "shares": 1, "date": "03/02/2026"},              # bad date format
        {"op": "add", "t": "NVDA", "shares": 2, "price": 185}],                     # valid: still applied
        src, today)
    check("bad changes are refused with a reason, good ones still apply",
          [x["ok"] for x in res] == [False] * 7 + [True] and rows[-1]["Ticker"] == "NVDA"
          and "Check the ticker" in res[0]["msg"] and "future" in res[1]["msg"] and "more than 0" in res[2]["msg"]
          and "price you paid or the date" in res[3]["msg"] and "isn't in your portfolio" in res[4]["msg"]
          and "YYYY-MM-DD" in res[6]["msg"], [x["msg"] for x in res])

    rid, ch, dry = parse_request('{"id":"abc","changes":[{"op":"remove","t":"CRAK"}]}')
    rid2, ch2, dry2 = parse_request('{"op":"remove","t":"CRAK","id":"x","dry":true}')
    check("request parsing", rid == "abc" and ch[0]["t"] == "CRAK" and rid2 == "x" and len(ch2) == 1
          and not dry and dry2)

    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "holdings.csv")
        write_holdings(p, base)
        back = read_holdings(p)
        log_result(os.path.join(d, "holdings_log.json"), "abc", [dict(ok=True, msg="x", t="Q")], "now")
        lg = json.load(open(os.path.join(d, "holdings_log.json")))
        check("holdings.csv round trip and log", back == base and lg["items"][0]["id"] == "abc", back)

    print("PORTFOLIO EDIT SELFTEST", "PASSED" if ok else "FAILED")
    return ok


if __name__ == "__main__":
    main()
