"""
Arabic Trading Academy — Options Flow Bot
تحليل متعدد الفريمات · CALL/PUT · 24/7
"""

import os, time, json, datetime, requests, anthropic, re

CLAUDE_KEY    = os.getenv("CLAUDE_KEY", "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")
TG_TOKEN      = os.getenv("TG_TOKEN",   "8623842255:AAFKD9bQhxHTWQAiWaFsCvK5k1-ZhL7GxdE")
TG_CHAT_ID    = os.getenv("TG_CHAT_ID", "-1004331512759")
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
        except:
            pass

    yahoo_sym = YAHOO_MAP.get(sym, sym)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?interval=1d&range=2d"
    for proxy_tpl in PROXIES:
        try:
            proxy_url = proxy_tpl.format(requests.utils.quote(url, safe=""))
            r = requests.get(proxy_url, timeout=8)
            if not r.ok:
                continue
            data = r.json()
            meta = data["chart"]["result"][0]["meta"]
            price = meta.get("regularMarketPrice") or meta.get("previousClose")
            if price and price > 0:
                return float(price)
        except:
            continue
    return float(APPROX.get(sym, 0)) or None


def fetch_ohlc_binance(sym, interval, limit=30):
    """جلب بيانات OHLC من Binance للكريبتو"""
    pair = BINANCE_MAP.get(sym)
    if not pair:
        return None
    try:
        r = requests.get(
            f"https://api.binance.com/api/v3/klines",
            params={"symbol": pair, "interval": interval, "limit": limit},
            timeout=8
        )
        if not r.ok:
            return None
        raw = r.json()
        closes = [float(c[4]) for c in raw]
        highs  = [float(c[2]) for c in raw]
        lows   = [float(c[3]) for c in raw]
        return {"closes": closes, "highs": highs, "lows": lows}
    except:
        return None


def fetch_ohlc_yahoo(sym, interval_yahoo, limit=30):
    """جلب بيانات OHLC من Yahoo Finance"""
    yahoo_sym = YAHOO_MAP.get(sym)
    if not yahoo_sym:
        return None

    range_map = {"1m": "1d", "5m": "5d", "15m": "5d", "30m": "1mo"}
    yrange = range_map.get(interval_yahoo, "5d")
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}"
        f"?interval={interval_yahoo}&range={yrange}"
    )
    for proxy_tpl in PROXIES:
        try:
            proxy_url = proxy_tpl.format(requests.utils.quote(url, safe=""))
            r = requests.get(proxy_url, timeout=10)
            if not r.ok:
                continue
            data = r.json()
            result = data["chart"]["result"][0]
            indicators = result.get("indicators", {}).get("quote", [{}])[0]
            closes = indicators.get("close", [])
            highs  = indicators.get("high",  [])
            lows   = indicators.get("low",   [])
            closes = [c for c in closes if c is not None][-limit:]
            highs  = [h for h in highs  if h is not None][-limit:]
            lows   = [l for l in lows   if l is not None][-limit:]
            if len(closes) >= 5:
                return {"closes": closes, "highs": highs, "lows": lows}
        except:
            continue
    return None


def calc_indicators(ohlc):
    """حساب مؤشرات بسيطة: EMA9, EMA21, RSI14, نطاق الشمعة"""
    if not ohlc:
        return None
    closes = ohlc["closes"]
    if len(closes) < 10:
        return None

    # EMA
    def ema(data, period):
        k = 2 / (period + 1)
        e = data[0]
        for p in data[1:]:
            e = p * k + e * (1 - k)
        return round(e, 4)

    # RSI
    def rsi(data, period=14):
        if len(data) < period + 1:
            return 50
        gains, losses = [], []
        for i in range(1, len(data)):
            diff = data[i] - data[i-1]
            gains.append(max(diff, 0))
            losses.append(max(-diff, 0))
        ag = sum(gains[-period:]) / period
        al = sum(losses[-period:]) / period
        if al == 0:
            return 100
        rs = ag / al
        return round(100 - 100 / (1 + rs), 1)

    ema9  = ema(closes[-20:], 9)
    ema21 = ema(closes, 21) if len(closes) >= 21 else ema(closes, len(closes))
    rsi14 = rsi(closes)

    last_c = closes[-1]
    prev_c = closes[-2] if len(closes) > 1 else last_c

    trend = "UP" if ema9 > ema21 else "DOWN"
    candle = "BULL" if last_c > prev_c else "BEAR"

    return {
        "ema9": ema9,
        "ema21": ema21,
        "rsi": rsi14,
        "trend": trend,
        "candle": candle,
        "close": round(last_c, 4)
    }


def analyze_multiframe(sym, price, session):
    """تحليل متعدد الفريمات + Claude"""

    # فريمات: Binance -> 1m,5m,15m,30m | Yahoo -> 1m,5m,15m,30m
    frames = {}
    is_crypto = sym in BINANCE_MAP

    frame_map_binance = {"M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m"}
    frame_map_yahoo   = {"M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m"}

    for label, interval in (frame_map_binance if is_crypto else frame_map_yahoo).items():
        if is_crypto:
            ohlc = fetch_ohlc_binance(sym, interval)
        else:
            ohlc = fetch_ohlc_yahoo(sym, interval)

        ind = calc_indicators(ohlc)
        if ind:
            frames[label] = ind

    if not frames:
        # fallback بدون OHLC
        frames = {"M15": {"ema9": price, "ema21": price, "rsi": 50,
                           "trend": "FLAT", "candle": "NEUTRAL", "close": price}}

    # بناء ملخص للفريمات
    frame_summary = ""
    for lbl, ind in frames.items():
        frame_summary += (
            f"{lbl}: trend={ind['trend']} candle={ind['candle']} "
            f"RSI={ind['rsi']} EMA9={ind['ema9']} EMA21={ind['ema21']}\n"
        )

    # تحليل Claude
    prompt = (
        f"Asset: {sym} | Price: {price} | Session: {session}\n"
        f"Multi-timeframe data:\n{frame_summary}\n"
        f"Based on EMA trend, RSI, and candle direction across timeframes, "
        f"give a CALL or PUT signal.\n"
        f'Respond ONLY with JSON: {{"d":"CALL","s":70,"entry":"{price}","sl":"0","tp":"0","reason":"short reason"}}\n'
        f"d=CALL or PUT or NEUTRAL, s=confluence strength 0-100"
    )

    try:
        msg = claude_client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=300,
            system="Options flow analyst. JSON only. No markdown.",
            messages=[{"role": "user", "content": prompt}]
        )
        text = ""
        for block in msg.content:
            if block.type == "text":
                text = block.text
                break

        m = re.search(r"\{[\s\S]*?\}", text)
        if not m:
            return None, frames
        res = json.loads(m.group())
        return res, frames
    except Exception as e:
        print(f"[Claude] {sym} error: {e}")
        return None, frames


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


def is_trading_session():
    # 24/7 — يشتغل دايماً
    return True


def send_telegram(msg):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": msg, "parse_mode": "HTML"},
            timeout=10
        )
        return r.ok
    except:
        return False


def run_cycle():
    now_utc  = datetime.datetime.utcnow()
    ksa_time = (now_utc + datetime.timedelta(hours=3)).strftime("%H:%M")
    session  = get_session()

    print(f"\n[{ksa_time} KSA] Cycle — {session}")

    if not is_trading_session():
        print("Outside hours, skip")
        return

    summary = (
        f"📊 <b>Options Flow — تقرير متعدد الفريمات</b>\n"
        f"🕐 {ksa_time} KSA · {session}\n"
        f"━━━━━━━━━━━━━━\n\n"
    )

    strong_signals = []

    for sym in ASSETS:
        price = fetch_price(sym)
        if not price:
            summary += f"⚠️ <b>{sym}</b> — تعذّر جلب السعر\n\n"
            continue

        print(f"  [{sym}] price={price}")
        res, frames = analyze_multiframe(sym, price, session)

        if not res:
            summary += f"⚠️ <b>{sym}</b> — تعذّر التحليل\n\n"
            continue

        dec  = str(res.get("d", "NEUTRAL")).upper()
        conf = int(res.get("s", 0))
        icon = "📈" if dec == "CALL" else "📉" if dec == "PUT" else "⚪"

        # ملخص الفريمات
        frame_line = ""
        for lbl, ind in frames.items():
            t_icon = "🟢" if ind["trend"] == "UP" else "🔴"
            frame_line += f"{lbl}:{t_icon} "

        summary += (
            f"{icon} <b>{sym}</b> · {price:,.2f}\n"
            f"<b>{dec}</b> · قوة {conf}%\n"
            f"🕯 {frame_line.strip()}\n"
        )

        if dec != "NEUTRAL":
            reason = res.get("reason", "")
            if reason:
                summary += f"💬 {reason}\n"
            if conf >= 60:
                strong_signals.append({
                    "sym": sym, "dec": dec, "conf": conf,
                    "entry": res.get("entry", price),
                    "sl": res.get("sl", "—"),
                    "tp": res.get("tp", "—"),
                    "reason": reason
                })

        summary += "\n"
        time.sleep(1)

    # إشارات قوية
    if strong_signals:
        summary += "━━━━━━━━━━━━━━\n⚡ <b>إشارات قوية (≥60%):</b>\n"
        for s in strong_signals:
            icon = "📈" if s["dec"] == "CALL" else "📉"
            summary += (
                f"{icon} <b>{s['sym']}</b> — {s['dec']} · {s['conf']}%\n"
                f"   دخول: {s['entry']} | وقف: {s['sl']} | هدف: {s['tp']}\n"
            )
            if s["reason"]:
                summary += f"   💬 {s['reason']}\n"
    else:
        summary += "━━━━━━━━━━━━━━\n📭 لا توجد إشارات قوية حالياً"

    ok = send_telegram(summary)
    print(f"  Telegram: {ok}")


if __name__ == "__main__":
    print(f"🚀 Options Flow Bot — interval={INTERVAL_MINS}min")
    send_telegram(
        f"✅ <b>Options Flow Bot شغّال!</b>\n"
        f"📡 تحليل متعدد الفريمات (M1·M5·M15·M30)\n"
        f"📊 الأصول: {', '.join(ASSETS)}\n"
        f"⏰ كل 5 دقائق · 24/7 🔥"
    )

    while True:
        try:
            run_cycle()
        except Exception as e:
            print(f"[ERROR] {e}")
            send_telegram(f"⚠️ خطأ: {e}")
        print(f"  Sleep {INTERVAL_MINS}m...")
        time.sleep(INTERVAL_MINS * 60)
