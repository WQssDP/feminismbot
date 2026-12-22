import asyncio
import html
import json
import logging
import re
import sqlite3
from pathlib import Path

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import FSInputFile, InlineKeyboardMarkup, Message, ReplyParameters

# ===================== НАСТРОЙКИ =====================
TOKEN = "9124488974:AAEAQ_xNP58ykv-SE74nz8Apohj-gqcjKuY"
OWNER_IDS = [617418217]      # ID владельцев
MAX_PROOFS = 5               # максимум пруфов (причин) на один ранг
MAX_WARNS = 3                # максимум варнов у админа
DB_FILE = "database.db"

# Ссылки для кнопок под карточкой
LINK_REPORT = "https://t.me/FeSHI_BASE"
LINK_NEWS = "https://t.me/FeSHi_news"

# Поиск по @юзернейму БЕЗ нажатия /start у бота (необязательно).
# Нужен обычный аккаунт Telegram (лучше запасной): api_id и api_hash берутся на
# https://my.telegram.org -> API development tools. Пока API_ID = 0 — выключено.
API_ID = 30618986
API_HASH = "d576ca498cd273ed8e48b42cc08826bb"
SESSION_FILE = "userbot"

BANNER_DIR = Path(__file__).resolve().parent / "banners"
BANNERS = {
    "owner": "owner.jpg",
    "main": "main.jpg",
    "admin": "admin.jpg",
    "scam": "scam.jpg",
    "susp": "susp.jpg",
    "fem": "fem.jpg",
    "man": "man.jpg",
    "les": "les.jpg",
    "osk": "osk.jpg",
    "normal": "clean.jpg",
    "triple": "triple.jpg",
    "threat": "threat.jpg",
    "solid": "solidarity.jpg",
    "ideo": "ideology.jpg",
    "goddess": "goddess.jpg",
}
# Показывается баннер той роли, которую добавили ПОСЛЕДНЕЙ.
# Этот порядок — запасной (например, когда последнюю роль сняли).
BANNER_PRIORITY = ["owner", "main", "admin", "scam", "susp", "osk", "goddess", "ideo", "solid", "threat", "man", "fem", "les", "normal"]
# ======================================================

# Ранги в базе: вид -> (колонка, название, колонка пруфов или None)
RANKS = {
    "scam": ("is_scam", "Скамер", "scam_proofs"),
    "susp": ("is_susp", "Подозрительный", "susp_proofs"),
    "man": ("is_man", "Мужененавистница", None),
    "fem": ("is_fem", "Феминистка", None),
    "les": ("is_les", "Лесбиянка", None),
    "threat": ("is_threat", "Тройная угроза патриархату", None),
    "solid": ("is_solid", "Женская солидарность", None),
    "ideo": ("is_ideo", "Идеология феминизма", None),
    "goddess": ("is_goddess", "Богиня феминизма", None),
    "osk": ("is_osk", "Осквернение феминизма", "osk_proofs"),
}
# /del снимает САМЫЙ ВЕРХНИЙ ранг по этому порядку
DEL_ORDER = ["scam", "susp", "osk", "man", "fem", "les", "goddess", "ideo", "solid", "threat"]
FUN_KINDS = ["man", "fem", "les", "threat", "solid", "ideo", "goddess"]
TRIPLE = {"man", "fem", "les"}

# Ранги, которые обычные админы добавлять НЕ могут (только владелец и Главный Админ).
# Их же можно добавлять ответом на сообщение (скам и подозрительный — только по @юз/ID).
RESTRICTED_KINDS = set(FUN_KINDS) | {"osk"}
# Ранги, для которых ссылка-пруф обязательна
LINK_REQUIRED = {"scam", "susp"}

# Премиум-эмодзи: ключ -> (обычный эмодзи на случай если премиум нет, описание)
# ID премиум-эмодзи ставятся командой /setemoji прямо в боте (см. /emojis).
EMOJI_KEYS = {
    "ok": ("✅", "перед «Пользователь добавлен в базу…»"),
    "noproof": ("❌", "перед ошибкой «Добавьте ссылку на пруфы.»"),
    "user": ("👤", "перед «Пользователь» / @юз"),
    "id": ("🆔", "перед «ID» / айди"),
    "additions": ("📊", "перед «Количество добавлений» (карточка админа)"),
    "warns": ("⚠️", "перед «Варны» (карточка админа)"),
    "main": ("👑", "перед «Главный Админ»"),
    "btn_profile": ("👤", "на кнопке «Ссылка на профиль»"),
    "btn_scam": ("🚨", "на кнопке «Слить скамера в базу»"),
    "btn_news": ("📰", "на кнопке «Новости Базы»"),
}

# Эмодзи по обе стороны названия роли: ключ (слева) и ключ2 (справа)
for _k, _name in [("owner", "Владелец"), ("main", "Главный Админ"), ("admin", "Админ"),
                  ("normal", "Чистый Пользователь"), ("triple", "Три роли вместе")] + [
                  (k, v[1]) for k, v in RANKS.items()]:
    EMOJI_KEYS.setdefault(_k, ("✨", f"слева от «{_name}»"))
    EMOJI_KEYS[_k + "2"] = ("✨", f"справа от «{_name}»")

URL_RE = re.compile(r"(https?://|t\.me/|telegram\.me/|telegra\.ph/)\S+", re.I)

logging.basicConfig(level=logging.INFO)

# ---------------------- база данных ----------------------
db = sqlite3.connect(DB_FILE)
db.row_factory = sqlite3.Row
db.execute(
    """CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        username TEXT,
        is_scam INTEGER DEFAULT 0,
        reasons TEXT DEFAULT '[]',
        is_admin INTEGER DEFAULT 0,
        is_fem INTEGER DEFAULT 0,
        is_man INTEGER DEFAULT 0
    )"""
)
for col_def in (
    "is_fem INTEGER DEFAULT 0",
    "is_man INTEGER DEFAULT 0",
    "last_banner TEXT DEFAULT ''",
    "is_susp INTEGER DEFAULT 0",
    "is_les INTEGER DEFAULT 0",
    "is_main INTEGER DEFAULT 0",
    "adds_count INTEGER DEFAULT 0",
    "warns INTEGER DEFAULT 0",
    "scam_proofs TEXT DEFAULT '[]'",
    "susp_proofs TEXT DEFAULT '[]'",
    "is_osk INTEGER DEFAULT 0",
    "osk_proofs TEXT DEFAULT '[]'",
    "is_threat INTEGER DEFAULT 0",
    "is_solid INTEGER DEFAULT 0",
    "is_ideo INTEGER DEFAULT 0",
    "is_goddess INTEGER DEFAULT 0",
    "role_order TEXT DEFAULT '[]'",
):
    try:
        db.execute(f"ALTER TABLE users ADD COLUMN {col_def}")
    except sqlite3.OperationalError:
        pass
# перенос старых причин скама в пруфы (один раз)
db.execute(
    "UPDATE users SET scam_proofs = reasons "
    "WHERE is_scam = 1 AND scam_proofs = '[]' AND reasons != '[]'"
)
db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
db.commit()

_settings = {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM settings")}


def get_setting(key: str):
    return _settings.get(key)


def set_setting(key: str, value: str | None):
    if value is None:
        db.execute("DELETE FROM settings WHERE key = ?", (key,))
        _settings.pop(key, None)
    else:
        db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        _settings[key] = value
    db.commit()


def e(key: str) -> str:
    """Эмодзи: премиум (если задан через /setemoji) или обычный."""
    char = EMOJI_KEYS[key][0]
    cid = get_setting(key)
    if cid:
        return f'<tg-emoji emoji-id="{cid}">{char}</tg-emoji>'
    return char


def seen(user_id: int, username: str | None):
    """Запоминаем всех, кого бот видел (нужно для поиска по @юзернейму)."""
    username = username.lower() if username else None
    db.execute(
        "INSERT INTO users (id, username) VALUES (?, ?) "
        "ON CONFLICT(id) DO UPDATE SET username = COALESCE(excluded.username, users.username)",
        (user_id, username),
    )
    db.commit()


def get_user(user_id: int):
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_by_username(username: str):
    return db.execute(
        "SELECT * FROM users WHERE username = ?", (username.lstrip("@").lower(),)
    ).fetchone()


def is_admin(user_id: int) -> bool:
    if user_id in OWNER_IDS:
        return True
    row = get_user(user_id)
    return bool(row and row["is_admin"])


def is_owner_level(user_id: int) -> bool:
    """Владелец ИЛИ Главный Админ — у Главного Админа те же права, что у владельца."""
    if user_id in OWNER_IDS:
        return True
    row = get_user(user_id)
    return bool(row and row["is_main"])


def jl(value) -> list:
    return json.loads(value or "[]")


def esc(value) -> str:
    return html.escape(str(value))


# ---------------------- статусы и карточки ----------------------
def user_flags(row) -> list[str]:
    flags = []
    if row["id"] in OWNER_IDS:
        flags.append("owner")
    if row["is_main"]:
        flags.append("main")
    elif row["is_admin"]:
        flags.append("admin")
    for kind, (col, _title, _proofs) in RANKS.items():
        if row[col]:
            flags.append(kind)
    return flags


def banner_kind(row) -> str:
    flags = user_flags(row)
    if "owner" in flags:
        return "owner"
    if all(k in flags for k in TRIPLE):
        if row["last_banner"] in TRIPLE | {"admin", "main", "", "triple"}:
            return "triple"
    last = row["last_banner"]
    if last in flags:
        return last
    for kind in BANNER_PRIORITY:
        if kind in flags:
            return kind
    return "normal"


def _user_line(row) -> str:
    uname = f"@{esc(row['username'])}" if row["username"] else "—"
    return f"{e('user')} Пользователь: {uname}"


def _id_line(row) -> str:
    return f"{e('id')} ID: <code>{row['id']}</code>"


def titled(key: str, title: str) -> str:
    return f"{e(key)} {title} {e(key + '2')}"


def fun_kinds(row) -> list[str]:
    """Шуточные роли человека в порядке добавления."""
    order = jl(row["role_order"])
    have = [k for k in FUN_KINDS if row[RANKS[k][0]]]
    return sorted(have, key=lambda k: order.index(k) if k in order else -1)


def role_titles(kinds: list[str]) -> list[str]:
    """man+fem+les объединяются в одну строку, остальные идут отдельно."""
    out = []
    if TRIPLE <= set(kinds):
        out.append(titled("triple", " | ".join(RANKS[k][1] for k in kinds if k in TRIPLE)))
        kinds = [k for k in kinds if k not in TRIPLE]
    return out + [titled(k, RANKS[k][1]) for k in kinds]


def _person(row) -> list[str]:
    return ["", _user_line(row), _id_line(row)]


def _rank_block(row, kind: str) -> list[str]:
    _col, title, proofs_col = RANKS[kind]
    if kind == "scam":
        title = "Скамер | Гетеро"
    elif kind == "susp":
        title = "Подозрительный Пользователь | Гетеро"
    lines = [titled(kind, title)] + _person(row)
    reasons = jl(row[proofs_col])
    if reasons:
        lines += ["", "Причина:" if kind == "osk" else "Пруфы:"] + [f" • {esc(p)}" for p in reasons]
    return lines


def _admin_block(row, main: bool, roles: list[str]) -> list[str]:
    lines = [titled("main", "Главный Админ") if main else titled("admin", "Админ")]
    if roles:
        lines += ["", " | ".join(roles)]
    lines += _person(row) + ["", f"{e('additions')} Количество добавлений: {row['adds_count']}"]
    if not main:
        lines.append(f"{e('warns')} Варны: {row['warns']}/{MAX_WARNS}")
    return lines


def card(row) -> str:
    """Текст карточки (без жирного — он добавляется при отправке)."""
    blocks = []
    flags = user_flags(row)
    roles = role_titles(fun_kinds(row))
    if "owner" in flags:
        blocks.append([titled("owner", "Владелец")] + _person(row))
    elif "main" in flags or "admin" in flags:
        blocks.append(_admin_block(row, "main" in flags, roles))
        roles = []
    for kind in ("scam", "susp", "osk"):
        if row[RANKS[kind][0]]:
            blocks.append(_rank_block(row, kind))
    blocks += [[t] + _person(row) for t in roles]
    if not blocks:
        blocks.append([titled("normal", "Чистый Пользователь")] + _person(row)
                      + ["", "Рекомендуется проводить сделки через Гарантов базы"])
    return "\n\n".join("\n".join(b) for b in blocks)


# ---------------------- отправка ----------------------
def bold(text: str) -> str:
    # моноширинный текст нельзя держать внутри жирного — разрываем <b>
    text = text.replace("<code>", "</b><code>").replace("</code>", "</code><b>")
    return f"<b>{text}</b>"


def plain_len(text: str) -> int:
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def thread_id(message: Message):
    """ID темы (топика), если сообщение написано в теме форума."""
    return message.message_thread_id if message.is_topic_message else None


def reply_params(message: Message) -> ReplyParameters:
    return ReplyParameters(message_id=message.message_id, allow_sending_without_reply=True)


async def reply(message: Message, text: str):
    """Ответ ЖИРНЫМ шрифтом на сообщение с командой, в той же теме."""
    return await message.bot.send_message(
        message.chat.id,
        bold(text),
        message_thread_id=thread_id(message),
        reply_parameters=reply_params(message),
    )


def card_keyboard(icons: bool = True, with_profile: bool = True, user_id: int = 0, username: str = ""):
    def btn(key: str, text: str, url: str, style: str | None = None) -> dict:
        d = {"text": text, "url": url}
        cid = get_setting(key)
        if icons and cid:
            d["icon_custom_emoji_id"] = cid          # премиум-эмодзи спереди
        else:
            d["text"] = f"{EMOJI_KEYS[key][0]} {text}"  # обычный эмодзи спереди
        if style:
            d["style"] = style
        return d

    rows = []
    if with_profile:
        # ссылка по ID (а не по юзернейму), без цвета
        rows.append([btn("btn_profile", "Ссылка на профиль", f"https://t.me/{username}" if username else f"tg://user?id={user_id}")])
    rows.append([btn("btn_scam", "Слить скамера в базу", LINK_REPORT, "danger")])
    rows.append([btn("btn_news", "Новости Базы", LINK_NEWS, "success")])
    return InlineKeyboardMarkup.model_validate({"inline_keyboard": rows})


async def send_card(message: Message, text: str, row):
    """Баннер + карточка (жирным) + 3 кнопки. Если Telegram что-то не принимает —
    пробуем проще, но карточка всё равно придёт."""
    bot = message.bot
    tid = thread_id(message)
    rp = reply_params(message)
    path = BANNER_DIR / BANNERS[banner_kind(row)]
    text = bold(text)
    caption_mode = path.exists() and plain_len(text) <= 1000  # лимит подписи — 1024

    if path.exists() and not caption_mode:
        await bot.send_photo(
            message.chat.id, FSInputFile(path), message_thread_id=tid, reply_parameters=rp
        )

    has_icons = any(get_setting(k) for k in ("btn_profile", "btn_scam", "btn_news"))
    uid = row["id"]
    # сначала ссылка по ID; если Telegram её не принял — по юзернейму;
    # без кнопки профиля остаёмся только в крайнем случае, эмодзи сохраняем
    variants = [(True, "")]
    if row["username"]:
        variants.append((True, row["username"]))
    markups = []
    for with_profile, name in variants + [(False, "")]:
        markups.append(card_keyboard(True, with_profile, uid, name))
        if has_icons:
            markups.append(card_keyboard(False, with_profile, uid, name))
    markups.append(None)

    for markup in markups:
        try:
            if caption_mode:
                return await bot.send_photo(
                    message.chat.id, FSInputFile(path), caption=text,
                    message_thread_id=tid, reply_markup=markup, reply_parameters=rp,
                )
            return await bot.send_message(
                message.chat.id, text, message_thread_id=tid,
                reply_markup=markup, reply_parameters=rp,
            )
        except TelegramBadRequest as err:
            if markup is None:
                raise
            logging.warning("Кнопки не приняты Telegram (%s), пробую проще", err)


# ---------------------- поиск пользователя ----------------------
tg_client = None  # Telethon-клиент (если включён)


class SeenMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data):
        if event.from_user:
            seen(event.from_user.id, event.from_user.username)
        rt = event.reply_to_message
        if rt and rt.from_user:
            seen(rt.from_user.id, rt.from_user.username)
        for u in event.new_chat_members or []:
            seen(u.id, u.username)
        return await handler(event, data)


async def resolve(bot: Bot, token: str):
    """ID по @юзеру или ID. Порядок: ID → база → Bot API → Telethon (если включён)."""
    if re.fullmatch(r"\d+", token):
        uid = int(token)
        if not get_user(uid):
            seen(uid, None)
        return uid

    name = token.lstrip("@")
    row = get_by_username(name)
    if row:
        return row["id"]
    try:
        chat = await bot.get_chat("@" + name)
        if chat.type == "private":
            seen(chat.id, chat.username)
            return chat.id
    except Exception:
        pass
    if tg_client:
        try:
            from telethon.tl.types import User

            ent = await tg_client.get_entity(name)
            if isinstance(ent, User):
                seen(ent.id, ent.username)
                return ent.id
        except Exception as ex:
            logging.info("Telethon не нашёл @%s: %s", name, ex)
    return None


def reply_target_user(message: Message):
    """Человек, на чьё сообщение ответили (работает только для /check).
    Служебные сообщения тем (создание, закреп и т.п.), корень темы, каналы и
    анонимные админы не считаются."""
    rt = message.reply_to_message
    if not rt or not rt.from_user or rt.sender_chat:
        return None
    service = (
        rt.forum_topic_created, rt.forum_topic_edited, rt.forum_topic_closed,
        rt.forum_topic_reopened, rt.pinned_message,
    )
    if any(service):
        return None
    if message.is_topic_message and rt.message_id == message.message_thread_id:
        return None
    if rt.from_user.id in (777000, 1087968824):
        return None
    return rt.from_user


async def extract_target(command: CommandObject, bot: Bot):
    """Цель — ТОЛЬКО явный @юз или ID (ответом на сообщение добавлять нельзя).
    Возвращает (uid, остаток, ошибка). ошибка: None / 'usage' / 'notfound'."""
    args = (command.args or "").strip()
    if not args:
        return None, "", "usage"
    parts = args.split(None, 1)
    first = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""
    if not re.fullmatch(r"@[A-Za-z0-9_]{4,32}|\d{5,}", first):
        return None, "", "usage"
    uid = await resolve(bot, first)
    if uid is None:
        return None, "", "notfound"
    return uid, rest, None


async def extract_target_or_reply(message: Message, command: CommandObject, bot: Bot):
    """Для фем/лесби/мужененавистниц/осквернения: цель — @юз/ID ИЛИ ответ на сообщение.
    Возвращает (uid, остаток, ошибка)."""
    args = (command.args or "").strip()
    first = args.split(None, 1)[0] if args else ""
    if re.fullmatch(r"@[A-Za-z0-9_]{4,32}|\d{5,}", first):
        return await extract_target(command, bot)
    u = reply_target_user(message)
    if u:
        seen(u.id, u.username)
        return u.id, args, None
    return None, "", "usage"


def target_error(err: str) -> str:
    if err == "notfound":
        return "❌ Пользователь не найден. Используйте его ID."
    return "❌ Укажите @юз или ID (или ответьте на сообщение пользователя)."


def added_text(first_line: str, row) -> str:
    uname = f"@{esc(row['username'])}" if row["username"] else "—"
    return f"{first_line}\n{e('user')}: {uname} | {e('id')}: <code>{row['id']}</code>"


# ---------------------- команды ----------------------
dp = Dispatcher()
dp.message.outer_middleware(SeenMiddleware())

HELP = (
    "Команды:\n"
    "/check @юз или ID — проверить пользователя (или просто ответьте на его сообщение командой /check)\n"
    "/me — свой профиль\n"
    "/add_s @юз или ID ссылка-пруф причина — добавить Скамера\n"
    "/addp @юз или ID ссылка-пруф причина — добавить Подозрительного\n"
    "/add_f @юз или ID — Феминистка\n"
    "/add_m @юз или ID — Мужененавистница\n"
    "/add_L @юз или ID — Лесби\n"
    "/add_o @юз или ID причина — Осквернение феминизма\n"
    "/add_t — Тройная угроза патриархату, /add_w — Женская солидарность, "
    "/add_i — Идеология феминизма, /add_g — Богиня феминизма\n"
    "Фем/Мужененавистниц/Лесби/Осквернение добавляют только владелец и Главный Админ, "
    "их можно добавлять ещё и ответом на сообщение (без @юз/ID). "
    "Скамера и Подозрительного — только по @юз или ID.\n"
    f"За одну команду — одна причина, всего до {MAX_PROOFS} на ранг.\n\n"
    "Только владелец и Главный Админ:\n"
    "/del @юз или ID — снять самый верхний ранг\n"
    "/add_a @юз или ID — добавить админа\n"
    "/agg @юз или ID — добавить главного админа\n"
    "/del_a @юз или ID — снять админа\n"
    "/warn и /unwarn @юз или ID — варн админу\n"
    "/emojis — список премиум-эмодзи, /setemoji — поставить эмодзи"
)


@dp.message(Command("start", "help"))
async def cmd_start(message: Message):
    await reply(message, esc(HELP))


@dp.message(Command("me"))
async def cmd_me(message: Message):
    row = get_user(message.from_user.id)
    await send_card(message, card(row), row)


@dp.message(Command("check"))
async def cmd_check(message: Message, command: CommandObject, bot: Bot):
    uid, _rest, err = await extract_target(command, bot)
    # /check ответом на сообщение (без @юз и ID) — проверяем автора сообщения
    if err == "usage" and not (command.args or "").strip():
        u = reply_target_user(message)
        if u:
            seen(u.id, u.username)
            uid, err = u.id, None
    if err == "notfound":
        return  # человека не нашли — бот молчит
    if err:
        return await reply(message, target_error(err))
    row = get_user(uid)
    await send_card(message, card(row), row)


async def add_rank(message: Message, command: CommandObject, bot: Bot, kind: str):
    col, title, proofs_col = RANKS[kind]
    caller = message.from_user.id
    if not is_admin(caller):
        return await reply(message, "❌ У вас нет прав.")
    if kind in RESTRICTED_KINDS and not is_owner_level(caller):
        return await reply(
            message,
            "❌ Админы не могут добавлять Феминисток, Лесби и т.д. "
            "Это могут только владелец и Главный Админ.",
        )
    if kind in RESTRICTED_KINDS:
        uid, rest, err = await extract_target_or_reply(message, command, bot)
    else:
        uid, rest, err = await extract_target(command, bot)
    if err:
        return await reply(message, target_error(err))
    if uid in OWNER_IDS:
        return await reply(message, "❌ Владельца нельзя добавить в базу.")
    if uid == caller:
        return await reply(message, "❌ Нельзя добавлять роли самому себе.")
    row = get_user(uid)
    if kind in ("scam", "susp", "osk"):
        others = [k for k in user_flags(row) if k != kind]
        if others:
            return await reply(message, "❌ Сначала снимите все предыдущие роли: /del (админа — /del_a).")
    elif row["is_scam"] or row["is_susp"] or row["is_osk"]:
        return await reply(message, "❌ Сначала снимите скам / подозрительного / осквернение: /del.")
    if row["is_admin"] and not is_owner_level(caller):
        return await reply(
            message,
            "❌ Обычные админы не могут менять ранги другого админа. Это может только владелец.",
        )

    reason = rest.strip()
    if proofs_col:
        if kind in LINK_REQUIRED and not URL_RE.search(reason):
            return await reply(message, f"{e('noproof')} Добавьте ссылку на пруфы.")
        proofs = jl(row[proofs_col])
        if reason and reason not in proofs:
            if len(proofs) >= MAX_PROOFS:
                return await reply(message, "❌ Больше 5 причин добавить нельзя!")
            proofs.append(reason)
        db.execute(
            f"UPDATE users SET {col} = 1, {proofs_col} = ?, last_banner = ? WHERE id = ?",
            (json.dumps(proofs, ensure_ascii=False), kind, uid),
        )
        if not row[col]:  # новый ранг с причинами — засчитывается тому, кто добавил
            db.execute("UPDATE users SET adds_count = adds_count + 1 WHERE id = ?", (caller,))
    else:
        db.execute(
            f"UPDATE users SET {col} = 1, last_banner = ? WHERE id = ?", (kind, uid)
        )
    if kind in FUN_KINDS:
        order = [k for k in jl(row["role_order"]) if k != kind] + [kind]
        db.execute("UPDATE users SET role_order = ? WHERE id = ?", (json.dumps(order), uid))
    db.commit()
    row = get_user(uid)

    if kind == "scam":
        first = f"{e('ok')} Пользователь добавлен в базу как Скамер, по причине: «{esc(reason)}»"
    elif kind == "susp":
        first = f"{e('ok')} Пользователь добавлен в базу как Подозрительный, по причине «{esc(reason)}»"
    elif kind == "osk":
        first = f"{e('ok')} Пользователь добавлен в базу: Осквернение феминизма"
        if reason:
            first += f", по причине «{esc(reason)}»"
    else:
        first = f"{e('ok')} Пользователь добавлен в базу как {title}"
    # только это сообщение — без карточки
    await reply(message, added_text(first, row))


@dp.message(Command("add_s"))
async def cmd_add_s(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "scam")


@dp.message(Command("addp", "add_p"))
async def cmd_add_p(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "susp")


@dp.message(Command("add_f"))
async def cmd_add_f(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "fem")


@dp.message(Command("add_m"))
async def cmd_add_m(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "man")


@dp.message(Command("add_l", ignore_case=True))
async def cmd_add_l(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "les")


@dp.message(Command("add_o", "addo", "add_osk"))
async def cmd_add_o(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "osk")


@dp.message(Command("add_t"))
async def cmd_add_t(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "threat")


@dp.message(Command("add_w"))
async def cmd_add_w(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "solid")


@dp.message(Command("add_i"))
async def cmd_add_i(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "ideo")


@dp.message(Command("add_g"))
async def cmd_add_g(message: Message, command: CommandObject, bot: Bot):
    await add_rank(message, command, bot, "goddess")


@dp.message(Command("del"))
async def cmd_del(message: Message, command: CommandObject, bot: Bot):
    """Снимает САМЫЙ ВЕРХНИЙ ранг (скам → подозрительный → …). Админа снимает только /del_a.
    Счётчики и варны админа не трогаются."""
    if not is_owner_level(message.from_user.id):
        return await reply(message, "❌ Удалять ранги может только владелец или Главный Админ.")
    uid, _rest, err = await extract_target(command, bot)
    if err:
        return await reply(message, target_error(err))
    if uid == message.from_user.id and uid not in OWNER_IDS:
        return await reply(message, "❌ Нельзя снимать роли с самого себя.")
    row = get_user(uid)
    for kind in DEL_ORDER:
        col, _title, proofs_col = RANKS[kind]
        if row[col]:
            sets = f"{col} = 0"
            if proofs_col:
                sets += f", {proofs_col} = '[]'"
            if row["last_banner"] == kind:
                sets += ", last_banner = ''"
            db.execute(f"UPDATE users SET {sets} WHERE id = ?", (uid,))
            db.commit()
            return await reply(message, "✅ Пользователь удален")
    hint = " Админа снимает /del_a." if row["is_admin"] else ""
    await reply(message, "❌ У пользователя нет рангов." + hint)


@dp.message(Command("del_a"))
async def cmd_del_a(message: Message, command: CommandObject, bot: Bot):
    if not is_owner_level(message.from_user.id):
        return await reply(message, "❌ Снимать админов может только владелец или Главный Админ.")
    uid, _rest, err = await extract_target(command, bot)
    if err:
        return await reply(message, target_error(err))
    if uid in OWNER_IDS:
        return await reply(message, "❌ Это владелец.")
    if uid == message.from_user.id:
        return await reply(message, "❌ Нельзя снять админку с самого себя.")
    row = get_user(uid)
    if not row["is_admin"]:
        return await reply(message, "❌ Этот пользователь не админ.")
    db.execute(
        "UPDATE users SET is_admin = 0, is_main = 0, "
        "last_banner = CASE WHEN last_banner IN ('admin', 'main') THEN '' ELSE last_banner END "
        "WHERE id = ?",
        (uid,),
    )
    db.commit()
    await reply(message, "✅ Пользователь удален")


async def _make_admin(message: Message, command: CommandObject, bot: Bot, main: bool):
    if not is_owner_level(message.from_user.id):
        return await reply(message, "❌ Это может только владелец или Главный Админ.")
    uid, _rest, err = await extract_target(command, bot)
    if err:
        return await reply(message, target_error(err))
    if uid in OWNER_IDS:
        return await reply(message, "❌ Это владелец.")
    if uid == message.from_user.id:
        return await reply(message, "❌ Нельзя назначать самого себя.")
    row = get_user(uid)
    if row["is_scam"] or row["is_susp"] or row["is_osk"]:
        return await reply(message, "❌ Сначала снимите скам / подозрительного / осквернение: /del.")
    if main:
        db.execute(
            "UPDATE users SET is_admin = 1, is_main = 1, last_banner = 'main' WHERE id = ?", (uid,)
        )
        title = "Главный Админ"
    else:
        db.execute("UPDATE users SET is_admin = 1, last_banner = 'admin' WHERE id = ?", (uid,))
        title = "Админ"
    db.commit()
    row = get_user(uid)
    await reply(message, added_text(f"{e('ok')} Пользователь добавлен в базу как {title}", row))


@dp.message(Command("add_a"))
async def cmd_add_a(message: Message, command: CommandObject, bot: Bot):
    await _make_admin(message, command, bot, False)


@dp.message(Command("agg"))
async def cmd_agg(message: Message, command: CommandObject, bot: Bot):
    await _make_admin(message, command, bot, True)


async def _warn(message: Message, command: CommandObject, bot: Bot, delta: int):
    if not is_owner_level(message.from_user.id):
        return await reply(message, "❌ Варны может выдавать только владелец или Главный Админ.")
    uid, _rest, err = await extract_target(command, bot)
    if err:
        return await reply(message, target_error(err))
    if delta < 0 and message.from_user.id not in OWNER_IDS:
        return await reply(message, "❌ Снимать варны может только владелец.")
    if uid == message.from_user.id:
        return await reply(message, "❌ Нельзя менять варны самому себе.")
    row = get_user(uid)
    if row["is_main"]:
        return await reply(message, "❌ У Главного Админа нет варнов.")
    if not row["is_admin"]:
        return await reply(message, "❌ Варны можно выдавать только админам.")
    new = row["warns"] + delta
    if new > MAX_WARNS:
        return await reply(message, f"❌ У админа уже {MAX_WARNS}/{MAX_WARNS} варна.")
    if new < 0:
        return await reply(message, "❌ У админа нет варнов.")
    db.execute("UPDATE users SET warns = ? WHERE id = ?", (new, uid))
    db.commit()
    row = get_user(uid)
    word = "Варн выдан" if delta > 0 else "Варн снят"
    await reply(message, added_text(f"{e('warns')} {word}: {new}/{MAX_WARNS}", row))


@dp.message(Command("warn"))
async def cmd_warn(message: Message, command: CommandObject, bot: Bot):
    await _warn(message, command, bot, +1)


@dp.message(Command("unwarn"))
async def cmd_unwarn(message: Message, command: CommandObject, bot: Bot):
    await _warn(message, command, bot, -1)


# ---------------------- премиум-эмодзи ----------------------
@dp.message(Command("emojis"))
async def cmd_emojis(message: Message):
    if not is_owner_level(message.from_user.id):
        return await reply(message, "❌ У вас нет прав.")
    lines = ["Премиум-эмодзи бота. Поставить: /setemoji ключ и в этом же сообщении "
             "вставьте премиум-эмодзи. Сбросить: /setemoji ключ -", ""]
    for key, (_char, desc) in EMOJI_KEYS.items():
        state = "премиум стоит" if get_setting(key) else "обычный"
        lines.append(f"{key} — {desc} [{state}]")
    await reply(message, esc("\n".join(lines)))


@dp.message(Command("setemoji"))
async def cmd_setemoji(message: Message, command: CommandObject):
    if not is_owner_level(message.from_user.id):
        return await reply(message, "❌ У вас нет прав.")
    args = (command.args or "").split()
    if not args or args[0] not in EMOJI_KEYS:
        return await reply(
            message,
            esc("❌ Укажите ключ из списка /emojis. Пример: /setemoji user ") + "(вставьте премиум-эмодзи)",
        )
    key = args[0]
    if len(args) > 1 and args[1] in ("-", "сброс"):
        set_setting(key, None)
        return await reply(message, "✅ Эмодзи сброшено на обычное.")
    ents = [en for en in (message.entities or []) if en.type == "custom_emoji"]
    if not ents:
        return await reply(message, "❌ Вставьте премиум-эмодзи в это же сообщение после ключа.")
    set_setting(key, ents[0].custom_emoji_id)
    await reply(message, f"✅ Готово: «{key}» теперь премиум-эмодзи.")


@dp.message(F.chat.type == "private", F.from_user.id.in_(OWNER_IDS), F.entities)
async def emoji_ids(message: Message):
    """Владелец шлёт боту в личку премиум-эмодзи — бот отвечает их ID."""
    ids = [en.custom_emoji_id for en in message.entities if en.type == "custom_emoji"]
    if ids:
        await reply(message, "ID эмодзи:\n" + "\n".join(ids))


async def main():
    global tg_client
    bot = Bot(
        TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    if API_ID and API_HASH:
        from telethon import TelegramClient

        tg_client = TelegramClient(SESSION_FILE, API_ID, API_HASH)
        await tg_client.connect()

        if not await tg_client.is_user_authorized():
            logging.error("Telethon: сессия не авторизована!")
            raise RuntimeError(
                "Файл userbot.session отсутствует или не авторизован"
            )

        logging.info("Поиск по @юзернейму через Telethon включён")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
