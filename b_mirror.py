#!/usr/bin/env python3
"""مرآة تنفيذ صفقات المتداول B على حساب Alpaca الورقي للمكتب (H-BMIRROR، 4/12/2026).

لا يغيّر قرار B: يقرأ ai_trader_b_state.json بعد كل تشغيل، ويشتري ما فتحه B ويبيع ما أغلقه،
بأوامر سوق يومية في حساب المكتب الورقي (DESK_ALPACA_KEY/SECRET). ورقي فقط، يخرج دائماً بـ0.
الحالة والسجل في SPXBOT_DATA (خارج git).
تشغيل: python b_mirror.py
"""
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
STATE = os.path.join(DATA, "b_mirror_state.json")
LOG = os.path.join(DATA, "b_mirror_log.csv")
B_STATE = os.path.join(ROOT, "ai_trader_b_state.json")
API = "https://paper-api.alpaca.markets"   # ورقي فقط، ثابت في الكود
LOG_COLS = ["time", "b_id", "action", "symbol", "qty", "b_price", "order_id", "status", "fill_price", "note"]
MAX_QTY = 10
MAX_AGE_MIN = 30
ALLOWED = ("SPXW", "SPY")
OPTIONS = os.getenv("PLATFORM_OPTIONS_FILE", "/var/lib/spxbot-platform/options.json")
PREFIX = {"SPX": "SPXW", "SPY": "SPY"}


def load_options():
    """إعدادات المنصة (يكتبها المكتب). غيابها أو تلفها = الافتراضي."""
    d = {"enabled": True, "underlyings": ["SPX", "SPY"], "max_qty": MAX_QTY}
    try:
        o = json.load(open(OPTIONS, encoding="utf-8"))
        if isinstance(o.get("enabled"), bool):
            d["enabled"] = o["enabled"]
        u = [x for x in o.get("underlyings") or [] if x in PREFIX]
        if u:
            d["underlyings"] = u
        q = int(o.get("max_qty", MAX_QTY))
        if 1 <= q <= MAX_QTY:
            d["max_qty"] = q
    except Exception:  # noqa: BLE001
        pass
    return d


def occ(sym):
    """'SPXW  261202P07370000' → 'SPXW261202P07370000'."""
    return "".join(str(sym or "").split())


def allowed(sym, roots=ALLOWED):
    s = occ(sym)
    return any(s.startswith(a) and s[len(a):len(a) + 1].isdigit() for a in roots)


class Alpaca:
    def __init__(self, key, secret):
        self.h = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Content-Type": "application/json"}

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(API + path, data=data, headers=self.h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                return f.status, json.load(f)
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.load(e)
            except ValueError:
                return e.code, {"message": str(e)}

    def is_open(self):
        c, d = self.req("GET", "/v2/clock")
        return c == 200 and bool(d.get("is_open"))

    def position_qty(self, sym):
        c, d = self.req("GET", "/v2/positions/" + urllib.parse.quote(sym))
        return int(float(d.get("qty", 0))) if c == 200 else 0

    def order(self, sym, qty, side, cid):
        return self.req("POST", "/v2/orders", dict(symbol=sym, qty=str(qty), side=side, type="market",
                                                     time_in_force="day", client_order_id=cid))

    def by_cid(self, cid):
        return self.req("GET", "/v2/orders:by_client_order_id?client_order_id=" + urllib.parse.quote(cid))


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"open": {}, "done": [], "pending": []}


def save_state(st):
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def log(row):
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in LOG_COLS})


def _age_min(t, now):
    try:
        return (now - datetime.fromisoformat(t)).total_seconds() / 60
    except (TypeError, ValueError):
        return 1e9


def plan(bst, mst, now, opts=None):
    """قائمة الأوامر المطلوبة: (action, b_pos). لا اتصال بالشبكة هنا. الإيقاف يمنع الشراء فقط."""
    opts = opts or load_options()
    roots = tuple(PREFIX[u] for u in opts["underlyings"]) if opts["enabled"] else ()
    known = set(mst["open"]) | set(mst["done"])
    out = []
    for p in bst.get("positions") or []:
        if p["id"] in known or not roots or not allowed(p.get("symbol"), roots):
            continue
        if _age_min(p.get("time"), now) > MAX_AGE_MIN:
            continue
        out.append(("buy", p))
    still = {p["id"] for p in bst.get("positions") or []}
    for bid, m in mst["open"].items():
        if bid not in still:
            out.append(("sell", dict(m, id=bid)))
    return out


def step(api, bst, mst, now, opts=None):
    opts = opts or load_options()
    acts = plan(bst, mst, now, opts)
    if acts and not api.is_open():
        return acts, "market closed"
    for action, p in acts:
        sym = occ(p["symbol"])
        if action == "buy":
            qty = max(1, min(int(p.get("qty") or 1), opts["max_qty"], MAX_QTY))
            cid = "bm-" + p["id"]
            c, d = api.order(sym, qty, "buy", cid)
            ok = c in (200, 201)
            if ok:
                mst["open"][p["id"]] = dict(symbol=sym, qty=qty, buy_cid=cid, entry_b=p.get("entry"), time=p.get("time"))
                mst["pending"].append(cid)
            else:
                mst["done"].append(p["id"])   # لا نعيد المحاولة كل 5 دقائق
            log(dict(time=now.isoformat(timespec="seconds"), b_id=p["id"], action="شراء", symbol=sym, qty=qty,
                     b_price=p.get("entry"), order_id=d.get("id", ""), status=d.get("status", "") if ok else f"رفض {c}",
                     note="" if ok else str(d.get("message", ""))[:200]))
        else:
            closed = next((c for c in reversed(bst.get("closed") or []) if c.get("id") == p["id"]), {})
            held = api.position_qty(sym)
            qty = min(int(p.get("qty") or 0), held)
            mst["open"].pop(p["id"], None)
            mst["done"].append(p["id"])
            if qty <= 0:
                log(dict(time=now.isoformat(timespec="seconds"), b_id=p["id"], action="بيع", symbol=sym, qty=0,
                         b_price=closed.get("exit"), status="لا مركز", note="انتهى العقد أو لم يُنفَّذ الشراء"))
                continue
            cid = "bmx-" + p["id"]
            c, d = api.order(sym, qty, "sell", cid)
            ok = c in (200, 201)
            if ok:
                mst["pending"].append(cid)
            log(dict(time=now.isoformat(timespec="seconds"), b_id=p["id"], action="بيع", symbol=sym, qty=qty,
                     b_price=closed.get("exit"), order_id=d.get("id", ""), status=d.get("status", "") if ok else f"رفض {c}",
                     note=(closed.get("why") or "") if ok else str(d.get("message", ""))[:200]))
    return acts, "sent"


def reconcile(api, mst, now):
    left = []
    for cid in mst.get("pending", []):
        c, d = api.by_cid(cid)
        if c != 200:
            left.append(cid)
            continue
        st = d.get("status", "")
        if st in ("filled", "canceled", "expired", "rejected", "done_for_day"):
            log(dict(time=now.isoformat(timespec="seconds"), b_id=cid.split("-", 1)[1],
                     action="تعبئة" if st == "filled" else "حالة", symbol=d.get("symbol", ""),
                     qty=d.get("filled_qty", ""), order_id=d.get("id", ""), status=st,
                     fill_price=d.get("filled_avg_price") or "", note=d.get("side", "")))
        else:
            left.append(cid)
    mst["pending"] = left


def main(argv):
    try:
        key, sec = os.getenv("DESK_ALPACA_KEY"), os.getenv("DESK_ALPACA_SECRET")
        if not key or not sec:
            print("b_mirror: no DESK_ALPACA keys, skip")
            return 0
        bst = json.load(open(B_STATE, encoding="utf-8"))
        mst = load_state()
        now = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-5)))
        api = Alpaca(key, sec)
        acts, why = step(api, bst, mst, now)
        reconcile(api, mst, now)
        mst["done"] = mst["done"][-500:]
        save_state(mst)
        print(f"b_mirror: {len(acts)} actions ({why}), pending {len(mst['pending'])}")
    except Exception as e:  # noqa: BLE001
        print("b_mirror failed:", type(e).__name__, e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
