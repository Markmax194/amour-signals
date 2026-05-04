"""
CryptoSignal Bot — Step 3: Premium Features
=============================================
New in this step:
  - /signals  — Buy/Sell signals (premium only)
  - /market   — Top 10 coins summary (premium only)
  - /alert    — Price alerts (1 free, unlimited premium)
  - Background job: checks alerts every 60 seconds

Requirements:
    pip install python-telegram-bot requests
"""

import sqlite3
import requests
from datetime import datetime
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    JobQueue,
)

# ── CONFIG ────────────────────────────────────────────────────────────────────
import os
BOT_TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
ADMIN_ID  = int(os.environ.get("ADMIN_ID", "123456789"))
DB_FILE   = "users.db"
# ─────────────────────────────────────────────────────────────────────────────


# ── DATABASE ──────────────────────────────────────────────────────────────────
def init_db():
    with sqlite3.connect(DB_FILE) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id    INTEGER PRIMARY KEY,
                username   TEXT,
                full_name  TEXT,
                is_premium INTEGER DEFAULT 0,
                joined_at  TEXT
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER,
                coin_id    TEXT,
                symbol     TEXT,
                target     REAL,
                direction  TEXT,
                created_at TEXT
            )
        """)
        con.commit()

def save_user(uid, uname, name):
    with sqlite3.connect(DB_FILE) as con:
        con.execute(
            "INSERT OR IGNORE INTO users (user_id,username,full_name,is_premium,joined_at) VALUES(?,?,?,0,?)",
            (uid, uname or "", name or "", datetime.utcnow().isoformat())
        )
        con.commit()

def is_premium(uid):
    with sqlite3.connect(DB_FILE) as con:
        row = con.execute("SELECT is_premium FROM users WHERE user_id=?", (uid,)).fetchone()
        return bool(row and row[0])

def set_premium(uid, status):
    with sqlite3.connect(DB_FILE) as con:
        con.execute("UPDATE users SET is_premium=? WHERE user_id=?", (1 if status else 0, uid))
        con.commit()

def get_all_users():
    with sqlite3.connect(DB_FILE) as con:
        return con.execute("SELECT user_id,username,full_name,is_premium,joined_at FROM users").fetchall()

def count_alerts(uid):
    with sqlite3.connect(DB_FILE) as con:
        return con.execute("SELECT COUNT(*) FROM alerts WHERE user_id=?", (uid,)).fetchone()[0]

def add_alert(uid, coin_id, symbol, target, direction):
    with sqlite3.connect(DB_FILE) as con:
        con.execute(
            "INSERT INTO alerts (user_id,coin_id,symbol,target,direction,created_at) VALUES(?,?,?,?,?,?)",
            (uid, coin_id, symbol.upper(), target, direction, datetime.utcnow().isoformat())
        )
        con.commit()

def get_all_alerts():
    with sqlite3.connect(DB_FILE) as con:
        return con.execute("SELECT id,user_id,coin_id,symbol,target,direction FROM alerts").fetchall()

def delete_alert(alert_id):
    with sqlite3.connect(DB_FILE) as con:
        con.execute("DELETE FROM alerts WHERE id=?", (alert_id,))
        con.commit()

def get_user_alerts(uid):
    with sqlite3.connect(DB_FILE) as con:
        return con.execute(
            "SELECT id,symbol,target,direction FROM alerts WHERE user_id=?", (uid,)
        ).fetchall()


# ── PRICE & COIN HELPERS ──────────────────────────────────────────────────────
COIN_MAP = {
    "btc":"bitcoin","eth":"ethereum","bnb":"binancecoin","sol":"solana",
    "xrp":"ripple","ada":"cardano","doge":"dogecoin","ltc":"litecoin",
    "matic":"matic-network","pol":"matic-network","dot":"polkadot","trx":"tron",
    "usdt":"tether","usdc":"usd-coin","link":"chainlink","avax":"avalanche-2",
    "atom":"cosmos","uni":"uniswap","xlm":"stellar","shib":"shiba-inu",
    "near":"near","apt":"aptos","op":"optimism","arb":"arbitrum",
    "sui":"sui","pepe":"pepe","ton":"the-open-network","inj":"injective-protocol",
    "not":"notcoin","floki":"floki",
}

def search_coin_id(symbol):
    try:
        res = requests.get("https://api.coingecko.com/api/v3/search", params={"query": symbol}, timeout=10)
        coins = res.json().get("coins", [])
        return coins[0]["id"] if coins else None
    except Exception:
        return None

def resolve_coin(symbol):
    s = symbol.lower()
    return COIN_MAP.get(s) or search_coin_id(s) or s

def get_price(coin_id):
    try:
        res = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": coin_id, "vs_currencies": "usd",
                    "include_24hr_change": "true", "include_24hr_vol": "true",
                    "include_market_cap": "true"},
            timeout=10,
        )
        return res.json().get(coin_id)
    except Exception:
        return None

def get_top_coins(limit=10):
    try:
        res = requests.get(
            "https://api.coingecko.com/api/v3/coins/markets",
            params={"vs_currency": "usd", "order": "market_cap_desc",
                    "per_page": limit, "page": 1, "sparkline": "false"},
            timeout=10,
        )
        return res.json()
    except Exception:
        return []

def get_ohlc(coin_id, days=1):
    """Fetch OHLC data to simulate RSI signal."""
    try:
        res = requests.get(
            f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc",
            params={"vs_currency": "usd", "days": days},
            timeout=10,
        )
        return res.json()  # [[timestamp, open, high, low, close], ...]
    except Exception:
        return []

def simple_rsi(closes, period=14):
    """Calculate RSI from a list of closing prices."""
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


# ── COMMAND HANDLERS ──────────────────────────────────────────────────────────
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    save_user(u.id, u.username, u.full_name)
    await update.message.reply_text(
        f"👋 Welcome, *{u.first_name}*!\n\n"
        "Live crypto prices, alerts & trading signals.\n\n"
        "📌 /help — all commands\n"
        "⭐ /subscribe — unlock premium",
        parse_mode="Markdown",
    )

async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    tier = "⭐ *Premium*" if is_premium(u.id) else "🆓 *Free*"
    await update.message.reply_text(
        f"📖 *Commands*  |  {tier}\n\n"
        "🔹 /price <coin> — Live price\n"
        "🔹 /alert set <coin> <price> <above|below> — Set alert\n"
        "🔹 /alert list — Your active alerts\n"
        "🔹 /alert cancel <id> — Cancel an alert\n"
        "🔹 /subscribe — Upgrade to premium\n\n"
        "⭐ *Premium only*\n"
        "🔹 /signals <coin> — Buy/Sell signal\n"
        "🔹 /market — Top 10 market summary",
        parse_mode="Markdown",
    )

async def price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    save_user(u.id, u.username, u.full_name)
    if not ctx.args:
        await update.message.reply_text("Usage: /price <coin>  e.g. /price btc", parse_mode="Markdown")
        return
    symbol  = ctx.args[0]
    coin_id = resolve_coin(symbol)
    await update.message.reply_text(f"⏳ Fetching *{symbol.upper()}*...", parse_mode="Markdown")
    data = get_price(coin_id)
    if not data:
        await update.message.reply_text(f"❌ Couldn't find *{symbol.upper()}*.", parse_mode="Markdown")
        return
    p   = data.get("usd", 0)
    ch  = data.get("usd_24h_change", 0)
    vol = data.get("usd_24h_vol", 0)
    mc  = data.get("usd_market_cap", 0)
    arr = "🟢" if ch >= 0 else "🔴"
    sgn = "+" if ch >= 0 else ""
    await update.message.reply_text(
        f"💰 *{symbol.upper()} / USD*\n{'─'*22}\n"
        f"Price:      *${p:,.4f}*\n"
        f"24h Change: {arr} *{sgn}{ch:.2f}%*\n"
        f"24h Volume: `${vol:,.0f}`\n"
        f"Market Cap: `${mc:,.0f}`",
        parse_mode="Markdown",
    )

async def subscribe(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    save_user(u.id, u.username, u.full_name)
    if is_premium(u.id):
        await update.message.reply_text("⭐ You already have *Premium*!", parse_mode="Markdown")
        return
    await update.message.reply_text(
        "⭐ *Upgrade to Premium*\n\n"
        "✅ Unlimited price alerts\n"
        "✅ Buy/Sell trading signals\n"
        "✅ Top 10 market summary\n\n"
        "💵 *$5/month*\n\n"
        "Send payment & your Telegram ID to admin:\n"
        f"`{u.id}`",
        parse_mode="Markdown",
    )

# ── SIGNALS (PREMIUM) ─────────────────────────────────────────────────────────
async def signals(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    save_user(u.id, u.username, u.full_name)

    if not is_premium(u.id):
        await update.message.reply_text(
            "🔒 *Signals are Premium only.*\n\nType /subscribe to unlock. ⭐",
            parse_mode="Markdown",
        )
        return

    if not ctx.args:
        await update.message.reply_text("Usage: /signals <coin>  e.g. /signals btc", parse_mode="Markdown")
        return

    symbol  = ctx.args[0]
    coin_id = resolve_coin(symbol)
    await update.message.reply_text(f"📊 Analysing *{symbol.upper()}*...", parse_mode="Markdown")

    ohlc = get_ohlc(coin_id, days=14)
    if not ohlc or len(ohlc) < 16:
        await update.message.reply_text("❌ Not enough data for this coin.", parse_mode="Markdown")
        return

    closes = [candle[4] for candle in ohlc]
    rsi    = simple_rsi(closes)
    price_now = closes[-1]

    if rsi is None:
        await update.message.reply_text("❌ Could not calculate signal.", parse_mode="Markdown")
        return

    if rsi < 30:
        signal = "🟢 *BUY*"
        reason = f"RSI is *{rsi:.1f}* — oversold. Potential bounce incoming."
    elif rsi > 70:
        signal = "🔴 *SELL*"
        reason = f"RSI is *{rsi:.1f}* — overbought. Consider taking profits."
    else:
        signal = "🟡 *HOLD / NEUTRAL*"
        reason = f"RSI is *{rsi:.1f}* — no strong signal right now."

    await update.message.reply_text(
        f"📊 *{symbol.upper()} Signal*\n{'─'*22}\n"
        f"Signal:  {signal}\n"
        f"Price:   *${price_now:,.4f}*\n"
        f"RSI(14): `{rsi:.1f}`\n\n"
        f"💡 {reason}\n\n"
        f"⚠️ _Not financial advice. Always DYOR._",
        parse_mode="Markdown",
    )

# ── MARKET SUMMARY (PREMIUM) ──────────────────────────────────────────────────
async def market(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    save_user(u.id, u.username, u.full_name)

    if not is_premium(u.id):
        await update.message.reply_text(
            "🔒 *Market summary is Premium only.*\n\nType /subscribe to unlock. ⭐",
            parse_mode="Markdown",
        )
        return

    await update.message.reply_text("⏳ Loading top 10 coins...", parse_mode="Markdown")
    coins = get_top_coins(10)
    if not coins:
        await update.message.reply_text("❌ Could not fetch market data.", parse_mode="Markdown")
        return

    lines = [f"🌍 *Top 10 Crypto Market*\n_{datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC_\n{'─'*24}"]
    for i, c in enumerate(coins, 1):
        ch  = c.get("price_change_percentage_24h") or 0
        arr = "🟢" if ch >= 0 else "🔴"
        sgn = "+" if ch >= 0 else ""
        lines.append(
            f"{i}. *{c['symbol'].upper()}* — ${c['current_price']:,.4f}  {arr}{sgn}{ch:.1f}%"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

# ── ALERTS ────────────────────────────────────────────────────────────────────
async def alert(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    save_user(u.id, u.username, u.full_name)
    args = ctx.args

    if not args:
        await update.message.reply_text(
            "📌 *Alert commands:*\n"
            "/alert set <coin> <price> <above|below>\n"
            "/alert list\n"
            "/alert cancel <id>",
            parse_mode="Markdown",
        )
        return

    sub = args[0].lower()

    # LIST
    if sub == "list":
        rows = get_user_alerts(u.id)
        if not rows:
            await update.message.reply_text("You have no active alerts.")
            return
        lines = ["📋 *Your Alerts:*\n"]
        for aid, sym, tgt, dire in rows:
            lines.append(f"ID `{aid}` — *{sym}* {dire} *${tgt:,.4f}*")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return

    # CANCEL
    if sub == "cancel":
        if len(args) < 2:
            await update.message.reply_text("Usage: /alert cancel <id>")
            return
        try:
            delete_alert(int(args[1]))
            await update.message.reply_text(f"✅ Alert `{args[1]}` cancelled.", parse_mode="Markdown")
        except ValueError:
            await update.message.reply_text("❌ Invalid alert ID.")
        return

    # SET
    if sub == "set":
        if len(args) < 4:
            await update.message.reply_text("Usage: /alert set <coin> <price> <above|below>")
            return

        symbol    = args[1]
        direction = args[3].lower()

        if direction not in ("above", "below"):
            await update.message.reply_text("Direction must be *above* or *below*.", parse_mode="Markdown")
            return
        try:
            target = float(args[2])
        except ValueError:
            await update.message.reply_text("❌ Invalid price value.")
            return

        # Free tier: max 1 alert
        if not is_premium(u.id) and count_alerts(u.id) >= 1:
            await update.message.reply_text(
                "🔒 *Free users can only set 1 alert.*\n\nUpgrade with /subscribe to set unlimited alerts. ⭐",
                parse_mode="Markdown",
            )
            return

        coin_id = resolve_coin(symbol)
        add_alert(u.id, coin_id, symbol, target, direction)
        await update.message.reply_text(
            f"✅ Alert set!\n*{symbol.upper()}* {direction} *${target:,.4f}*\n\nI'll notify you when triggered.",
            parse_mode="Markdown",
        )
        return

    await update.message.reply_text("Unknown subcommand. Try /alert set, /alert list, or /alert cancel.")

# ── BACKGROUND: CHECK ALERTS ──────────────────────────────────────────────────
async def check_alerts(ctx: ContextTypes.DEFAULT_TYPE):
    """Runs every 60 seconds. Checks all alerts and notifies users."""
    rows = get_all_alerts()
    if not rows:
        return

    # Group by coin_id to minimize API calls
    coins = {}
    for aid, uid, coin_id, sym, tgt, dire in rows:
        if coin_id not in coins:
            data = get_price(coin_id)
            coins[coin_id] = data.get("usd") if data else None

    for aid, uid, coin_id, sym, tgt, dire in rows:
        current = coins.get(coin_id)
        if current is None:
            continue
        triggered = (dire == "above" and current >= tgt) or \
                    (dire == "below" and current <= tgt)
        if triggered:
            try:
                await ctx.bot.send_message(
                    uid,
                    f"🔔 *Alert Triggered!*\n\n"
                    f"*{sym}* is now *${current:,.4f}*\n"
                    f"Your target: {dire} *${tgt:,.4f}* ✅",
                    parse_mode="Markdown",
                )
            except Exception:
                pass
            delete_alert(aid)

# ── ADMIN COMMANDS ────────────────────────────────────────────────────────────
async def users_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Admin only.")
        return
    all_u   = get_all_users()
    total   = len(all_u)
    premium = sum(1 for u in all_u if u[3])
    lines   = [f"👥 *Users: {total}*  |  ⭐ Premium: {premium}\n"]
    for uid, uname, name, prem, joined in all_u:
        tier = "⭐" if prem else "🆓"
        lines.append(f"{tier} `{uid}` — @{uname or name} — {joined[:10]}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

async def grant(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Admin only.")
        return
    if not ctx.args:
        await update.message.reply_text("Usage: /grant <user_id>")
        return
    try:
        tid = int(ctx.args[0])
        set_premium(tid, True)
        await update.message.reply_text(f"✅ `{tid}` is now Premium.", parse_mode="Markdown")
        await ctx.bot.send_message(tid, "🎉 Your *Premium* access is now active! Type /help to explore.", parse_mode="Markdown")
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID.")

async def revoke(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Admin only.")
        return
    if not ctx.args:
        await update.message.reply_text("Usage: /revoke <user_id>")
        return
    try:
        tid = int(ctx.args[0])
        set_premium(tid, False)
        await update.message.reply_text(f"✅ Premium revoked for `{tid}`.", parse_mode="Markdown")
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID.")


# ── MAIN ──────────────────────────────────────────────────────────────────────
def main():
    init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start",     start))
    app.add_handler(CommandHandler("help",      help_cmd))
    app.add_handler(CommandHandler("price",     price))
    app.add_handler(CommandHandler("subscribe", subscribe))
    app.add_handler(CommandHandler("signals",   signals))
    app.add_handler(CommandHandler("market",    market))
    app.add_handler(CommandHandler("alert",     alert))
    app.add_handler(CommandHandler("users",     users_cmd))
    app.add_handler(CommandHandler("grant",     grant))
    app.add_handler(CommandHandler("revoke",    revoke))

    # Background job: check alerts every 60 seconds
    app.job_queue.run_repeating(check_alerts, interval=60, first=10)

    print("🤖 CryptoSignal Bot is running... Press Ctrl+C to stop.")
    app.run_polling()

if __name__ == "__main__":
    main()