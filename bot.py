import os
import json
import time
import threading
import websocket
import telebot
from flask import Flask
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

TELEGRAM_TOKEN = "9007859102:AAG9XRxtWGcQZG_De0m5DEBpWLXE6IDyIM4"
CHAT_ID = "106265314"
PO_SSID = r'42["auth",{"session":"gqf2r5u8mnshjqmh7tg4rf20nj","isDemo":1,"uid":97468120,"platform":9,"isFastHistory":true,"isOptimized":true}]'

SYMBOLS = [
    "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDCAD_otc", "EURJPY_otc",
    "GBPJPY_otc", "USDCAD_otc", "AUDUSD_otc", "NZDUSD_otc", "USDCHF_otc"
]

bot = telebot.TeleBot(TELEGRAM_TOKEN)
app = Flask(__name__)

price_ticks = {sym: [] for sym in SYMBOLS}
stats = {"win": 0, "loss": 0}
user_lang = {106265314: "ku"}
active_trades = []
last_signal_time = {}
ws_connected = False

MESSAGES = {
    "en": {
        "welcome": "🤖 **Pocket Option Live Bot Active**\nConnected directly to Pocket Option feed (M2 & M3 alignment).\nUse /status for stats.",
        "signal": "🚨 **HIGH WIN-RATE SIGNAL** 🚨\n\n📊 Pair: `{pair}`\n📈 Direction: **{direction}**\n⏱ Expiry: **3 Minutes**\n🎯 Confidence: **{conf}%**\n🔍 M2 & M3 Alignment: Confirmed (Live PO Feed)"
    },
    "fa": {
        "welcome": "🤖 **ربات زنده پاکت آپشن فعال شد**\nمتصل به دیتای مستقیم پاکت آپشن (تایید M2 و M3).\nبرای آمار /status را بزنید.",
        "signal": "🚨 **سیگنال با وین‌ریت بالا** 🚨\n\n📊 جفت‌ارز: `{pair}`\n📈 جهت معامله: **{direction}**\n⏱ زمان انقضا: **۳ دقیقه**\n🎯 درصد اطمینان: **{conf}%**\n🔍 تایید M2 و M3: هم‌راستا (قیمت مستقیم چارت)"
    },
    "ar": {
        "welcome": "🤖 **تم تفعيل بوت بوكيت أوبشن المباشر**\nمتصل مباشرة بأسعار المنصة (توافق M2 و M3).\nاستخدم /status للإحصائيات.",
        "signal": "🚨 **إشارة عالية الدقة** 🚨\n\n📊 الزوج: `{pair}`\n📈 الاتجاه: **{direction}**\n⏱ المدة: **3 دقائق**\n🎯 نسبة الثقة: **{conf}%**\n🔍 توافق M2 و M3: مؤكد"
    },
    "ku": {
        "welcome": "🤖 **بۆتی ڕاستەوخۆی پۆکێت ئۆپشن چالاک بوو**\nبەستراوەتەوە بە نرخی ڕاستەوخۆی چارت (M2 و M3).\nبۆ ئامارەکان /status بنووسە.",
        "signal": "🚨 **سیگناڵی وین‌رەیت بەرز** 🚨\n\n📊 جووتە دراو: `{pair}`\n📈 ئاڕاستە: **{direction}**\n⏱ کات: **٣ خولەک**\n🎯 دڵنیایی: **{conf}%**\n🔍 هاوتابوونی M2 و M3: پشتڕاستکراوە (نرخی ڕاستەوخۆ)"
    }
}

@app.route('/')
def home():
    return f"Pocket Option Signal Bot Running | WS Connected: {ws_connected}"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

def build_candles(ticks, timeframe_sec):
    if not ticks:
        return []
    candles = []
    bucket_start = (ticks[0][0] // timeframe_sec) * timeframe_sec
    current_close = ticks[0][1]
    for ts, price in ticks:
        b = (ts // timeframe_sec) * timeframe_sec
        if b == bucket_start:
            current_close = price
        else:
            candles.append(current_close)
            bucket_start = b
            current_close = price
    candles.append(current_close)
    return candles
def calculate_ema(prices, period):
    if len(prices) < period:
        return None
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for price in prices[period:]:
        ema = (price * k) + (ema * (1 - k))
    return ema

def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def analyze_candles(closes):
    if len(closes) < 22:
        return "WAIT", 0
    ema_fast = calculate_ema(closes, 9)
    ema_slow = calculate_ema(closes, 21)
    rsi = calculate_rsi(closes, 14)
    curr = closes[-1]

    if ema_fast > ema_slow and curr > ema_fast and 52 <= rsi <= 72:
        conf = min(96, int(76 + (rsi - 50)))
        return "BUY 🟢", conf
    if ema_fast < ema_slow and curr < ema_fast and 28 <= rsi <= 48:
        conf = min(96, int(76 + (50 - rsi)))
        return "SELL 🔴", conf
    return "WAIT", 0

def on_message(ws, message):
    global ws_connected
    if isinstance(message, bytes):
        message = message.decode("utf-8", errors="ignore")

    if message.startswith("0"):
        ws.send("40")
    elif message.startswith("40"):
        ws.send(PO_SSID)
        ws_connected = True
        for sym in SYMBOLS:
            ws.send(f'42["changeSymbol",{{"asset":"{sym}","period":60}}]')
    elif message == "2":
        ws.send("3")
    elif message.startswith("42"):
        try:
            payload = json.loads(message[2:])
            if isinstance(payload, list) and len(payload) >= 2:
                event_name, data = payload[0], payload[1]
                if event_name == "updateStream" and isinstance(data, list):
                    for item in data:
                        if isinstance(item, list) and len(item) >= 3:
                            sym, ts, price = item[0], float(item[1]), float(item[2])
                            if sym in price_ticks:
                                price_ticks[sym].append((ts, price))
                                if len(price_ticks[sym]) > 5000:
                                    price_ticks[sym] = price_ticks[sym][-4000:]
        except Exception:
            pass

def on_error(ws, error):
    global ws_connected
    ws_connected = False
    print("WS Error:", error)

def on_close(ws, close_status_code, close_msg):
    global ws_connected
    ws_connected = False
    print("WS Closed, reconnecting...")

def start_pocket_option_ws():
    ws_url = "wss://api-eu.po.market/socket.io/?EIO=4&transport=websocket"
    while True:
        try:
            ws = websocket.WebSocketApp(
                ws_url,
                header={"Origin": "https://m.pocketoption.com"},
                on_message=on_message,
                on_error=on_error,
                on_close=on_close
            )
            ws.run_forever(ping_interval=20, ping_timeout=10)
        except Exception as e:
            print("WS Exception:", e)
        time.sleep(5)
@bot.message_handler(commands=['start'])
def send_welcome(message):
    markup = InlineKeyboardMarkup()
    markup.row(
        InlineKeyboardButton("English 🇬🇧", callback_data="lang_en"),
        InlineKeyboardButton("فارسی 🇮🇷", callback_data="lang_fa")
    )
    markup.row(
        InlineKeyboardButton("العربية 🇸🇦", callback_data="lang_ar"),
        InlineKeyboardButton("کوردی ☀️", callback_data="lang_ku")
    )
    bot.send_message(message.chat.id, "🌐 Choose your language / زبان خود را انتخاب کنید:", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("lang_"))
def set_language(call):
    lang = call.data.split("_")[1]
    user_lang[call.message.chat.id] = lang
    bot.edit_message_text(MESSAGES[lang]["welcome"], call.message.chat.id, call.message.message_id, parse_mode="Markdown")

@bot.message_handler(commands=['status'])
def send_status(message):
    total = stats["win"] + stats["loss"]
    win_rate = round((stats["win"] / total) * 100, 1) if total > 0 else 0
    conn_status = "🟢 متصل" if ws_connected else "🟡 در حال جمع‌آوری کندل..."
    text = (
        f"📊 **Bot Performance (/status)**\n"
        f"📡 وضعیت پاکت آپشن: {conn_status}\n\n"
        f"✅ Wins: `{stats['win']}`\n"
        f"❌ Losses: `{stats['loss']}`\n"
        f"🏆 Win Rate: `{win_rate}%`"
    )
    bot.reply_to(message, text, parse_mode="Markdown")

def check_trade_results():
    now = time.time()
    for trade in active_trades[:]:
        if now - trade["time"] >= 180:
            ticks = price_ticks.get(trade["symbol"], [])
            if ticks:
                final_price = ticks[-1][1]
                is_win = (final_price > trade["entry"] and "BUY" in trade["direction"]) or \
                         (final_price < trade["entry"] and "SELL" in trade["direction"])
                if is_win:
                    stats["win"] += 1
                    res_text = f"✅ **WIN** | `{trade['symbol']}` ({trade['direction']})"
                else:
                    stats["loss"] += 1
                    res_text = f"❌ **LOSS** | `{trade['symbol']}` ({trade['direction']})"
                try:
                    bot.send_message(CHAT_ID, res_text, parse_mode="Markdown")
                except Exception:
                    pass
            active_trades.remove(trade)

def signal_loop():
    while True:
        try:
            check_trade_results()
            for sym in SYMBOLS:
                if time.time() - last_signal_time.get(sym, 0) < 300:
                    continue
                ticks = price_ticks.get(sym, [])
                if len(ticks) < 50:
                    continue

                candles_m2 = build_candles(ticks, 120)
                candles_m3 = build_candles(ticks, 180)

                sig_m2, conf_m2 = analyze_candles(candles_m2)
                sig_m3, conf_m3 = analyze_candles(candles_m3)

                if sig_m2 != "WAIT" and sig_m2 == sig_m3:
                    avg_conf = int((conf_m2 + conf_m3) / 2)
                    lang = user_lang.get(int(CHAT_ID), "ku")
                    msg = MESSAGES[lang]["signal"].format(
                        pair=sym,
                        direction=sig_m2,
                        conf=avg_conf
                    )
                    bot.send_message(CHAT_ID, msg, parse_mode="Markdown")
                    last_signal_time[sym] = time.time()
                    active_trades.append({
                        "symbol": sym,
                        "direction": sig_m2,
                        "entry": ticks[-1][1],
                        "time": time.time()
                    })
            time.sleep(5)
        except Exception as e:
            print("Loop error:", e)
            time.sleep(5)

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    threading.Thread(target=start_pocket_option_ws, daemon=True).start()
    threading.Thread(target=signal_loop, daemon=True).start()
    bot.infinity_polling()
