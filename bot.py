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
# ==========================================

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

BAD_WORDS_18 = [
    "18+", "xxx", "porn", "sex", "nude", "hentai", "adult", "sexvideo",
    "စောက်", "လီး", "ဖာ", "လိုး", "ညစ်ညမ်း", "အပြာကား", "အပြာ", "18plus"
]

broadcast_state = {}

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
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                d.setdefault("users", [])
                d.setdefault("groups", {})
                d.setdefault("warns", {})
                d.setdefault("welcomes", {})
                return d
        except Exception:
            pass
    return {"users": [], "groups": {}, "warns": {}, "welcomes": {}}

def save_data(d):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

data = load_data()

def track_user(user_id):
    if user_id not in data["users"]:
        data["users"].append(user_id)
        save_data(data)

def track_group(chat):
    cid = str(chat.id)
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

def parse_welcome_raw(raw_text):
    parts = [p.strip() for p in (raw_text or "").split("|")]
    text = parts[0] if len(parts) >= 1 else ""
    btn_text = parts[1] if len(parts) >= 2 and parts[1] else None
    btn_url = parts[2] if len(parts) >= 3 and parts[2] else None
    return text, btn_text, btn_url

def send_custom_welcome(chat_id, member_name, group_title):
    cid = str(chat_id)
    cfg = data["welcomes"].get(cid)

    if isinstance(cfg, dict):
        raw_text = cfg.get("text", "")
        photo_id = cfg.get("photo")
    elif isinstance(cfg, str):
        raw_text = cfg
        photo_id = None
    else:
        raw_text = (
            "👋 မင်္ဂလာပါ <b>{name}</b>! <b>{group}</b> မှ နွေးထွေးစွာ ကြိုဆိုပါတယ်။\n"
            "📌 Link များနှင့် 18+ စာများ မပို့ရပါ။"
        )
        photo_id = None

    text_tpl, btn_text, btn_url = parse_welcome_raw(raw_text)
    final_text = text_tpl.replace("{name}", member_name or "User").replace("{group}", group_title or "Group")

    markup = None
    if btn_text and btn_url and (btn_url.startswith("http://") or btn_url.startswith("https://")):
        final_url = btn_url.replace("{name}", member_name or "User")
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton(btn_text, url=final_url))

    if photo_id:
        try:
            bot.send_photo(chat_id, photo_id, caption=final_text or None, reply_markup=markup)
            return
        except Exception:
            pass

    if final_text:
        bot.send_message(chat_id, final_text, reply_markup=markup, disable_web_page_preview=False)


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

@bot.message_handler(commands=["start"])
def cmd_start(message):
    if message.chat.type == "private":
        track_user(message.from_user.id)
        txt = (
            "🛡️ <b>မင်္ဂလာပါ!</b>\n\n"
            "Group ထဲမှာ 18+၊ Link နဲ့ Spam Bot တွေကို ကာကွယ်ပေးပြီး "
            "စာ / ပုံ / Link တွေနဲ့ Welcome ကြိုဆိုပေးမည့် Bot ဖြစ်ပါသည်။"
        )
        bot.send_message(message.chat.id, txt, reply_markup=build_start_markup(message.from_user.id))
    else:
        track_group(message.chat)
        bot.reply_to(message, "✅ Bot အလုပ်လုပ်နေပါပြီ။ Group ထဲတွင် <b>Admin</b> ပေးထားပါ။")


# --- Set Welcome (စာ / ပုံ / Link) ---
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
            "• စာ + Link: <code>/setwelcome မင်္ဂလာပါ {name}! &lt;a href=\"https://t.me/abc\"&gt;Link&lt;/a&gt;</code>\n"
            "• Button ပါထည့်ရန်: <code>/setwelcome ကြိုဆိုပါတယ် {name} | ဝင်ရန် | https://t.me/abc</code>\n"
            "• ပုံပါထည့်ရန်: ပုံတစ်ပုံကို Reply လုပ်ပြီး <code>/setwelcome ကြိုဆိုပါတယ် {name}</code> ရိုက်ပါ။"
        )
        return

    data["welcomes"][str(message.chat.id)] = {
        "text": raw_text,
        "photo": photo_id
    }
    save_data(data)
    bot.reply_to(message, "✅ Welcome (စာ / ပုံ / Link) ကို သိမ်းဆည်းပြီးပါပြီ။")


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


# --- New Member Welcome ---
@bot.message_handler(content_types=["new_chat_members"])
def on_new_members(message):
    track_group(message.chat)
    for m in message.new_chat_members:
        if m.is_bot and m.id == bot.get_me().id:
            bot.send_message(
                message.chat.id,
                "🛡️ Group ထဲ ထည့်ပေးတဲ့အတွက် ကျေးဇူးတင်ပါတယ်!\n"
                "<b>Admin (Delete messages, Restrict members, Invite via link)</b> ပေးထားပါ။"
            )
            continue
        send_custom_welcome(message.chat.id, m.first_name, message.chat.title)


# --- Callbacks ---
@bot.callback_query_handler(func=lambda call: True)
def on_callback(call):
    uid = call.from_user.id

    if call.data == "menu_back":
        bot.edit_message_text(
            "🛡️ <b>မင်္ဂလာပါ!</b>\nအောက်က ခလုပ်များမှ ရွေးချယ်ပါ:",
            call.message.chat.id, call.message.message_id,
            reply_markup=build_start_markup(uid)
        )
        return

    if call.data == "menu_usage":
        txt = (
            "📖 <b>Bot အသုံးပြုနည်း</b>\n\n"
            "1️⃣ <b>Add me to Group</b> နှိပ်ပြီး Group ထဲထည့်ပါ။\n"
            "2️⃣ Bot ကို <b>Admin</b> ပေးပါ။\n"
            "3️⃣ <code>/setwelcome</code> ဖြင့် စာ / ပုံ / Link များဖြင့် Welcome စိတ်ကြိုက်ပြင်ပါ။\n"
            "4️⃣ Member ၏ Warn ဖျက်ရန် Reply လုပ်ပြီး <code>/unwarn</code> ရိုက်ပါ။"
        )
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 နောက်သို့", callback_data="menu_back"))
        bot.edit_message_text(txt, call.message.chat.id, call.message.message_id, reply_markup=kb)
        return

    if call.data == "menu_how":
        txt = (
            "⚙️ <b>Bot အလုပ်လုပ်ပုံ</b>\n\n"
            "• <b>18+ စာများ:</b> ဖျက်ပြီး ၃ ကြိမ် သတိပေးမည်၊ ၃ ကြိမ်ပြည့်ရင် ၁ နာရီ Mute လုပ်မည်။\n"
            "• <b>Link များ:</b> ဖျက်ပြီး သတိပေးစာ ပြပေးမည်။\n"
            "• <b>အခြား Bot များ:</b> Group ထဲ အခြား Bot မှ စာဝင်လာပါက ဖျက်ပေးမည်။\n"
            "• <b>Welcome:</b> စာ / ပုံ / Link / Button များဖြင့် ကြိုဆိုပေးမည်။"
        )
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 နောက်သို့", callback_data="menu_back"))
        bot.edit_message_text(txt, call.message.chat.id, call.message.message_id, reply_markup=kb)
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
        bot.edit_message_text(txt, call.message.chat.id, call.message.message_id, reply_markup=kb)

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
        bot.edit_message_text(txt, call.message.chat.id, call.message.message_id, reply_markup=kb, disable_web_page_preview=True)

    elif call.data == "owner_broadcast":
        broadcast_state[uid] = True
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("❌ ပယ်ဖျက်မည်", callback_data="owner_panel"))
        bot.edit_message_text(
            "📢 <b>Broadcast Mode</b>\n\nပို့လိုသော <b>စာ / ပုံ / Forward Message</b> ကို ပို့လိုက်ပါ။",
            call.message.chat.id, call.message.message_id, reply_markup=kb
        )


# --- Owner Broadcast ---
@bot.message_handler(
    func=lambda m: m.chat.type == "private" and m.from_user.id == OWNER_ID and broadcast_state.get(m.from_user.id),
    content_types=["text", "photo", "video", "document", "audio", "voice", "sticker"]
)
def do_broadcast(message):
    broadcast_state.pop(message.from_user.id, None)
    targets = list(dict.fromkeys(list(data["users"]) + [int(g) for g in data["groups"].keys()]))
    is_fwd = bool(message.forward_from or message.forward_from_chat or message.forward_sender_name)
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
    content_types=["text", "caption", "photo", "video", "document", "sticker"]
)
def on_group_msg(message):
    track_group(message.chat)

    # အခြား Bot မှ ပို့သော စာကို ဖျက်မည်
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
    mention = f'<a href="tg://user?id={message.from_user.id}">{name}</a>'

    # 18+ စာ -> ဖျက်၊ 3 ကြိမ် သတိပေးစာပြ၊ 3 ကြိမ်ပြည့်ရင် 1 နာရီ Mute
    if contains_18_plus(text):
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass

        key = f"{message.chat.id}:{message.from_user.id}"
        count = data["warns"].get(key, 0) + 1
        data["warns"][key] = count
        save_data(data)

        if count >= 3:
            data["warns"][key] = 0
            save_data(data)
            until = int(time.time()) + 3600
            try:
                bot.restrict_chat_member(
                    message.chat.id, message.from_user.id, until_date=until,
                    permissions=types.ChatPermissions(can_send_messages=False)
                )
                bot.send_message(
                    message.chat.id,
                    f"🔇 {mention} — 18+ / မသင့်တော်သောစာ <b>၃ ကြိမ်</b> ပြည့်သွားသဖြင့် <b>၁ နာရီ Mute</b> ပြုလုပ်လိုက်ပါသည်။"
                )
            except Exception:
                bot.send_message(
                    message.chat.id,
                    f"⚠️ {mention} — 18+ စာ <b>၃ ကြိမ်</b> ပြည့်ပါပြီ။ (Bot ကို Mute permission ပေးပါ)"
                )
        else:
            bot.send_message(
                message.chat.id,
                f"⚠️ {mention} — 18+ / မသင့်တော်သောစာ ပို့ခွင့်မရှိပါ။ စာကို ဖျက်လိုက်ပါပြီ။\n"
                f"📌 သတိပေးချက်: <b>({count}/3)</b> (၃ ကြိမ်ပြည့်ပါက ၁ နာရီ Mute ပါမည်။)"
            )
        return

    # Link ချရင် -> စာဖျက် + သတိပေးစာပြ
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
        return


if __name__ == "__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    print("Bot running...")
    bot.infinity_polling(skip_pending=True)
