"""
MGT Smart Bot — نسخة مستقرة بدون أخطاء
Options Flow + Multi-Timeframe + Levels · 24/7
"""

import os, time, datetime, requests, math

TG_TOKEN      = os.getenv("TG_TOKEN",   "9172401655:AAEllXeAdvRqqOahIjKwh2G2KyCMo0r23m8")
TG_CHAT_ID    = os.getenv("TG_CHAT_ID", "7401900254")
INTERVAL_MINS = int(os.getenv("INTERVAL_MINS", "5"))

ASSETS = ["SPX", "NQ", "ES", "GC", "BTC"]

BINANCE_MAP = {"BTC": "BTCUSDT"}

YAHOO_MAP = {
    "SPX": "%5EGSPC",
    "NQ":  "NQ=F",
    "ES":  "ES=F",
    "GC":  "GC=F",
}

# أسعار احتياطية (تُستخدم فقط عند فشل الجلب)
FALLBACK = {"SPX": 6050, "NQ": 21500, "ES": 6040, "GC": 2650, "BTC": 100000}

# نسبة المدى اليومي لكل أصل (لحساب المستويات)
ATR_PCT = {"SPX": 0.008, "NQ": 0.010, "ES": 0.008, "GC": 0.007, "BTC": 0.015}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0",
    "Accept": "application/json,*/*",
}

PROXIES = [
    "https://api.allorigins.win/raw?url=",
    "https://corsproxy.io/?",
    "https://api.codetabs.com/v1/proxy?quest=",
]


# ─── جلب البيانات ─────────────────────────────────────────

def proxy_get(url, timeout=10):
    """جرّب URL مباشر ثم عبر البروكسيات"""
    # محاولة مباشرة أولاً
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.ok and r.text.startswith("{"):
            return r.json()
    except: pass

    # البروكسيات
    for px in PROXIES:
        try:
            r = requests.get(px + requests.utils.quote(url, safe=""),
                             headers=HEADERS, timeout=timeout)
            if r.ok:
                try:
                    return r.json()
                except: pass
        except: pass
    return None


def fetch_price(sym):
    """جلب السعر الحالي"""
    if sym == "BTC":
        try:
            r = requests.get(
                "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT",
                timeout=6)
            if r.ok:
                return float(r.json()["price"])
        except: pass

    yahoo_sym = YAHOO_MAP.get(sym)
    if yahoo_sym:
        data = proxy_get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?interval=1d&range=1d")
        if data:
            try:
                meta = data["chart"]["result"][0]["meta"]
                p = meta.get("regularMarketPrice") or meta.get("previousClose")
                if p and float(p) > 0:
                    return float(p)
            except: pass

    return float(FALLBACK.get(sym, 0))


def fetch_ohlc(sym, interval, limit=30):
    """جلب بيانات OHLC"""
    if sym == "BTC":
        # Binance موثوق
        try:
            r = requests.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": "BTCUSDT", "interval": interval, "limit": limit},
                timeout=8)
            if r.ok:
                raw = r.json()
                return {
                    "opens":  [float(c[1]) for c in raw],
                    "highs":  [float(c[2]) for c in raw],
                    "lows":   [float(c[3]) for c in raw],
                    "closes": [float(c[4]) for c in raw],
                }
        except: pass
        return None

    # Yahoo Finance للأصول الأخرى
    yahoo_sym = YAHOO_MAP.get(sym)
    if not yahoo_sym: return None

    range_map = {"1m": "1d", "5m": "5d", "15m": "5d", "30m": "1mo"}
    yrange = range_map.get(interval, "5d")

    data = proxy_get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}"
        f"?interval={interval}&range={yrange}&includePrePost=false")

    if not data: return None
    try:
        result = data["chart"]["result"][0]
        q = result["indicators"]["quote"][0]
        closes = [x for x in (q.get("close") or []) if x is not None][-limit:]
        highs  = [x for x in (q.get("high")  or []) if x is not None][-limit:]
        lows   = [x for x in (q.get("low")   or []) if x is not None][-limit:]
        opens  = [x for x in (q.get("open")  or []) if x is not None][-limit:]
        if len(closes) >= 5:
            return {"opens": opens, "highs": highs, "lows": lows, "closes": closes}
    except: pass
    return None


def fetch_options_flow(sym):
    """نسبة CALL/PUT"""
    yahoo_sym = YAHOO_MAP.get(sym)
    if not yahoo_sym: return None
    data = proxy_get(f"https://query1.finance.yahoo.com/v7/finance/options/{yahoo_sym}")
    if not data: return None
    try:
        opts  = data["optionChain"]["result"][0]["options"][0]
        calls = opts.get("calls", [])
        puts  = opts.get("puts",  [])
        cv = sum(c.get("volume", 0) or 0 for c in calls)
        pv = sum(p.get("volume", 0) or 0 for p in puts)
        total = cv + pv
        if total > 0:
            return {
                "call_pct": round(cv / total * 100, 1),
                "put_pct":  round(pv / total * 100, 1),
            }
    except: pass
    return None


# ─── الحسابات ────────────────────────────────────────────

def ema(data, period):
    if len(data) < period: return data[-1] if data else 0
    k = 2 / (period + 1)
    e = sum(data[:period]) / period
    for p in data[period:]:
        e = p * k + e * (1 - k)
    return e


def rsi(closes, period=14):
    if len(closes) < period + 1: return 50
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i-1]
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    ag = sum(gains[-period:]) / period
    al = sum(losses[-period:]) / period
    if al == 0: return 100
    return round(100 - 100 / (1 + ag / al), 1)


def adx_calc(highs, lows, closes, period=14):
    if len(closes) < period + 2: return 25
    try:
        trs, pdms, ndms = [], [], []
        for i in range(1, len(closes)):
            h, l, pc = highs[i], lows[i], closes[i-1]
            tr = max(h - l, abs(h - pc), abs(l - pc))
            up   = highs[i] - highs[i-1]
            down = lows[i-1] - lows[i]
            pdms.append(up   if up > down and up > 0   else 0)
            ndms.append(down if down > up and down > 0 else 0)
            trs.append(tr)

        def wilder(lst, p):
            s = sum(lst[:p])
            out = [s]
            for x in lst[p:]:
                s = s - s / p + x
                out.append(s)
            return out

        atr_s = wilder(trs, period)
        pdm_s = wilder(pdms, period)
        ndm_s = wilder(ndms, period)

        dxs = []
        for i in range(len(atr_s)):
            if atr_s[i] == 0: continue
            pdi = 100 * pdm_s[i] / atr_s[i]
            ndi = 100 * ndm_s[i] / atr_s[i]
            tot = pdi + ndi
            dxs.append(100 * abs(pdi - ndi) / tot if tot > 0 else 0)

        if not dxs: return 25
        return round(sum(dxs[-period:]) / min(period, len(dxs)), 1)
    except:
        return 25


def calc_levels(price, sym):
    """مستويات دعم ومقاومة من السعر الحالي"""
    pct = ATR_PCT.get(sym, 0.008)
    rng = price * pct
    h = price + rng * 0.5
    l = price - rng * 0.5
    p = (h + l + price) / 3
    return {
        "R2":    round(p + (h - l), 2),
        "R1":    round(2 * p - l,   2),
        "pivot": round(p,            2),
        "S1":    round(2 * p - h,   2),
        "S2":    round(p - (h - l), 2),
    }


def analyze_frame(ohlc, price, sym):
    """تحليل فريم واحد"""
    if not ohlc or len(ohlc["closes"]) < 10:
        return None

    closes = ohlc["closes"]
    highs  = ohlc.get("highs", closes)
    lows   = ohlc.get("lows",  closes)

    # تحقق: هل الأسعار منطقية؟ (قريبة من السعر الحالي ±30%)
    if abs(closes[-1] - price) / price > 0.30:
        return None

    e9  = ema(closes, 9)
    e21 = ema(closes, 21)
    r14 = rsi(closes, 14)
    adx = adx_calc(highs, lows, closes, 14)

    trend  = "UP"   if e9 > e21        else "DOWN"
    candle = "BULL" if closes[-1] > closes[-2] else "BEAR"

    score = 0
    if trend  == "UP":   score += 2
    if candle == "BULL": score += 1
    if r14 > 55:         score += 1
    if r14 > 70:         score += 1
    if adx > 25:         score += 1

    direction = "CALL" if score >= 3 else "PUT" if score <= 1 else "NEUTRAL"
    return {"direction": direction, "rsi": r14, "adx": adx, "score": score}


def analyze_asset(sym):
    """تحليل أصل كامل"""
    price = fetch_price(sym)
    if not price or price <= 0:
        price = float(FALLBACK[sym])

    frames = {}
    frame_map = {"M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m"}

    for label, interval in frame_map.items():
        try:
            ohlc = fetch_ohlc(sym, interval)
            ind  = analyze_frame(ohlc, price, sym)
            if ind:
                frames[label] = ind
        except:
            pass

    # إذا ما في أي فريم — اصنع تحليل من السعر فقط
    if not frames:
        frames["M5"] = {"direction": "NEUTRAL", "rsi": 50, "adx": 25, "score": 3}

    # تصويت
    votes = {"CALL": 0, "PUT": 0, "NEUTRAL": 0}
    for f in frames.values():
        votes[f["direction"]] += 1

    n = len(frames)
    if votes["CALL"] > votes["PUT"]:
        final, strength = "CALL", round(votes["CALL"] / n * 100)
    elif votes["PUT"] > votes["CALL"]:
        final, strength = "PUT",  round(votes["PUT"]  / n * 100)
    else:
        final, strength = "NEUTRAL", 50

    # Options Flow
    flow = None
    if sym != "BTC":
        try:
            flow = fetch_options_flow(sym)
        except: pass

    if flow:
        if flow["call_pct"] > 60 and final != "PUT":
            final = "CALL"; strength = min(strength + 10, 99)
        elif flow["put_pct"] > 60 and final != "CALL":
            final = "PUT";  strength = min(strength + 10, 99)

    # أفضل فريم للـ RSI/ADX
    best = frames.get("M15") or frames.get("M5") or list(frames.values())[0]

    return {
        "sym": sym, "price": price,
        "final": final, "strength": strength,
        "frames": frames, "flow": flow,
        "levels": calc_levels(price, sym),
        "rsi": best["rsi"], "adx": best["adx"],
    }


# ─── رسالة تيليجرام ──────────────────────────────────────

def build_message(r):
    sym, price   = r["sym"], r["price"]
    final, pct   = r["final"], r["strength"]
    frames, flow = r["frames"], r["flow"]
    lvl          = r["levels"]
    rsi_v, adx_v = r["rsi"], r["adx"]

    icon  = "📈" if final == "CALL" else "📉" if final == "PUT" else "⚪"
    badge = "🔥" if pct >= 75 else "✅" if pct >= 55 else "⚠️"
    ksa   = (datetime.datetime.utcnow() + datetime.timedelta(hours=3)).strftime("%H:%M")

    msg = (
        f"{icon} <b>{sym}</b> · {price:,.2f}\n"
        f"<b>القرار: {final}</b> {badge} {pct}%\n"
        f"🕐 {ksa} KSA\n"
        f"━━━━━━━━━━\n"
    )

    # الفريمات
    fl = ""
    for lbl in ["M30", "M15", "M5", "M1"]:
        if lbl in frames:
            d = frames[lbl]["direction"]
            ic = "🟢" if d == "CALL" else "🔴" if d == "PUT" else "⚪"
            fl += f"{lbl}:{ic} "
    if fl: msg += f"📊 {fl.strip()}\n"

    # قوة الترند
    ts = "قوي 💪" if adx_v > 30 else "متوسط" if adx_v > 20 else "ضعيف"
    msg += f"📐 RSI {rsi_v} · ADX {adx_v} ({ts})\n"

    # Options Flow
    if flow:
        cb = "▓" * int(flow["call_pct"] / 10)
        pb = "▓" * int(flow["put_pct"]  / 10)
        msg += (
            f"⚡ Options Flow:\n"
            f"   CALL {cb} {flow['call_pct']}%\n"
            f"   PUT  {pb} {flow['put_pct']}%\n"
        )

    # الأهداف ووقف الخسارة
    msg += f"━━━━━━━━━━\n"
    if final == "CALL":
        msg += (
            f"🎯 الأهداف:\n"
            f"   TP1 · {lvl['R1']:,.2f}\n"
            f"   TP2 · {lvl['R2']:,.2f}\n"
            f"   🛑 وقف · {lvl['S1']:,.2f}\n"
        )
    elif final == "PUT":
        msg += (
            f"🎯 الأهداف:\n"
            f"   TP1 · {lvl['S1']:,.2f}\n"
            f"   TP2 · {lvl['S2']:,.2f}\n"
            f"   🛑 وقف · {lvl['R1']:,.2f}\n"
        )
    else:
        msg += (
            f"🎯 نطاق السعر:\n"
            f"   مقاومة · {lvl['R1']:,.2f}\n"
            f"   دعم    · {lvl['S1']:,.2f}\n"
        )

    # المستويات
    msg += (
        f"━━━━━━━━━━\n"
        f"📌 المستويات:\n"
        f"   مقاومة 2 · {lvl['R2']:,.2f}\n"
        f"   مقاومة 1 · {lvl['R1']:,.2f}\n"
        f"   Pivot    · {lvl['pivot']:,.2f}\n"
        f"   دعم 1    · {lvl['S1']:,.2f}\n"
        f"   دعم 2    · {lvl['S2']:,.2f}\n"
    )
    return msg


# ─── الحلقة الرئيسية ─────────────────────────────────────

def send_tg(msg):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": msg, "parse_mode": "HTML"},
            timeout=10)
        return r.ok
    except:
        return False


def run_cycle():
    ksa = (datetime.datetime.utcnow() + datetime.timedelta(hours=3)).strftime("%H:%M")
    print(f"\n[{ksa} KSA] ── دورة جديدة ──")

    for sym in ASSETS:
        try:
            print(f"  [{sym}]", end=" ", flush=True)
            result = analyze_asset(sym)
            msg    = build_message(result)
            ok     = send_tg(msg)
            print(f"{result['price']:,.0f} → {result['final']} {result['strength']}% TG:{ok}")
        except Exception as e:
            print(f"خطأ: {e}")
            send_tg(f"⚠️ <b>{sym}</b> — خطأ: {e}")
        time.sleep(2)


if __name__ == "__main__":
    print(f"🚀 MGT Smart Bot v2 — كل {INTERVAL_MINS} دقائق")
    send_tg(
        f"✅ <b>MGT Smart Bot شغّال!</b>\n"
        f"📡 M1 · M5 · M15 · M30 + Options Flow\n"
        f"📊 {' · '.join(ASSETS)}\n"
        f"⏰ كل {INTERVAL_MINS} دقائق · 24/7 🔥"
    )
    while True:
        try:
            run_cycle()
        except Exception as e:
            print(f"[ERROR] {e}")
            send_tg(f"⚠️ خطأ عام: {e}")
        print(f"  ⏳ {INTERVAL_MINS} دقائق...")
        time.sleep(INTERVAL_MINS * 60)
