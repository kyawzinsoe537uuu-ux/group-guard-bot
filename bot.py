import json
import os
import re
import threading
import time
from flask import Flask
import telebot
from telebot import types

# ================= CONFIG =================
BOT_TOKEN = "9236036251:AAFUlZgn3-KPXzD8K2B1MtcmcB8aaGtvt8M"
OWNER_ID = 6796826787
DATA_FILE = "bot_data.json"
START_IMAGE_FILE = "start_logo.jpeg"  # GitHub Repo ထဲရှိ ပုံဖိုင်နာမည်နှင့် တစ်ထပ်တည်းထားပါ
# ==========================================

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

BAD_WORDS_18 = [
    "18+", "xxx", "porn", "sex", "nude", "hentai", "adult", "sexvideo",
    "စောက်", "လီး", "ဖာ", "လိုး", "ညစ်ညမ်း", "အပြာကား", "အပြာ", "18plus"
]

AD_WORDS = [
    "dm လာပါ", "dm မှာ", "အရောင်း", "အဝယ်", "ကော်မရှင်", "ရှယ်ယာ",
    "လောင်းကစား", "slot", "casino", "1xbet", "promo", "promotion",
    "discount", "ဝယ်ယူရန်", "ဆက်သွယ်ရန်", "အမြတ်"
]

broadcast_state = {}
flood_tracker = {}  # "chat_id:user_id": [timestamps]
all_call_cooldown = {}  # "chat_id": last_timestamp

# --- Flask Keep-Alive for Render Web Service ---
app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is running on Render!"

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)


# --- JSON Storage ---
def load_data():
    default = {
        "users": [],
        "groups": {},
        "group_members": {},  # "chat_id": {"user_id": "first_name"}
        "warns": {},
        "welcomes": {},
        "rules": {},
        "settings": {}
    }
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                for k, v in default.items():
                    d.setdefault(k, v)
                return d
        except Exception:
            pass
    return default

def save_data(d):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

data = load_data()

def track_group_member(chat_id, user):
    if not user or getattr(user, "is_bot", False):
        return
    cid = str(chat_id)
    members = data["group_members"].setdefault(cid, {})
    uid_str = str(user.id)
    name = user.first_name or "User"
    if members.get(uid_str) != name:
        members[uid_str] = name
        save_data(data)

def get_group_settings(chat_id):
    cid = str(chat_id)
    cfg = data["settings"].setdefault(cid, {"antiforward": False, "goodbye": False})
    cfg.setdefault("antiforward", False)
    cfg.setdefault("goodbye", False)
    save_data(data)
    return cfg

def notify_owner(text):
    try:
        bot.send_message(OWNER_ID, f"🔔 <b>Owner Log</b>\n{text}", disable_web_page_preview=True)
    except Exception:
        pass

def track_user(user_id):
    if user_id not in data["users"]:
        data["users"].append(user_id)
        save_data(data)

def track_group(chat):
    cid = str(chat.id)
    get_group_settings(chat.id)
    data["group_members"].setdefault(cid, {})
    link = ""
    if getattr(chat, "username", None):
        link = f"https://t.me/{chat.username}"
    else:
        try:
            link = bot.export_chat_invite_link(chat.id)
        except Exception:
            link = "Link မရပါ (Bot ကို Invite permission ပေးပါ)"

    old = data["groups"].get(cid, {})
    if old.get("title") != chat.title or old.get("link") != link:
        data["groups"][cid] = {"title": chat.title or "No Title", "link": link}
        save_data(data)

def is_admin(chat_id, user_id):
    if user_id == OWNER_ID:
        return True
    try:
        m = bot.get_chat_member(chat_id, user_id)
        return m.status in ("administrator", "creator")
    except Exception:
        return False

def contains_link(text):
    if not text:
        return False
    pattern = r"(https?://\S+|www\.\S+|t\.me/\S+|@\w+)"
    return re.search(pattern, text, re.IGNORECASE) is not None

def contains_18_plus(text):
    if not text:
        return False
    low = text.lower()
    return any(w in low for w in BAD_WORDS_18)

def contains_ad(text):
    if not text:
        return False
    low = text.lower()
    return any(w in low for w in AD_WORDS)

def is_forwarded(message):
    return bool(
        getattr(message, "forward_from", None)
        or getattr(message, "forward_from_chat", None)
        or getattr(message, "forward_sender_name", None)
        or getattr(message, "forward_origin", None)
    )

def mute_user(chat_id, user_id, seconds):
    until = int(time.time()) + seconds
    bot.restrict_chat_member(
        chat_id,
        user_id,
        until_date=until,
        permissions=types.ChatPermissions(can_send_messages=False)
    )

def unmute_user(chat_id, user_id):
    bot.restrict_chat_member(
        chat_id,
        user_id,
        until_date=0,
        permissions=types.ChatPermissions(
            can_send_messages=True,
            can_send_media_messages=True,
            can_send_polls=True,
            can_send_other_messages=True,
            can_add_web_page_previews=True,
            can_change_info=False,
            can_invite_users=True,
            can_pin_messages=False
        )
    )

def parse_welcome_raw(raw_text):
    parts = [p.strip() for p in (raw_text or "").split("|")]
    text = parts[0] if len(parts) >= 1 else ""
    btn_text = parts[1] if len(parts) >= 2 and parts[1] else None
    btn_url = parts[2] if len(parts) >= 3 and parts[2] else None
    return text, btn_text, btn_url

def get_user_profile_photo_id(user_id):
    try:
        photos = bot.get_user_profile_photos(user_id, limit=1)
        if photos and photos.total_count > 0 and photos.photos:
            return photos.photos[0][-1].file_id
    except Exception:
        pass
    return None

def send_custom_welcome(chat_id, member_obj, group_title):
    cid = str(chat_id)
    cfg = data["welcomes"].get(cid)

    member_name = getattr(member_obj, "first_name", None) or "User"
    raw_username = getattr(member_obj, "username", None)
    username_display = f"@{raw_username}" if raw_username else member_name
    user_id = getattr(member_obj, "id", 0)
    mention = f'<a href="tg://user?id={user_id}">{member_name}</a>' if user_id else member_name

    if isinstance(cfg, dict):
        raw_text = cfg.get("text", "")
        custom_photo_id = cfg.get("photo")
    elif isinstance(cfg, str):
        raw_text = cfg
        custom_photo_id = None
    else:
        raw_text = (
            "👋 မင်္ဂလာပါ {mention}!\n"
            "• နာမည်: <b>{name}</b>\n"
            "• Username: <b>{username}</b>\n"
            "• Group: <b>{group}</b>\n\n"
            "📌 Link များ၊ ကြော်ငြာများနှင့် 18+ စာများ မပို့ရပါ။"
        )
        custom_photo_id = None

    text_tpl, btn_text, btn_url = parse_welcome_raw(raw_text)
    final_text = (
        text_tpl
        .replace("{mention}", mention)
        .replace("{name}", member_name)
        .replace("{username}", username_display)
        .replace("{group}", group_title or "Group")
    )

    markup = None
    if btn_text and btn_url and (btn_url.startswith("http://") or btn_url.startswith("https://")):
        final_url = btn_url.replace("{name}", member_name).replace("{username}", raw_username or member_name)
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton(btn_text, url=final_url))

    profile_photo_id = get_user_profile_photo_id(user_id) if user_id else None
    photo_to_send = profile_photo_id or custom_photo_id

    if photo_to_send:
        try:
            bot.send_photo(chat_id, photo_to_send, caption=final_text or None, reply_markup=markup)
            return
        except Exception:
            pass

    if final_text:
        bot.send_message(chat_id, final_text, reply_markup=markup, disable_web_page_preview=False)


def get_pre_start_note():
    return (
        "Gpအတွက်အသုံးဝင်သည့် Botမလို /Start နိပ်လိုက်ပါ။ "
        "အသုံးပြုသည့်တစ်ယောက်ချင်းဆီကိုကျေးဇူးအထူးတင်ပါသည်။ "
        "ဖိတ်စာများဖိတ်ပေးသည်ကြော်ညာခတစ်သက် လုံးဝမယူပါ။"
    )

def get_start_caption(user_name):
    safe_name = user_name or "User"
    return (
        f"{get_pre_start_note()}\n\n"
        f"🛡️ မင်္ဂလာပါ! <b>{safe_name}</b>\n\n"
        "Group ထဲမှာ 18+၊ Link၊ နဲ့ Spam Bot တွေကို ကာကွယ်ပေးပြီး "
        "စာ / ပုံ / Link တွေနဲ့ Welcome ကြိုဆိုပေးမည့် Bot ဖြစ်ပါသည်။ "
        "Bot အသုံးပြုနည်းနဲ့ အလုပ်လုပ်ပုံကို အောက်ပါခလုပ်များကို နှိပ်ပြီး ကြည့်နိုင်ပါသည်။"
    )

def get_usage_text():
    return (
        "📖 <b>Bot အသုံးပြုနည်း</b>\n\n"
        "1️⃣ <b>Add me to Group</b> နှိပ်ပြီး Group ထဲထည့်ကာ <b>Admin</b> ပေးပါ "
        "(Delete messages, Restrict members, Invite via link)။\n"
        "2️⃣ <code>/all [စာသား]</code> — Admin သီးသန့် Member များကို တစ်ပြိုင်တည်း ခေါ်ရန်။\n"
        "3️⃣ <code>/setwelcome</code> ဖြင့် စာ / ပုံ / Link / Button များဖြင့် Welcome ပြင်ပါ "
        "(<code>{name}</code>, <code>{username}</code>, <code>{group}</code>, <code>{mention}</code> သုံးနိုင်သည်)။\n"
        "4️⃣ <code>/setrules</code> နဲ့ စည်းကမ်းသတ်မှတ်ပြီး <code>/rules</code> နဲ့ ကြည့်ပါ။\n"
        "5️⃣ <code>/antiforward on|off</code> နဲ့ <code>/goodbye on|off</code> ချိန်ပါ။\n"
        "6️⃣ Member Message ကို Reply လုပ်ပြီး <code>/mute [မိနစ်]</code>, <code>/unmute</code>, "
        "<code>/ban</code>, <code>/unwarn</code>, <code>/del</code> သုံးပါ။\n"
        "7️⃣ Owner အနေဖြင့် 👑 <b>Owner Panel</b> မှ Group စာရင်း (Name + Link) နှင့် "
        "Broadcast (စာ / ပုံ / Forward) ပို့နိုင်ပါသည်။"
    )

def get_how_it_works_text():
    return (
        "⚙️ <b>Bot အလုပ်လုပ်ပုံ</b>\n\n"
        "• <b>18+ စာများ:</b> ချက်ချင်းဖျက်ပြီး ၃ ကြိမ် သတိပေးမည်၊ ၃ ကြိမ်ပြည့်ရင် ၁ နာရီ Mute လုပ်မည်။\n"
        "• <b>Link / ကြော်ငြာများ:</b> Link / @username / ကြော်ငြာစကားလုံးများကို ချက်ချင်းဖျက်ပြီး သတိပေးစာ ပြမည်။\n"
        "• <b>Flood:</b> ၅ စက္ကန့်အတွင်း စာ ၅ ကြောင်းဆက်တိုက်ပို့ရင် ၁၀ မိနစ် Mute လုပ်မည်။\n"
        "• <b>အခြား Bot များ:</b> Admin ဖြစ်နေလျှင်ပင် Group ထဲ စာဝင်လာပါက ဖျက်ပေးမည်။\n"
        "• <b>/all (Admin သီးသန့်):</b> Group ထဲရှိ မှတ်တမ်းဝင် Member များကို Mention ဖြင့် ခေါ်ပေးမည်။\n"
        "• <b>Welcome & Log:</b> ဝင်လာသူ၏ Profile ပုံ၊ နာမည်နှင့် Username ပါ ကြိုဆိုပေးပြီး "
        "ဖြစ်စဉ်များကို Owner ထံ Log ပို့ပေးမည်။"
    )


# --- Start Menu ---
def build_start_markup(user_id):
    bot_username = bot.get_me().username
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton(
            "➕ Bot ကို Group ထဲထည့်ရန် (Add me to Group)",
            url=f"https://t.me/{bot_username}?startgroup=true"
        ),
        types.InlineKeyboardButton("📖 Bot အသုံးပြုနည်း", callback_data="menu_usage"),
        types.InlineKeyboardButton("⚙️ Bot အလုပ်လုပ်ပုံ", callback_data="menu_how"),
    )
    if user_id == OWNER_ID:
        kb.add(types.InlineKeyboardButton("👑 Owner Panel (သီးသန့်)", callback_data="owner_panel"))
    return kb

def send_start_menu(chat_id, user_id, user_name):
    caption = get_start_caption(user_name)
    markup = build_start_markup(user_id)
    if START_IMAGE_FILE and os.path.exists(START_IMAGE_FILE):
        try:
            with open(START_IMAGE_FILE, "rb") as photo:
                bot.send_photo(chat_id, photo, caption=caption, reply_markup=markup)
            return
        except Exception:
            pass
    bot.send_message(chat_id, caption, reply_markup=markup)

def edit_menu_view(call, text, markup):
    msg = call.message
    if getattr(msg, "photo", None):
        try:
            bot.edit_message_caption(text, msg.chat.id, msg.message_id, reply_markup=markup)
            return
        except Exception:
            pass
    try:
        bot.edit_message_text(text, msg.chat.id, msg.message_id, reply_markup=markup)
    except Exception:
        pass

@bot.message_handler(commands=["start"])
def cmd_start(message):
    if message.chat.type == "private":
        track_user(message.from_user.id)
        send_start_menu(message.chat.id, message.from_user.id, message.from_user.first_name)
    else:
        track_group(message.chat)
        track_group_member(message.chat.id, message.from_user)
        bot.reply_to(
            message,
            f"{get_pre_start_note()}\n\n✅ Bot အလုပ်လုပ်နေပါပြီ။ Group ထဲတွင် <b>Admin</b> ပေးထားပါ။"
        )


# --- /all (Admin သီးသန့် လူခေါ်ခြင်း) ---
@bot.message_handler(commands=["all"])
def cmd_all(message):
    if message.chat.type not in ("group", "supergroup"):
        bot.reply_to(message, "Group ထဲမှာသာ သုံးလို့ရပါတယ်။")
        return

    track_group(message.chat)
    track_group_member(message.chat.id, message.from_user)

    if not is_admin(message.chat.id, message.from_user.id):
        bot.reply_to(message, "⛔ <code>/all</code> ကို <b>Admin</b> များသာ သုံးလို့ရပါသည်။")
        return

    cid = str(message.chat.id)
    now = time.time()
    last_ts = all_call_cooldown.get(cid, 0)
    if now - last_ts < 15:
        rem = int(15 - (now - last_ts))
        bot.reply_to(message, f"⏳ <code>/all</code> ကို <b>{rem} စက္ကန့်</b> ကြာမှ ထပ်ခေါ်နိုင်ပါမည်။")
        return
    all_call_cooldown[cid] = now

    parts = message.text.split(maxsplit=1)
    custom_note = parts[1].strip() if len(parts) > 1 else ""

    members_map = data.get("group_members", {}).get(cid, {})
    mentions = []
    for uid_str, m_name in members_map.items():
        try:
            uid_int = int(uid_str)
            safe_m = (m_name or "User").replace("<", "").replace(">", "")
            mentions.append(f'<a href="tg://user?id={uid_int}">{safe_m}</a>')
        except Exception:
            continue

    if not mentions:
        bot.reply_to(
            message,
            "ℹ️ ခေါ်ရန် Member စာရင်း မရှိသေးပါ။ Group ထဲတွင် စာပို့သူများ ရှိလာသည်နှင့် "
            "<code>/all</code> ဖြင့် ခေါ်နိုင်ပါမည်။"
        )
        return

    header = f"📣 <b>{custom_note}</b>\n\n" if custom_note else "📣 <b>Admin မှ အားလုံးကို ခေါ်နေပါသည် —</b>\n\n"
    batch_size = 15

    for idx in range(0, len(mentions), batch_size):
        chunk = mentions[idx:idx + batch_size]
        prefix = header if idx == 0 else "📣 <b>ဆက်လက်ခေါ်ယူခြင်း —</b>\n\n"
        try:
            bot.send_message(message.chat.id, prefix + " · ".join(chunk))
        except Exception:
            break
        if idx + batch_size < len(mentions):
            time.sleep(0.8)


# --- Welcome / Rules / Toggles / Admin Commands ---
@bot.message_handler(commands=["setwelcome"])
def cmd_setwelcome(message):
    if message.chat.type not in ("group", "supergroup"):
        bot.reply_to(message, "Group ထဲမှာသာ သုံးလို့ရပါတယ်။")
        return
    if not is_admin(message.chat.id, message.from_user.id):
        bot.reply_to(message, "⚠️ Admin များသာ Welcome ပြင်နိုင်ပါသည်။")
        return

    parts = message.text.split(maxsplit=1)
    raw_text = parts[1].strip() if len(parts) > 1 else ""

    photo_id = None
    if message.reply_to_message and message.reply_to_message.photo:
        photo_id = message.reply_to_message.photo[-1].file_id

    if not raw_text and not photo_id:
        bot.reply_to(
            message,
            "<b>Welcome စိတ်ကြိုက်ပြင်နည်း:</b>\n"
            "• စာ + Link: <code>/setwelcome မင်္ဂလာပါ {name} ({username})! &lt;a href=\"https://t.me/abc\"&gt;Link&lt;/a&gt;</code>\n"
            "• Button ပါထည့်ရန်: <code>/setwelcome ကြိုဆိုပါတယ် {name} | ဝင်ရန် | https://t.me/abc</code>\n"
            "• ပုံပါထည့်ရန်: ပုံတစ်ပုံကို Reply လုပ်ပြီး <code>/setwelcome ကြိုဆိုပါတယ် {name}</code> ရိုက်ပါ။"
        )
        return

    data["welcomes"][str(message.chat.id)] = {"text": raw_text, "photo": photo_id}
    save_data(data)
    bot.reply_to(message, "✅ Welcome (စာ / ပုံ / Link) ကို သိမ်းဆည်းပြီးပါပြီ။")


@bot.message_handler(commands=["setrules"])
def cmd_setrules(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id):
        bot.reply_to(message, "⚠️ Admin များသာ Rules သတ်မှတ်နိုင်ပါသည်။")
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        bot.reply_to(message, "သုံးပုံ: <code>/setrules 1. Link မချရ\n2. 18+ မတင်ရ</code>")
        return
    data["rules"][str(message.chat.id)] = parts[1].strip()
    save_data(data)
    bot.reply_to(message, "✅ Group စည်းကမ်းများကို သိမ်းဆည်းလိုက်ပါပြီ။")


@bot.message_handler(commands=["rules"])
def cmd_rules(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    rules_txt = data["rules"].get(str(message.chat.id))
    if not rules_txt:
        bot.reply_to(message, "📌 ဒီ Group အတွက် စည်းကမ်း သတ်မှတ်ထားခြင်း မရှိသေးပါ။")
        return
    bot.reply_to(message, f"📜 <b>{message.chat.title} စည်းကမ်းများ</b>\n\n{rules_txt}")


@bot.message_handler(commands=["antiforward"])
def cmd_antiforward(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id):
        bot.reply_to(message, "⚠️ Admin များသာ ချိန်ညှိနိုင်ပါသည်။")
        return
    cfg = get_group_settings(message.chat.id)
    parts = message.text.lower().split()
    if len(parts) >= 2 and parts[1] in ("on", "off"):
        cfg["antiforward"] = (parts[1] == "on")
        save_data(data)
    status = "ON (ဖျက်မည်)" if cfg["antiforward"] else "OFF (ခွင့်ပြုမည်)"
    bot.reply_to(message, f"↪️ Anti-Forward အခြေအနေ: <b>{status}</b>\n(ပြောင်းရန်: <code>/antiforward on</code> သို့မဟုတ် <code>/antiforward off</code>)")


@bot.message_handler(commands=["goodbye"])
def cmd_goodbye(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id):
        bot.reply_to(message, "⚠️ Admin များသာ ချိန်ညှိနိုင်ပါသည်။")
        return
    cfg = get_group_settings(message.chat.id)
    parts = message.text.lower().split()
    if len(parts) >= 2 and parts[1] in ("on", "off"):
        cfg["goodbye"] = (parts[1] == "on")
        save_data(data)
    status = "ON" if cfg["goodbye"] else "OFF"
    bot.reply_to(message, f"👋 Goodbye Message အခြေအနေ: <b>{status}</b>\n(ပြောင်းရန်: <code>/goodbye on</code> သို့မဟုတ် <code>/goodbye off</code>)")


@bot.message_handler(commands=["unwarn"])
def cmd_unwarn(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id) or not message.reply_to_message:
        return
    target = message.reply_to_message.from_user
    key = f"{message.chat.id}:{target.id}"
    data["warns"][key] = 0
    save_data(data)
    bot.reply_to(message.reply_to_message, f"✅ <b>{target.first_name}</b> ၏ Warn ကို ရှင်းလင်းလိုက်ပါပြီ။")


@bot.message_handler(commands=["mute"])
def cmd_mute(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id):
        bot.reply_to(message, "⚠️ Admin များသာ သုံးလို့ရပါသည်။")
        return
    if not message.reply_to_message:
        bot.reply_to(message, "Mute လုပ်လိုသော Member ၏ Message ကို Reply လုပ်ပြီး <code>/mute</code> (သို့) <code>/mute 30</code> ရိုက်ပါ။")
        return
    target = message.reply_to_message.from_user
    if is_admin(message.chat.id, target.id):
        bot.reply_to(message, "❌ Admin ကို Mute လုပ်လို့ မရပါ။")
        return
    parts = message.text.split()
    mins = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 60
    try:
        mute_user(message.chat.id, target.id, mins * 60)
        bot.reply_to(message.reply_to_message, f"🔇 <b>{target.first_name}</b> ကို <b>{mins} မိနစ်</b> Mute လုပ်လိုက်ပါပြီ။")
    except Exception as e:
        bot.reply_to(message, f"⚠️ Mute မရပါ: {e}")


@bot.message_handler(commands=["unmute"])
def cmd_unmute(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id) or not message.reply_to_message:
        return
    target = message.reply_to_message.from_user
    try:
        unmute_user(message.chat.id, target.id)
        bot.reply_to(message.reply_to_message, f"🔊 <b>{target.first_name}</b> ၏ Mute ကို ဖြည်လိုက်ပါပြီ။")
    except Exception as e:
        bot.reply_to(message, f"⚠️ Unmute မရပါ: {e}")


@bot.message_handler(commands=["ban"])
def cmd_ban(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id) or not message.reply_to_message:
        return
    target = message.reply_to_message.from_user
    if is_admin(message.chat.id, target.id):
        bot.reply_to(message, "❌ Admin ကို Ban လုပ်လို့ မရပါ။")
        return
    try:
        bot.ban_chat_member(message.chat.id, target.id)
        bot.reply_to(message.reply_to_message, f"🔨 <b>{target.first_name}</b> ကို Group မှ Ban လိုက်ပါပြီ။")
    except Exception as e:
        bot.reply_to(message, f"⚠️ Ban မရပါ: {e}")


@bot.message_handler(commands=["del"])
def cmd_del(message):
    if message.chat.type not in ("group", "supergroup"):
        return
    if not is_admin(message.chat.id, message.from_user.id) or not message.reply_to_message:
        return
    try:
        bot.delete_message(message.chat.id, message.reply_to_message.message_id)
        bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass


# --- New & Left Members ---
@bot.message_handler(content_types=["new_chat_members"])
def on_new_members(message):
    track_group(message.chat)
    for m in message.new_chat_members:
        if m.is_bot and m.id == bot.get_me().id:
            bot.send_message(
                message.chat.id,
                f"{get_pre_start_note()}\n\n"
                "🛡️ Group ထဲ ထည့်ပေးတဲ့အတွက် ကျေးဇူးတင်ပါတယ်!\n"
                "<b>Admin (Delete messages, Restrict members, Invite via link)</b> ပေးထားပါ။"
            )
            continue
        track_group_member(message.chat.id, m)
        send_custom_welcome(message.chat.id, m, message.chat.title)

@bot.message_handler(content_types=["left_chat_member"])
def on_left_member(message):
    track_group(message.chat)
    cfg = get_group_settings(message.chat.id)
    left = message.left_chat_member
    if left and not left.is_bot:
        data.get("group_members", {}).get(str(message.chat.id), {}).pop(str(left.id), None)
        save_data(data)
    if cfg.get("goodbye") and left and not left.is_bot:
        uname = f" (@{left.username})" if getattr(left, "username", None) else ""
        bot.send_message(
            message.chat.id,
            f"👋 <b>{left.first_name}</b>{uname} Group ထဲမှ ထွက်သွားပါပြီ။"
        )


# --- Callbacks ---
@bot.callback_query_handler(func=lambda call: True)
def on_callback(call):
    uid = call.from_user.id
    user_name = call.from_user.first_name or "User"

    if call.data == "menu_back":
        edit_menu_view(call, get_start_caption(user_name), build_start_markup(uid))
        return

    if call.data == "menu_usage":
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 နောက်သို့", callback_data="menu_back"))
        edit_menu_view(call, get_usage_text(), kb)
        return

    if call.data == "menu_how":
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 နောက်သို့", callback_data="menu_back"))
        edit_menu_view(call, get_how_it_works_text(), kb)
        return

    if uid != OWNER_ID:
        bot.answer_callback_query(call.id, "⛔ Owner သီးသန့်သာ သုံးလို့ရပါတယ်!", show_alert=True)
        return

    if call.data == "owner_panel":
        broadcast_state.pop(uid, None)
        kb = types.InlineKeyboardMarkup(row_width=1)
        kb.add(
            types.InlineKeyboardButton("📋 Bot သုံးထားသော Group များ (Name + Link)", callback_data="owner_groups"),
            types.InlineKeyboardButton("📢 Broadcast (စာ / ပုံ / Forward)", callback_data="owner_broadcast"),
            types.InlineKeyboardButton("🔙 နောက်သို့", callback_data="menu_back"),
        )
        txt = (
            "👑 <b>Owner Panel</b>\n\n"
            f"• Users: <b>{len(data['users'])}</b>\n"
            f"• Groups: <b>{len(data['groups'])}</b>"
        )
        edit_menu_view(call, txt, kb)

    elif call.data == "owner_groups":
        groups = data.get("groups", {})
        if not groups:
            txt = "📭 Group မရှိသေးပါ။"
        else:
            lines = ["📋 <b>Bot သုံးထားသော Group များ:</b>\n"]
            for i, (gid, info) in enumerate(groups.items(), 1):
                lines.append(f"{i}. <b>{info.get('title')}</b>\n   🔗 {info.get('link')}\n   🆔 <code>{gid}</code>")
            txt = "\n".join(lines)[:4000]
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Owner Panel", callback_data="owner_panel"))
        edit_menu_view(call, txt, kb)

    elif call.data == "owner_broadcast":
        broadcast_state[uid] = True
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("❌ ပယ်ဖျက်မည်", callback_data="owner_panel"))
        edit_menu_view(
            call,
            "📢 <b>Broadcast Mode</b>\n\nပို့လိုသော <b>စာ / ပုံ / Forward Message</b> ကို ပို့လိုက်ပါ။",
            kb
        )


# --- Owner Broadcast ---
@bot.message_handler(
    func=lambda m: m.chat.type == "private" and m.from_user.id == OWNER_ID and broadcast_state.get(m.from_user.id),
    content_types=["text", "photo", "video", "document", "audio", "voice", "sticker"]
)
def do_broadcast(message):
    broadcast_state.pop(message.from_user.id, None)
    targets = list(dict.fromkeys(list(data["users"]) + [int(g) for g in data["groups"].keys()]))
    is_fwd = is_forwarded(message)
    ok, fail = 0, 0

    for tid in targets:
        try:
            if is_fwd:
                bot.forward_message(tid, message.chat.id, message.message_id)
            else:
                bot.copy_message(tid, message.chat.id, message.message_id)
            ok += 1
        except Exception:
            fail += 1
        time.sleep(0.05)

    bot.reply_to(message, f"✅ Broadcast ပြီးပါပြီ။\n• အောင်မြင်: <b>{ok}</b>\n• မအောင်မြင်: <b>{fail}</b>")


# --- Group Guard ---
@bot.message_handler(
    func=lambda m: m.chat.type in ("group", "supergroup"),
    content_types=["text", "caption", "photo", "video", "document", "audio", "voice", "sticker"]
)
def on_group_msg(message):
    track_group(message.chat)
    track_group_member(message.chat.id, message.from_user)
    cfg = get_group_settings(message.chat.id)

    # 1. အခြား Bot မှ ပို့သော စာကို ဖျက်မည် (Admin ဖြစ်နေလည်း ဖျက်မည်)
    if message.from_user.is_bot and message.from_user.id != bot.get_me().id:
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass
        return

    if is_admin(message.chat.id, message.from_user.id):
        return

    text = message.text or message.caption or ""
    name = message.from_user.first_name or "User"
    uid = message.from_user.id
    mention = f'<a href="tg://user?id={uid}">{name}</a>'
    group_name = message.chat.title or "Group"

    # 2. Anti-Forward (ဖွင့်ထားလျှင်)
    if cfg.get("antiforward") and is_forwarded(message):
        try:
            bot.delete_message(message.chat.id, message.message_id)
            bot.send_message(message.chat.id, f"↪️⚠️ {mention} — ဒီ Group မှာ Forward စာ ပို့ခွင့်မရှိပါ။ စာကို ဖျက်လိုက်ပါပြီ။")
            notify_owner(f"Forward ဖျက်: {mention} (<code>{uid}</code>) in <b>{group_name}</b>")
        except Exception:
            pass
        return

    # 3. 18+ စာ -> ဖျက်၊ 3 ကြိမ် သတိပေးစာပြ၊ 3 ကြိမ်ပြည့်ရင် 1 နာရီ Mute
    if contains_18_plus(text):
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass

        key = f"{message.chat.id}:{uid}"
        count = data["warns"].get(key, 0) + 1
        data["warns"][key] = count
        save_data(data)

        if count >= 3:
            data["warns"][key] = 0
            save_data(data)
            try:
                mute_user(message.chat.id, uid, 3600)
                bot.send_message(
                    message.chat.id,
                    f"🔇 {mention} — 18+ / မသင့်တော်သောစာ <b>၃ ကြိမ်</b> ပြည့်သွားသဖြင့် <b>၁ နာရီ Mute</b> ပြုလုပ်လိုက်ပါသည်။"
                )
                notify_owner(f"18+ (3/3 -> 1h Mute): {mention} (<code>{uid}</code>) in <b>{group_name}</b>")
            except Exception:
                bot.send_message(message.chat.id, f"⚠️ {mention} — 18+ စာ <b>၃ ကြိမ်</b> ပြည့်ပါပြီ။ (Bot ကို Mute permission ပေးပါ)")
        else:
            bot.send_message(
                message.chat.id,
                f"⚠️ {mention} — 18+ / မသင့်တော်သောစာ ပို့ခွင့်မရှိပါ။ စာကို ဖျက်လိုက်ပါပြီ။\n"
                f"📌 သတိပေးချက်: <b>({count}/3)</b> (၃ ကြိမ်ပြည့်ပါက ၁ နာရီ Mute ပါမည်။)"
            )
            notify_owner(f"18+ ({count}/3): {mention} (<code>{uid}</code>) in <b>{group_name}</b>")
        return

    # 4. Link ချရင် -> စာဖျက် + သတိပေးစာပြ
    if contains_link(text):
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass

        bot.send_message(
            message.chat.id,
            f"🚫⚠️ {mention} — Group ထဲတွင် Link / Username ချခွင့်မရှိပါ။ စာကို ဖျက်လိုက်ပါပြီ။\n"
            f"📌 Group စည်းကမ်းကို လိုက်နာပေးပါ။"
        )
        notify_owner(f"Link ဖျက်: {mention} (<code>{uid}</code>) in <b>{group_name}</b>\nစာ: <code>{text[:120]}</code>")
        return

    # 5. Link မပါဘဲ ကြော်ငြာစကားလုံး ပါနေလျှင် -> စာဖျက် + သတိပေးစာပြ
    if contains_ad(text):
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass

        bot.send_message(
            message.chat.id,
            f"📢🚫 {mention} — Group ထဲတွင် ကြော်ငြာ / Promo စာများ တင်ခွင့်မရှိပါ။ စာကို ဖျက်လိုက်ပါပြီ။"
        )
        notify_owner(f"Ad ဖျက်: {mention} (<code>{uid}</code>) in <b>{group_name}</b>\nစာ: <code>{text[:120]}</code>")
        return

    # 6. Anti-Flood (၅ စက္ကန့်အတွင်း စာ ၅ ကြောင်း ဆက်တိုက်ပို့ရင် ၁၀ မိနစ် Mute)
    fkey = f"{message.chat.id}:{uid}"
    now = time.time()
    recent = [t for t in flood_tracker.get(fkey, []) if now - t <= 5]
    recent.append(now)
    flood_tracker[fkey] = recent

    if len(recent) >= 5:
        flood_tracker[fkey] = []
        try:
            bot.delete_message(message.chat.id, message.message_id)
            mute_user(message.chat.id, uid, 600)
            bot.send_message(message.chat.id, f"🌊🔇 {mention} — စာဆက်တိုက် ပို့လွန်းသဖြင့် <b>၁၀ မိနစ် Mute</b> လုပ်လိုက်ပါသည်။")
            notify_owner(f"Flood (10m Mute): {mention} (<code>{uid}</code>) in <b>{group_name}</b>")
        except Exception:
            pass


if __name__ == "__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    print("Bot running...")
    bot.infinity_polling(skip_pending=True)
