"""جاما الأسهم لبوت الشركات (H-STOCKGEX، قرار المستخدم 15/12/2026 «نعم ابنها وأضفها كمعلومة»).

من سلاسل العقود التي يجلبها بوت الشركات أصلاً (yfinance: strike، openInterest، impliedVolatility؛ حتى 3 تواريخ):
صافي GEX (صانع السوق طويل الكول قصير البوت، كحساب خريطة SPX)، جدار الكول (أكبر OI فوق السعر)، جدار البوت
(أكبر OI تحته)، وخط التحول. معلومة في رسالة التوصية لا شرط دخول، وتُسجَّل في SPXBOT_DATA/stock_gamma/log.csv للقياس.
"""
import csv
import math
import os
from datetime import date

DIR = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "stock_gamma")
LOG = os.path.join(DIR, "log.csv")
BAND = 0.15            # سترايكات ضمن ±15% من السعر
MIN_OI = 5000          # أقل من هذا مجموع العقود المفتوحة = قراءة ضعيفة
COLS = ["time", "ticker", "side", "S", "net_m", "regime", "call_wall", "put_wall", "flip", "oi", "weak", "entry_strike", "need"]


def _gamma(S, K, T, iv):
    if S <= 0 or K <= 0 or T <= 0 or iv <= 0:
        return 0.0
    sd = iv * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sd * sd) / sd
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * sd)


def rows_from_chains(chains, S):
    """[(strike، C/P، oi، iv، T بالسنوات)] من سلاسل بوت الشركات [(exp، dte، calls، puts)]."""
    out = []
    for _exp, dte, calls, puts in chains or []:
        T = max(float(dte), 0.5) / 365
        for side, df in (("C", calls), ("P", puts)):
            if df is None or not len(df):
                continue
            for K, oi, iv in zip(df["strike"], df.get("openInterest", [0] * len(df)), df.get("impliedVolatility", [0] * len(df))):
                try:
                    K, oi, iv = float(K), float(oi or 0), float(iv or 0)
                except (TypeError, ValueError):
                    continue
                if oi != oi or iv != iv or oi <= 0 or abs(K / S - 1) > BAND:
                    continue
                out.append((K, side, oi, iv, T))
    return out


def net_at(rows, S):
    """صافي GEX بالملايين $ لكل 1% حركة عند سعر S."""
    t = 0.0
    for K, side, oi, iv, T in rows:
        g = _gamma(S, K, T, iv) * oi * 100 * S * S * 0.01
        t += g if side == "C" else -g
    return t / 1e6


def read(chains, S):
    """قراءة الجاما أو None. منطق صافٍ (بلا شبكة)."""
    if not S or S <= 0:
        return None
    rows = rows_from_chains(chains, S)
    if not rows:
        return None
    oi_c, oi_p = {}, {}
    for K, side, oi, _iv, _T in rows:
        d = oi_c if side == "C" else oi_p
        d[K] = d.get(K, 0.0) + oi
    up = {k: v for k, v in oi_c.items() if k > S}
    dn = {k: v for k, v in oi_p.items() if k < S}
    net = net_at(rows, S)
    grid = [S * (1 + i / 200) for i in range(-16, 17)]           # ±8% بخطوة 0.5%
    vals = [net_at(rows, x) for x in grid]
    cross = [(grid[i] + grid[i + 1]) / 2 for i in range(len(grid) - 1) if vals[i] * vals[i + 1] < 0]
    tot = sum(oi_c.values()) + sum(oi_p.values())
    return {"S": round(S, 2), "net_m": round(net, 2), "regime": "موجبة" if net > 0 else "سالبة",
            "call_wall": max(up, key=up.get) if up else None, "put_wall": max(dn, key=dn.get) if dn else None,
            "flip": round(min(cross, key=lambda x: abs(x - S)), 2) if cross else None,
            "oi": int(tot), "weak": tot < MIN_OI}


def _pct(x, S):
    return f"{(x / S - 1) * 100:+.1f}%"


def line(g, side=None, k=None):
    """سطر مختصر لرسالة التوصية (HTML بسيط) أو ''."""
    if not g:
        return ""
    S = g["S"]
    t = (f"🧲 <b>جاما السهم</b>: {g['regime']} {g['net_m']:+,.1f}M$ "
         + ("(هدوء وارتداد)" if g["regime"] == "موجبة" else "(حركة أقوى)"))
    if g.get("call_wall"):
        t += f" · جدار الكول {g['call_wall']:g} ({_pct(g['call_wall'], S)})"
    if g.get("put_wall"):
        t += f" · البوت {g['put_wall']:g} ({_pct(g['put_wall'], S)})"
    if g.get("weak"):
        t += " · قراءة ضعيفة"
    if k and side and k.get("need"):
        tgt = S * (1 + k["need"]) if side == "CALL" else S * (1 - k["need"])
        wall = g.get("call_wall") if side == "CALL" else g.get("put_wall")
        if wall and ((side == "CALL" and S < wall < tgt) or (side == "PUT" and tgt < wall < S)):
            t += f"\n⚠️ الجدار {wall:g} قبل نقطة التعادل {tgt:,.2f}: عائق محتمل"
    return t


def log(t_iso, ticker, side, g, k=None):
    """يسجل قراءة التوصية للقياس لاحقاً. لا يرمي."""
    if not g:
        return
    try:
        os.makedirs(DIR, exist_ok=True)
        new = not os.path.exists(LOG)
        with open(LOG, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(COLS)
            w.writerow([t_iso, ticker, side, g["S"], g["net_m"], g["regime"], g.get("call_wall"), g.get("put_wall"),
                        g.get("flip"), g["oi"], int(g["weak"]), (k or {}).get("strike"), (k or {}).get("need")])
    except Exception as e:  # noqa: BLE001
        print("تعذر تسجيل جاما السهم:", type(e).__name__, e)


if __name__ == "__main__":     # فحص يدوي: python stock_gamma.py NVDA
    import sys

    import yfinance as yf
    tk = sys.argv[1] if len(sys.argv) > 1 else "NVDA"
    t = yf.Ticker(tk)
    today = date.today()
    ch = []
    for e in (t.options or [])[:3]:
        c = t.option_chain(e)
        ch.append((e, (date.fromisoformat(e) - today).days, c.calls, c.puts))
    S = float(t.history(period="1d")["Close"].iloc[-1])
    g = read(ch, S)
    print(g)
    print(line(g, "CALL", {"need": 0.03}))
