#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Smart Liker Bot v6 — لایکر هوشمند، طبیعی و مبتنی بر ویو
════════════════════════════════════════════════════════════════════
• تعداد ریکشن‌ها متناسب با ویو واقعی پست است (ویو ↑ → ریکشن ↑)
• از شروع تا پایان خودکار: تأخیر اولیه ← پایش ویو ← ریکشن‌های پراکنده ← توقف
• وقتی ویو دیگر رشد نکند، جلسه خودش تمام می‌شود
• اگر ویو در دسترس نبود (کانال خصوصی) → منحنی طبیعی جایگزین
• حالت خودکار: اگر ربات اصلی ادمین کانال باشد، بدون فوروارد هم کار می‌کند

توکن‌ها: لیست HARDCODED_TOKENS داخل همین فایل (+ اختیاری: tokens.txt،
         متغیر BOT_TOKENS یا TOKEN_1 … TOKEN_200 که به انتهای لیست اضافه می‌شوند)
"""

import os
import re
import math
import time
import asyncio
import random
import hashlib
import logging
import threading
from collections import deque

import httpx
from flask import Flask, request
from telegram import Bot, ReactionTypeEmoji, Update
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TimedOut
from telegram.ext import Application, CommandHandler, MessageHandler, filters

logging.basicConfig(format="%(asctime)s [%(levelname)s] %(message)s", level=logging.INFO)
log = logging.getLogger("SmartLiker")


# ══════════════════════════════════════════════════════════════════════
# ⚙️ تنظیمات (همه با متغیر محیطی قابل تغییر)
# ══════════════════════════════════════════════════════════════════════
def _f(name, default):
    return float(os.environ.get(name, default))


RATIO_MIN = _f("RATIO_MIN", 0.25)       # نسبت ریکشن به ویو (حداقل) ≈ ۲۵٪
RATIO_MAX = _f("RATIO_MAX", 0.45)       # نسبت ریکشن به ویو (حداکثر) ≈ ۴۵٪
FIRST_DELAY = (10, 25)                  # ثانیه تا اولین ریکشن
GAP = (2.0, 14.0)                       # فاصله‌ی بین ریکشن‌های پشت‌سرهم (ثانیه)
POLL_MIN, POLL_MAX = 20.0, 90.0         # فاصله‌ی چک کردن ویو (به‌تدریج بیشتر می‌شود)
MIN_SESSION = _f("MIN_SESSION", 600)    # حداقل مدت جلسه (ثانیه) قبل از تشخیص توقف رشد
MAX_SESSION = _f("MAX_SESSION", 5400)   # حداکثر مدت جلسه (۹۰ دقیقه)
STALL_POLLS = 4                         # چند چک پشت‌سرهم بدون رشد ویو = پایان
CURVE_FRACTION = (0.45, 0.80)           # حالت بدون ویو: چند درصد ربات‌ها ریکشن بزنند
CURVE_TAU = (240, 600)                  # حالت بدون ویو: سرعت رشد منحنی (ثانیه)
MAX_RETRIES = 3

AUTO_MODE = os.environ.get("AUTO_MODE", "1") == "1"          # واکنش خودکار به پست جدید کانال
AUTO_CHANNELS = {c.strip().lower().lstrip("@") for c in os.environ.get("AUTO_CHANNELS", "").split(",") if c.strip()}
ADMIN_IDS = {int(x) for x in re.findall(r"\d+", os.environ.get("ADMIN_IDS", ""))}  # خالی = همه

# وزن ریکشن‌ها (❤️ غالب، بقیه کم‌تر؛ مثل رفتار واقعی کاربران)
REACTION_WEIGHTS = {"❤️": 56, "🔥": 14, "👍": 12, "👏": 6, "🙏": 4, "🥰": 3, "😍": 2, "🎉": 2, "💯": 1}
_EMOJIS = list(REACTION_WEIGHTS)
_WEIGHTS = list(REACTION_WEIGHTS.values())


# ══════════════════════════════════════════════════════════════════════
# 🔑 توکن‌ها
# ══════════════════════════════════════════════════════════════════════
TOKEN_RE = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,}")


# توکن‌ها (اولی = ربات اصلی و باید ادمین کانال باشد؛ بقیه فقط عضو کانال)
HARDCODED_TOKENS = [
    "8504586965:AAGPWZl2m1ag0bim3IZ9gUARPyatDB5GPPc",  # ربات اصلی
    "8977670673:AAHmUCp4I9K-LZbui0DS17zvTyaYt4CSwfw",  # TOKEN_2
    "7276868854:AAEYeHXcvwjN35sq_CcBWewGVmQuXqQcgm8",  # TOKEN_3
    "8501873739:AAEVgQQ2vKiZhCtViE-NfzRe7RtCA813MCM",  # TOKEN_4
    "8617939621:AAG0P6rl6WCX4nWnD0X3mnmZ-ii9cx_u3qw",  # TOKEN_5
    "8938641269:AAFHeeKMr1zWKIXacn8FiNcx6fhz2DepYF0",  # TOKEN_6
    "8812461262:AAGb_9XP38sQUpcKe5JJmSz0vp_6lArrguI",  # TOKEN_7
    "8614754345:AAFnMGqqzty-vR7SEmjN4NY0U-EhI0rhYlo",  # TOKEN_8
    "8899642552:AAGChO_p_UPtHbOftUoBZzBLm-lFs5dxIqo",  # TOKEN_9
    "8880007544:AAGE-w6fZrnsT2oeIlXKyZWX0dKZHcJUqtA",  # TOKEN_10
    "8812675366:AAGc3mEFghotDEmCI1F5FmDsDqg7bhAnLJM",  # TOKEN_11
    "8256189527:AAHkrXQ_2-YQpf8VxLzqcVSZ4er3hXnDNGw",  # TOKEN_12
    "8686837562:AAHUx-YR3IBDBbfF2KcyXNl2rViuFzN9MSg",  # TOKEN_13
    "8495660126:AAEkSKTTCaTxxp-7J_qaXwQIv61ItPl918M",  # TOKEN_14
    "8939935419:AAGHiZ3UPefkI0Od9NCKHGmVE95wjH0UxD4",  # TOKEN_15
    "8892889528:AAH82IXcDBROGycWeQNfWe7h30odKxj8mxA",  # TOKEN_16
    "8941229229:AAHoJIs2ZMr_7bpvtQoEx-OlOfgsHpw4F1w",  # TOKEN_17
    "8768512582:AAHkCifiROCZXlqPzHtA0MW69M-7RxCtdUA",  # TOKEN_18
    "8387542329:AAHNkOaRd4D5VKZWKIbNhnPmERv8ia1dxeE",  # TOKEN_19
    "8911189546:AAHJDYtsNZmc-UGi6PH2AYIMF1ePS-Q0Y14",  # TOKEN_20
    "8924052979:AAFU_IoHeo-j3JMqxWI0HPgYGOZVApRSGKw",  # TOKEN_21
    "8938358915:AAH1otpQqtZNZwOb9QLskBIfOeEGxc3IJu4",  # TOKEN_22
    "8509500523:AAEFW62GxMFqlmSvyd46HqyI3Htwo-n_ZbU",  # TOKEN_23
]

def load_tokens():
    found = list(HARDCODED_TOKENS)
    path = os.environ.get("TOKENS_FILE", "tokens.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            found += TOKEN_RE.findall(fh.read())
    found += TOKEN_RE.findall(os.environ.get("BOT_TOKENS", ""))
    for i in range(1, 201):
        found += TOKEN_RE.findall(os.environ.get(f"TOKEN_{i}", ""))
    seen, out = set(), []
    for t in found:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


BOT_TOKENS = load_tokens()
log.info(f"📋 توکن‌های بارگذاری‌شده: {len(BOT_TOKENS)}")

_bot_cache = {}
_active = set()                      # (chat_id, msg_id) جلسه‌های در حال اجرا
_done_recent = {}                    # جلوگیری از اجرای دوباره‌ی یک پست
_stats = {"sessions": 0, "reactions": 0, "errors": 0}
_http = None


def get_bot(token):
    if token not in _bot_cache:
        _bot_cache[token] = Bot(token)
    return _bot_cache[token]


def get_http():
    global _http
    if _http is None:
        _http = httpx.AsyncClient(
            timeout=10, follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"},
        )
    return _http


# ══════════════════════════════════════════════════════════════════════
# 👁 خواندن ویو پست (کانال‌های عمومی)
# ══════════════════════════════════════════════════════════════════════
_VIEWS_RE = re.compile(r'tgme_widget_message_views">\s*([\d.,]+\s*[KkMm]?)\s*<')


def parse_count(s):
    s = s.strip().replace(",", "")
    mult = 1
    if s and s[-1] in "kK":
        mult, s = 1_000, s[:-1]
    elif s and s[-1] in "mM":
        mult, s = 1_000_000, s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return None


async def fetch_views(username, msg_id):
    if not username:
        return None
    try:
        r = await get_http().get(f"https://t.me/{username}/{msg_id}", params={"embed": "1", "mode": "tme"})
        m = _VIEWS_RE.search(r.text)
        return parse_count(m.group(1)) if m else None
    except Exception as e:
        log.debug(f"views fetch failed: {e}")
        return None


# ══════════════════════════════════════════════════════════════════════
# 🚀 ارسال ریکشن
# ══════════════════════════════════════════════════════════════════════
async def try_reaction(token, chat_id, msg_id, idx):
    """True = موفق | False = این ربات قابل استفاده نیست"""
    bot = get_bot(token)
    emoji = random.choices(_EMOJIS, _WEIGHTS)[0]
    for attempt in range(MAX_RETRIES):
        try:
            await bot.set_message_reaction(
                chat_id=chat_id, message_id=msg_id,
                reaction=[ReactionTypeEmoji(emoji=emoji)], is_big=False,
            )
            _stats["reactions"] += 1
            return True
        except RetryAfter as e:
            ra = e.retry_after
            wait = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
            log.warning(f"⏳ Bot {idx}: rate limit {wait:.0f}s")
            await asyncio.sleep(wait + random.uniform(1, 3))
        except (TimedOut, NetworkError):
            await asyncio.sleep(random.uniform(1.5, 4))
        except (Forbidden, BadRequest) as e:
            log.warning(f"❌ Bot {idx}: {str(e)[:90]}")
            _stats["errors"] += 1
            return False
        except Exception as e:
            log.warning(f"❌ Bot {idx}: {str(e)[:90]}")
            if attempt == MAX_RETRIES - 1:
                _stats["errors"] += 1
                return False
            await asyncio.sleep(random.uniform(1.5, 4))
    return False


# ══════════════════════════════════════════════════════════════════════
# 🧠 هسته: یک جلسه‌ی کامل برای یک پست
# ══════════════════════════════════════════════════════════════════════
async def run_session(chat_id, msg_id, username=None, progress=None):
    n = len(BOT_TOKENS)
    queue = deque(random.sample(range(n), n))       # ترتیب تصادفی ربات‌ها؛ هر ربات حداکثر یک‌بار
    ratio = random.uniform(RATIO_MIN, RATIO_MAX)    # شخصیت این پست
    t0 = time.monotonic()
    sent = dead = consec_fail = 0
    history = []                                    # (زمان، ویو)
    last_views = None
    mode = None
    curve_final = curve_tau = 0
    reason = "پایان"

    await asyncio.sleep(random.uniform(*FIRST_DELAY))

    while True:
        elapsed = time.monotonic() - t0

        # ── ۱) هدف فعلی را حساب کن ────────────────────────────────
        views = await fetch_views(username, msg_id)
        if views is not None:
            last_views = views
            history.append((elapsed, views))
        if mode is None:                            # اولین بار: حالت را مشخص کن
            if last_views is not None:
                mode = "views"
            else:
                mode = "curve"
                curve_final = max(1, round(n * random.uniform(*CURVE_FRACTION)))
                curve_tau = random.uniform(*CURVE_TAU)
            if progress:
                await progress(mode, last_views, ratio, curve_final)

        if mode == "views":
            v = last_views or 0
            target = min(n, max(1, round(v * ratio)))
        else:
            target = min(curve_final, max(1, math.ceil(curve_final * (1 - math.exp(-elapsed / curve_tau)))))

        # ── ۲) ریکشن‌های عقب‌افتاده را پراکنده بفرست ───────────────
        pending = target - sent
        while pending > 0 and queue:
            idx = queue.popleft()
            if await try_reaction(BOT_TOKENS[idx], chat_id, msg_id, idx + 1):
                sent += 1
                pending -= 1
                consec_fail = 0
                log.info(f"✅ {sent}/{target} (ویو: {last_views}) → Bot {idx + 1}")
            else:
                dead += 1
                consec_fail += 1
                if consec_fail >= 6 and sent == 0:
                    return dict(sent=sent, dead=dead, views=last_views, mode=mode,
                                secs=time.monotonic() - t0, reason="ربات‌ها به پست دسترسی ندارند")
            if pending > 0:
                await asyncio.sleep(random.uniform(GAP[0], max(GAP[0] + 1, GAP[1] - pending)))

        # ── ۳) شرط‌های پایان ───────────────────────────────────────
        elapsed = time.monotonic() - t0
        if sent + dead >= n or not queue:
            reason = "همه‌ی ربات‌ها استفاده شدند"
            break
        if elapsed >= MAX_SESSION:
            reason = "پایان زمان جلسه"
            break
        if mode == "curve" and sent >= curve_final:
            reason = "منحنی کامل شد"
            break
        if mode == "views" and elapsed >= MIN_SESSION and len(history) > STALL_POLLS:
            old = history[-1 - STALL_POLLS][1]
            if history[-1][1] <= old * 1.02 + 1:
                reason = "رشد ویو متوقف شد"
                break

        # ── ۴) صبر تا چک بعدی (به‌تدریج کندتر) ─────────────────────
        interval = min(POLL_MAX, POLL_MIN + elapsed / 30) * random.uniform(0.8, 1.25)
        await asyncio.sleep(interval)

    return dict(sent=sent, dead=dead, views=last_views, mode=mode,
                secs=time.monotonic() - t0, reason=reason)


async def session_job(chat_id, msg_id, username=None, progress=None, finish=None):
    key = (chat_id, msg_id)
    if key in _active or time.time() - _done_recent.get(key, 0) < 6 * 3600:
        return None
    _active.add(key)
    _stats["sessions"] += 1
    try:
        res = await run_session(chat_id, msg_id, username, progress)
        _done_recent[key] = time.time()
        log.info(f"🎯 {key}: {res}")
        if finish:
            await finish(res)
        return res
    except Exception as e:
        log.error(f"❌ session error: {e}", exc_info=True)
    finally:
        _active.discard(key)


# ══════════════════════════════════════════════════════════════════════
# 🔍 استخراج اطلاعات پست از فوروارد
# ══════════════════════════════════════════════════════════════════════
def get_forward_info(message):
    origin = getattr(message, "forward_origin", None)
    if origin is not None:
        chat = getattr(origin, "chat", None)
        mid = getattr(origin, "message_id", None)
        if chat and mid:
            return chat.id, mid, chat.username
    chat = getattr(message, "forward_from_chat", None)
    mid = getattr(message, "forward_from_message_id", None)
    if chat and mid:
        return chat.id, mid, chat.username
    return None, None, None


def _fmt_secs(s):
    s = int(s)
    return f"{s // 60} دقیقه و {s % 60} ثانیه" if s >= 60 else f"{s} ثانیه"


def _allowed(user):
    return not ADMIN_IDS or (user and user.id in ADMIN_IDS)


# ══════════════════════════════════════════════════════════════════════
# 🤖 هندلرها
# ══════════════════════════════════════════════════════════════════════
async def cmd_start(update: Update, context):
    if not _allowed(update.effective_user):
        return
    await update.message.reply_text(
        f"👋 <b>لایکر هوشمند فعال است</b>\n\n"
        f"🤖 ربات‌های متصل: <b>{len(BOT_TOKENS)}</b>\n\n"
        f"📌 یک پست از کانال را برای من <b>فوروارد</b> کنید.\n"
        f"من ویو پست را زیر نظر می‌گیرم و هم‌گام با رشد ویو، ریکشن‌ها را "
        f"به‌صورت طبیعی و پراکنده می‌زنم؛ وقتی ویو دیگر بالا نرفت، خودم تمام می‌کنم.\n\n"
        f"{'⚡ حالت خودکار روشن است: اگر من ادمین کانال باشم، پست‌های جدید بدون فوروارد هم پردازش می‌شوند.' if AUTO_MODE else ''}\n\n"
        f"📊 /status — وضعیت",
        parse_mode="HTML",
    )


async def cmd_status(update: Update, context):
    if not _allowed(update.effective_user):
        return
    await update.message.reply_text(
        f"📊 <b>وضعیت</b>\n\n"
        f"🤖 ربات‌ها: <b>{len(BOT_TOKENS)}</b>\n"
        f"🔄 جلسه‌های فعال: <b>{len(_active)}</b>\n"
        f"📨 جلسه‌های کل: <b>{_stats['sessions']}</b>\n"
        f"👍 ریکشن‌های ارسالی: <b>{_stats['reactions']}</b>\n"
        f"❌ خطاها: <b>{_stats['errors']}</b>",
        parse_mode="HTML",
    )


async def forward_handler(update: Update, context):
    message = update.message
    if not message or not _allowed(update.effective_user):
        return
    chat_id, msg_id, username = get_forward_info(message)
    if not chat_id:
        if message.forward_origin or message.forward_date:
            await message.reply_text("❌ اطلاعات پست اصلی قابل استخراج نیست. پست را از خود <b>کانال</b> فوروارد کنید.", parse_mode="HTML")
        else:
            await message.reply_text("📌 یک پست از کانال را فوروارد کنید. /start برای راهنما", parse_mode="HTML")
        return
    if (chat_id, msg_id) in _active:
        await message.reply_text("⏳ این پست همین الان در حال پردازش است.")
        return

    status = await message.reply_text("🔎 در حال بررسی پست...")

    async def progress(mode, views, ratio, curve_final):
        if mode == "views":
            txt = (f"✅ <b>شروع شد</b>\n👁 ویو فعلی: <b>{views}</b>\n"
                   f"🎯 ریکشن‌ها هم‌گام با رشد ویو (≈ {ratio * 100:.1f}٪) زده می‌شوند.")
        else:
            txt = (f"✅ <b>شروع شد</b>\n⚠️ ویو در دسترس نیست (کانال خصوصی؟)\n"
                   f"🎯 حالت منحنی طبیعی — حدود <b>{curve_final}</b> ریکشن.")
        try:
            await status.edit_text(txt, parse_mode="HTML")
        except Exception:
            pass

    async def finish(res):
        try:
            await status.edit_text(
                f"🎯 <b>پایان</b> ({res['reason']})\n"
                f"👍 ریکشن موفق: <b>{res['sent']}</b>\n"
                f"❌ ربات ناموفق: <b>{res['dead']}</b>\n"
                f"👁 ویو نهایی: <b>{res['views'] if res['views'] is not None else '—'}</b>\n"
                f"⏱ مدت: <b>{_fmt_secs(res['secs'])}</b>",
                parse_mode="HTML",
            )
        except Exception:
            pass

    context.application.create_task(session_job(chat_id, msg_id, username, progress, finish))


async def channel_post_handler(update: Update, context):
    post = update.channel_post
    if not post or not AUTO_MODE:
        return
    uname = (post.chat.username or "").lower()
    if AUTO_CHANNELS and uname not in AUTO_CHANNELS and str(post.chat.id) not in AUTO_CHANNELS:
        return
    log.info(f"⚡ پست جدید در {post.chat.id}/{post.message_id}")
    context.application.create_task(session_job(post.chat.id, post.message_id, post.chat.username))


# ══════════════════════════════════════════════════════════════════════
# 🌐 Flask
# ══════════════════════════════════════════════════════════════════════
flask_app = Flask(__name__)


@flask_app.route("/")
def home():
    return f"🤖 Smart Liker v6 | bots={len(BOT_TOKENS)} | active={len(_active)} | reactions={_stats['reactions']}", 200


@flask_app.route("/health")
def health():
    return {"status": "ok", "bots": len(BOT_TOKENS), "active": len(_active), "stats": _stats}, 200


# ══════════════════════════════════════════════════════════════════════
# 🎯 Main
# ══════════════════════════════════════════════════════════════════════
def main():
    if not BOT_TOKENS:
        log.error("❌ هیچ توکنی پیدا نشد! فایل tokens.txt بسازید یا BOT_TOKENS را تنظیم کنید.")
        return

    main_token = BOT_TOKENS[0]
    application = Application.builder().token(main_token).concurrent_updates(True).build()
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("status", cmd_status))
    application.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, forward_handler))
    application.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST, channel_post_handler))

    async def on_error(update, context):
        log.error(f"❌ {context.error}", exc_info=context.error)
    application.add_error_handler(on_error)

    allowed = ["message", "channel_post"]
    webhook_url = os.environ.get("RENDER_EXTERNAL_URL")

    if not webhook_url:
        log.warning("⚠️ RENDER_EXTERNAL_URL تنظیم نشده → polling")
        application.run_polling(allowed_updates=allowed, drop_pending_updates=True)
        return

    secret = hashlib.sha256(main_token.encode()).hexdigest()[:32]   # توکن هرگز در URL نمی‌آید
    loop = asyncio.new_event_loop()
    threading.Thread(target=lambda: (asyncio.set_event_loop(loop), loop.run_forever()), daemon=True).start()

    @flask_app.route(f"/wh/{secret}", methods=["POST"])
    def telegram_webhook():
        if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
            return "forbidden", 403
        try:
            update = Update.de_json(request.get_json(force=True), application.bot)
            asyncio.run_coroutine_threadsafe(application.process_update(update), loop)
        except Exception as e:
            log.error(f"❌ webhook: {e}", exc_info=True)
        return "OK", 200

    async def boot():
        await application.initialize()
        await application.start()
        await application.bot.delete_webhook(drop_pending_updates=True)
        await asyncio.sleep(1)
        await application.bot.set_webhook(
            url=webhook_url.rstrip("/") + f"/wh/{secret}",
            secret_token=secret, allowed_updates=allowed, drop_pending_updates=True,
        )
        log.info("🤖 Bot ready ✅ (webhook)")

    asyncio.run_coroutine_threadsafe(boot(), loop).result(timeout=40)
    port = int(os.environ.get("PORT", 10000))
    flask_app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
