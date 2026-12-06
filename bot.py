"""
MGT Smart Bot — Options Flow + Multi-Timeframe + Levels
تحليل متكامل · CALL/PUT · 24/7
"""

import os, time, json, datetime, requests, anthropic, re, math

CLAUDE_KEY    = os.getenv("CLAUDE_KEY", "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")
TG_TOKEN      = os.getenv("TG_TOKEN",   "9128904597:AAFyil1q5zXD1McM-WCZZX7P0dG97GUAeQk")
TG_CHAT_ID    = os.getenv("TG_CHAT_ID", "7401900254")
INTERVAL_MINS = int(os.getenv("INTERVAL_MINS", "5"))

ASSETS = ["SPX", "NQ", "ES", "GC", "BTC"]
BINANCE_MAP = {"BTC": "BTCUSDT"}
YAHOO_MAP   = {"SPX": "%5EGSPC", "NQ": "NQ=F", "ES": "ES=F", "GC": "GC=F"}
APPROX      = {"SPX": 6050, "NQ": 21500, "ES": 6040, "GC": 2650, "BTC": 100000}

PROXIES = [
    "https://api.allorigins.win/raw?url={}",
    "https://corsproxy.io/?{}",
    "https://api.codetabs.com/v1/proxy?quest={}",
]

claude_client = anthropic.Anthropic(api_key=CLAUDE_KEY)


# ─── جلب البيانات ─────────────────────────────────────────

def fetch_price(sym):
    sym = sym.upper()
    if sym in BINANCE_MAP:
        try:
            r = requests.get(
                f"https://api.binance.com/api/v3/ticker/price?symbol={BINANCE_MAP[sym]}",
                timeout=6
            )
            if r.ok:
                return float(r.json()["price"])
        except: pass

    yahoo_sym = YAHOO_MAP.get(sym, sym)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?interval=1d&range=2d"
    for proxy_tpl in PROXIES:
        try:
            proxy_url = proxy_tpl.format(requests.utils.quote(url, safe=""))
            r = requests.get(proxy_url, timeout=8)
            if not r.ok: continue
            data = r.json()
            meta = data["chart"]["result"][0]["meta"]
            price = meta.get("regularMarketPrice") or meta.get("previousClose")
            if price and price > 0:
                return float(price)
        except: continue
    return float(APPROX.get(sym, 0)) or None


def fetch_ohlc_binance(sym, interval, limit=50):
    pair = BINANCE_MAP.get(sym)
    if not pair: return None
    try:
        r = requests.get(
            "https://api.binance.com/api/v3/klines",
            params={"symbol": pair, "interval": interval, "limit": limit},
            timeout=8
        )
        if not r.ok: return None
        raw = r.json()
        return {
            "opens":  [float(c[1]) for c in raw],
            "highs":  [float(c[2]) for c in raw],
            "lows":   [float(c[3]) for c in raw],
            "closes": [float(c[4]) for c in raw],
        }
    except: return None


def fetch_ohlc_yahoo(sym, interval_yahoo, limit=50):
    yahoo_sym = YAHOO_MAP.get(sym)
    if not yahoo_sym: return None
    range_map = {"1m": "1d", "5m": "5d", "15m": "5d", "30m": "1mo"}
    yrange = range_map.get(interval_yahoo, "5d")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}"
           f"?interval={interval_yahoo}&range={yrange}")
    for proxy_tpl in PROXIES:
        try:
            proxy_url = proxy_tpl.format(requests.utils.quote(url, safe=""))
            r = requests.get(proxy_url, timeout=10)
            if not r.ok: continue
            data = r.json()
            result = data["chart"]["result"][0]
            q = result.get("indicators", {}).get("quote", [{}])[0]
            opens  = [x for x in (q.get("open")  or []) if x is not None][-limit:]
            highs  = [x for x in (q.get("high")  or []) if x is not None][-limit:]
            lows   = [x for x in (q.get("low")   or []) if x is not None][-limit:]
            closes = [x for x in (q.get("close") or []) if x is not None][-limit:]
            if len(closes) >= 5:
                return {"opens": opens, "highs": highs, "lows": lows, "closes": closes}
        except: continue
    return None


def fetch_options_flow(sym):
    """نسبة CALL/PUT من Yahoo Finance options chain"""
    yahoo_sym = YAHOO_MAP.get(sym)
    if not yahoo_sym: return None
    url = f"https://query1.finance.yahoo.com/v7/finance/options/{yahoo_sym}"
    for proxy_tpl in PROXIES:
        try:
            proxy_url = proxy_tpl.format(requests.utils.quote(url, safe=""))
            r = requests.get(proxy_url, timeout=10)
            if not r.ok: continue
            data = r.json()
            opts = data.get("optionChain", {}).get("result", [{}])[0].get("options", [{}])[0]
            calls = opts.get("calls", [])
            puts  = opts.get("puts",  [])
            call_vol = sum(c.get("volume", 0) or 0 for c in calls)
            put_vol  = sum(p.get("volume", 0) or 0 for p in puts)
            total = call_vol + put_vol
            if total > 0:
                return {
                    "call_vol": call_vol,
                    "put_vol": put_vol,
                    "call_pct": round(call_vol / total * 100, 1),
                    "put_pct":  round(put_vol  / total * 100, 1),
                }
        except: continue
    return None


# ─── الحسابات ────────────────────────────────────────────

def ema(data, period):
    if len(data) < period: return data[-1] if data else 0
    k = 2 / (period + 1)
    e = sum(data[:period]) / period
    for p in data[period:]:
        e = p * k + e * (1 - k)
    return round(e, 4)


def rsi(data, period=14):
    if len(data) < period + 1: return 50
    gains, losses = [], []
    for i in range(1, len(data)):
        diff = data[i] - data[i-1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    ag = sum(gains[-period:]) / period
    al = sum(losses[-period:]) / period
    if al == 0: return 100
    return round(100 - 100 / (1 + ag / al), 1)


def adx(highs, lows, closes, period=14):
    """Average Directional Index — قوة الترند"""
    if len(closes) < period + 1: return 25
    try:
        tr_list, pdm_list, ndm_list = [], [], []
        for i in range(1, len(closes)):
            h, l, pc = highs[i], lows[i], closes[i-1]
            tr = max(h - l, abs(h - pc), abs(l - pc))
            pdm = max(highs[i] - highs[i-1], 0) if highs[i] - highs[i-1] > lows[i-1] - lows[i] else 0
            ndm = max(lows[i-1] - lows[i], 0) if lows[i-1] - lows[i] > highs[i] - highs[i-1] else 0
            tr_list.append(tr); pdm_list.append(pdm); ndm_list.append(ndm)

        def smooth(lst, p):
            s = sum(lst[:p])
            res = [s]
            for x in lst[p:]:
                s = s - s/p + x
                res.append(s)
            return res

        atr = smooth(tr_list, period)
        apd = smooth(pdm_list, period)
        and_ = smooth(ndm_list, period)

        dx_list = []
        for i in range(len(atr)):
            if atr[i] == 0: continue
            pdi = 100 * apd[i] / atr[i]
            ndi = 100 * and_[i] / atr[i]
            dx = 100 * abs(pdi - ndi) / (pdi + ndi) if (pdi + ndi) > 0 else 0
            dx_list.append(dx)

        if not dx_list: return 25
        return round(sum(dx_list[-period:]) / min(period, len(dx_list)), 1)
    except: return 25


def pivot_levels(highs, lows, closes):
    """حساب مستويات Pivot + دعم/مقاومة"""
    if len(closes) < 2: return {}
    h = max(highs[-5:]) if len(highs) >= 5 else highs[-1]
    l = min(lows[-5:])  if len(lows)  >= 5 else lows[-1]
    c = closes[-1]
    p = (h + l + c) / 3
    r1 = round(2*p - l, 2)
    r2 = round(p + (h - l), 2)
    s1 = round(2*p - h, 2)
    s2 = round(p - (h - l), 2)
    return {
        "pivot": round(p, 2),
        "R1": r1, "R2": r2,
        "S1": s1, "S2": s2,
    }


def calc_all(ohlc):
    """حساب كل المؤشرات"""
    if not ohlc or len(ohlc.get("closes", [])) < 10:
        return None
    closes = ohlc["closes"]
    highs  = ohlc.get("highs",  closes)
    lows   = ohlc.get("lows",   closes)

    e9  = ema(closes, 9)
    e21 = ema(closes, 21)
    r14 = rsi(closes, 14)
    adx_val = adx(highs, lows, closes, 14)
    levels  = pivot_levels(highs, lows, closes)

    trend  = "UP"   if e9 > e21 else "DOWN"
    candle = "BULL" if closes[-1] > closes[-2] else "BEAR"

    # قوة الإشارة
    score = 0
    if trend == "UP":   score += 2
    if candle == "BULL": score += 1
    if r14 > 55:        score += 1
    if r14 > 70:        score += 1
    if adx_val > 25:    score += 1
    direction = "CALL" if score >= 3 else "PUT" if score <= 1 else "NEUTRAL"

    return {
        "ema9": e9, "ema21": e21,
        "rsi": r14, "adx": adx_val,
        "trend": trend, "candle": candle,
        "close": round(closes[-1], 2),
        "direction": direction,
        "score": score,
        "levels": levels,
    }


# ─── التحليل الكامل ──────────────────────────────────────

def analyze_asset(sym, price):
    is_crypto = sym in BINANCE_MAP
    frame_map = {"M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m"}
    frames = {}

    for label, interval in frame_map.items():
        if is_crypto:
            ohlc = fetch_ohlc_binance(sym, interval)
        else:
            ohlc = fetch_ohlc_yahoo(sym, interval)
        ind = calc_all(ohlc)
        if ind:
            frames[label] = ind

    if not frames:
        return None

    # Options Flow (بس للأسهم)
    flow = None
    if not is_crypto:
        flow = fetch_options_flow(sym)

    # تجميع النتيجة
    frame_votes = {"CALL": 0, "PUT": 0, "NEUTRAL": 0}
    for lbl, ind in frames.items():
        frame_votes[ind["direction"]] += 1

    # القرار النهائي
    total_frames = len(frames)
    call_votes = frame_votes["CALL"]
    put_votes  = frame_votes["PUT"]

    if call_votes > put_votes:
        final = "CALL"
        strength = round(call_votes / total_frames * 100)
    elif put_votes > call_votes:
        final = "PUT"
        strength = round(put_votes / total_frames * 100)
    else:
        final = "NEUTRAL"
        strength = 50

    # تضمين Options Flow في القرار
    if flow:
        if flow["call_pct"] > 60 and final != "PUT":
            final = "CALL"
            strength = min(strength + 10, 99)
        elif flow["put_pct"] > 60 and final != "CALL":
            final = "PUT"
            strength = min(strength + 10, 99)

    # أخذ مستويات من M15 أو M30
    best_frame = frames.get("M15") or frames.get("M30") or list(frames.values())[0]
    levels = best_frame.get("levels", {})
    rsi_val = best_frame.get("rsi", 50)
    adx_val = best_frame.get("adx", 25)

    return {
        "sym": sym,
        "price": price,
        "final": final,
        "strength": strength,
        "frames": frames,
        "flow": flow,
        "levels": levels,
        "rsi": rsi_val,
        "adx": adx_val,
    }


# ─── رسالة تيليجرام ──────────────────────────────────────

def build_message(result):
    sym      = result["sym"]
    price    = result["price"]
    final    = result["final"]
    strength = result["strength"]
    frames   = result["frames"]
    flow     = result["flow"]
    levels   = result["levels"]
    rsi_val  = result["rsi"]
    adx_val  = result["adx"]

    icon = "📈" if final == "CALL" else "📉" if final == "PUT" else "⚪"
    fire = "🔥" if strength >= 75 else "✅" if strength >= 55 else "⚠️"

    now_utc = datetime.datetime.utcnow()
    ksa_time = (now_utc + datetime.timedelta(hours=3)).strftime("%H:%M")

    msg = (
        f"{icon} <b>{sym}</b> · {price:,.2f}\n"
        f"<b>القرار: {final}</b> {fire} قوة {strength}%\n"
        f"🕐 {ksa_time} KSA\n"
        f"━━━━━━━━━━━━━\n"
    )

    # الفريمات
    frame_line = ""
    for lbl, ind in frames.items():
        d = ind["direction"]
        icon_f = "🟢" if d == "CALL" else "🔴" if d == "PUT" else "⚪"
        frame_line += f"{lbl}:{icon_f}{d[:1]} "
    msg += f"📊 {frame_line.strip()}\n"

    # Trend Strength
    trend_str = "قوي 💪" if adx_val > 30 else "متوسط" if adx_val > 20 else "ضعيف"
    msg += f"📐 RSI {rsi_val} · ADX {adx_val} ({trend_str})\n"

    # Options Flow
    if flow:
        call_bar = "▓" * int(flow["call_pct"] / 10)
        put_bar  = "▓" * int(flow["put_pct"]  / 10)
        msg += (
            f"⚡ Options Flow:\n"
            f"   CALL {call_bar} {flow['call_pct']}%\n"
            f"   PUT  {put_bar} {flow['put_pct']}%\n"
        )

    # مستويات
    if levels:
        msg += f"━━━━━━━━━━━━━\n📐 المستويات:\n"
        if levels.get("R2"): msg += f"   مقاومة 2: {levels['R2']}\n"
        if levels.get("R1"): msg += f"   مقاومة 1: {levels['R1']}\n"
        if levels.get("pivot"): msg += f"   Pivot: {levels['pivot']}\n"
        if levels.get("S1"): msg += f"   دعم 1: {levels['S1']}\n"
        if levels.get("S2"): msg += f"   دعم 2: {levels['S2']}\n"

    return msg


# ─── الحلقة الرئيسية ─────────────────────────────────────

def get_session():
    now_utc = datetime.datetime.utcnow()
    ksa_h   = (now_utc.hour + 3) % 24
    mins    = ksa_h * 60 + now_utc.minute
    if   10*60 <= mins < 12*60:       return "London Open 🇬🇧"
    elif 12*60 <= mins < 14*60:       return "London 🇬🇧"
    elif 14*60 <= mins < 16*60+30:    return "London Close / NY Overlap 🔁"
    elif 16*60+30 <= mins < 18*60+30: return "NY Open 🇺🇸"
    elif 18*60+30 <= mins < 23*60:    return "NY 🇺🇸"
    else:                              return "خارج الجلسات 😴"


def send_telegram(msg):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": msg, "parse_mode": "HTML"},
            timeout=10
        )
        return r.ok
    except: return False


def run_cycle():
    now_utc  = datetime.datetime.utcnow()
    ksa_time = (now_utc + datetime.timedelta(hours=3)).strftime("%H:%M")
    session  = get_session()
    print(f"\n[{ksa_time} KSA] Cycle — {session}")

    for sym in ASSETS:
        price = fetch_price(sym)
        if not price:
            print(f"  [{sym}] no price")
            continue

        print(f"  [{sym}] {price}")
        result = analyze_asset(sym, price)

        if not result:
            send_telegram(f"⚠️ <b>{sym}</b> — تعذّر التحليل")
            continue

        msg = build_message(result)
        ok  = send_telegram(msg)
        print(f"    → {result['final']} {result['strength']}% | TG:{ok}")
        time.sleep(2)


if __name__ == "__main__":
    print(f"🚀 MGT Smart Bot — interval={INTERVAL_MINS}min")
    send_telegram(
        f"✅ <b>MGT Smart Bot شغّال!</b>\n"
        f"📡 Options Flow + M1·M5·M15·M30 + مستويات\n"
        f"📊 الأصول: {', '.join(ASSETS)}\n"
        f"⏰ كل {INTERVAL_MINS} دقائق · 24/7 🔥"
    )
    while True:
        try:
            run_cycle()
        except Exception as e:
            print(f"[ERROR] {e}")
            send_telegram(f"⚠️ خطأ: {e}")
        print(f"  Sleep {INTERVAL_MINS}m...")
        time.sleep(INTERVAL_MINS * 60)
