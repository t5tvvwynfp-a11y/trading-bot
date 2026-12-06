"""
Arabic Trading Academy — Signals Bot
يشتغل 24/7 على Render — يرسل إشارات CALL/PUT على تلجرام
"""

import os
import time
import json
import datetime
import requests
import anthropic

# ── الإعدادات ──
CLAUDE_KEY    = os.getenv("CLAUDE_KEY", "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")
TG_TOKEN      = os.getenv("TG_TOKEN",   "8623842255:AAFKD9bQhxHTWQAiWaFsCvK5k1-ZhL7GxdE")
TG_CHAT_ID    = os.getenv("TG_CHAT_ID", "-1004331512759")
INTERVAL_MINS = int(os.getenv("INTERVAL_MINS", "15"))   # كل كم دقيقة يحلل

ASSETS = ["SPX", "NQ", "ES", "GC", "BTC"]

BINANCE_MAP = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
YAHOO_MAP   = {"SPX": "%5EGSPC", "NQ": "NQ=F", "ES": "ES=F", "GC": "GC=F", "CL": "CL=F"}
APPROX      = {"SPX": 6050, "NQ": 21500, "ES": 6040, "GC": 2650, "BTC": 100000}

PROXIES = [
    "https://api.allorigins.win/raw?url={}",
    "https://corsproxy.io/?{}",
    "https://api.codetabs.com/v1/proxy?quest={}",
]

claude_client = anthropic.Anthropic(api_key=CLAUDE_KEY)


# ── جلب السعر ──
def fetch_price(sym: str) -> float | None:
    sym = sym.upper()

    # Binance للكريبتو
    if sym in BINANCE_MAP:
        try:
            r = requests.get(
                f"https://api.binance.com/api/v3/ticker/price?symbol={BINANCE_MAP[sym]}",
                timeout=6
            )
            if r.ok:
                return float(r.json()["price"])
        except Exception:
            pass

    # Yahoo Finance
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
        except Exception:
            continue

    # fallback
    return float(APPROX.get(sym, 0)) or None


# ── معرفة الجلسة بتوقيت الرياض (UTC+3) ──
def get_session() -> str:
    now_utc = datetime.datetime.utcnow()
    ksa_h   = (now_utc.hour + 3) % 24
    ksa_m   = now_utc.minute
    mins    = ksa_h * 60 + ksa_m

    if   10*60 <= mins < 12*60:       return "London Open 🇬🇧"
    elif 12*60 <= mins < 14*60:       return "London 🇬🇧"
    elif 14*60 <= mins < 16*60+30:    return "London Close / NY Overlap 🔁"
    elif 16*60+30 <= mins < 18*60+30: return "NY Open 🇺🇸"
    elif 18*60+30 <= mins < 23*60:    return "NY 🇺🇸"
    else:                              return "خارج الجلسات 😴"


def is_trading_session() -> bool:
    now_utc = datetime.datetime.utcnow()
    ksa_h   = (now_utc.hour + 3) % 24
    ksa_m   = now_utc.minute
    mins    = ksa_h * 60 + ksa_m
    return 10*60 <= mins < 23*60   # لندن → نهاية نيويورك


# ── Claude تحليل أصل واحد ──
def analyze_asset(sym: str, price: float, session: str) -> dict | None:
    r = 0.004
    P  = round(price, 2)
    R1 = round(P * (1 + r), 2)
    S1 = round(P * (1 - r), 2)

    prompt = (
        f"Asset: {sym}, Price: {price}, Session: {session} — P={P} R1={R1} S1={S1}.\n"
        f'Respond ONLY with this JSON:\n'
        f'{{"d":"CALL","s":65,"entry":"{P}","sl":"{S1}","tp":"{R1}","reason":"short reason"}}\n'
        f"d=CALL or PUT or NEUTRAL, s=strength 0-100"
    )

    try:
        msg = claude_client.messages.create(
            model="claude-haiku-5-5",
            max_tokens=300,
            system="Trading analyst. JSON only. No markdown. No explanation.",
            messages=[{"role": "user", "content": prompt}]
        )
        # نجيب الـ text block (نتجاهل thinking blocks)
        text = ""
        for block in msg.content:
            if block.type == "text":
                text = block.text
                break

        # استخرج JSON
        import re
        m = re.search(r"\{[\s\S]*?\}", text)
        if not m:
            return None
        res = json.loads(m.group())
        return res
    except Exception as e:
        print(f"[Claude] {sym} error: {e}")
        return None


# ── إرسال تلجرام ──
def send_telegram(msg: str) -> bool:
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": msg, "parse_mode": "HTML"},
            timeout=10
        )
        return r.ok
    except Exception:
        return False


# ── دورة التحليل الكاملة ──
def run_cycle():
    now_utc = datetime.datetime.utcnow()
    ksa_time = (now_utc + datetime.timedelta(hours=3)).strftime("%H:%M")
    session  = get_session()

    print(f"\n[{ksa_time} KSA] Starting analysis cycle — {session}")

    # خارج الجلسات — لا ترسل تحليل AI لكن أرسل إشعار فقط
    if not is_trading_session():
        print(f"Outside trading hours ({ksa_time}), skipping AI analysis")
        return

    summary  = f"📊 <b>تقرير السوق الشامل</b>\n🕐 {ksa_time} KSA · {session}\n━━━━━━━━━━━━━━\n\n"
    signals  = []
    outlook  = []

    for sym in ASSETS:
        price = fetch_price(sym)
        if not price:
            print(f"  [{sym}] price fetch failed")
            summary += f"⚠️ <b>{sym}</b> — تعذّر جلب السعر\n\n"
            continue

        print(f"  [{sym}] price={price}")
        res = analyze_asset(sym, price, session)
        if not res:
            summary += f"⚠️ <b>{sym}</b> — تعذّر التحليل\n\n"
            continue

        dec  = str(res.get("d", "NEUTRAL")).upper()
        conf = int(res.get("s", 0))
        icon = "📈" if dec == "CALL" else "📉" if dec == "PUT" else "⚪"

        outlook.append(f"{sym}: {dec} ({conf}%)")
        summary += f"{icon} <b>{sym}</b> · {price:,.0f}\n{dec} · قوة {conf}%\n"

        if dec != "NEUTRAL":
            entry = res.get("entry", price)
            sl    = res.get("sl", "—")
            tp    = res.get("tp", "—")
            reason = res.get("reason", "")
            summary += f"📌 دخول: {entry} | وقف: {sl} | هدف: {tp}\n"
            if reason:
                summary += f"💬 {reason}\n"
            if conf >= 55:
                signals.append({"sym": sym, "dec": dec, "conf": conf,
                                 "entry": entry, "sl": sl, "tp": tp, "reason": reason})

        summary += "\n"
        time.sleep(0.8)   # لا نضغط على Claude API

    # نظرة عامة
    if outlook:
        summary += f"━━━━━━━━━━━━━━\n📡 <b>نظرة السوق:</b>\n" + " | ".join(outlook) + "\n\n"

    # إشارات قوية
    strong = [s for s in signals if s["conf"] >= 55]
    if strong:
        summary += "━━━━━━━━━━━━━━\n⚡ <b>إشارات CALL/PUT (قوة ≥55%):</b>\n"
        for s in strong:
            icon = "📈" if s["dec"] == "CALL" else "📉"
            summary += f"{icon} <b>{s['sym']}</b> — {s['dec']} · قوة {s['conf']}%\n"
            summary += f"   دخول: {s['entry']} | وقف: {s['sl']} | هدف: {s['tp']}\n"
            if s["reason"]:
                summary += f"   💬 {s['reason']}\n"
    else:
        summary += "━━━━━━━━━━━━━━\n📭 لا توجد إشارات قوية حالياً"

    ok = send_telegram(summary)
    print(f"  Telegram sent: {ok}")


# ── Main Loop ──
if __name__ == "__main__":
    print(f"🚀 Arabic Trading Bot started — interval={INTERVAL_MINS}min")
    send_telegram(
        f"✅ <b>البوت شغّال!</b>\n"
        f"📡 تحليل كل {INTERVAL_MINS} دقيقة\n"
        f"📊 الأصول: {', '.join(ASSETS)}\n"
        f"⏰ خلال جلسات لندن ونيويورك فقط"
    )

    while True:
        try:
            run_cycle()
        except Exception as e:
            print(f"[ERROR] {e}")
            send_telegram(f"⚠️ خطأ في البوت: {e}")

        print(f"  Sleeping {INTERVAL_MINS} minutes...")
        time.sleep(INTERVAL_MINS * 60)
