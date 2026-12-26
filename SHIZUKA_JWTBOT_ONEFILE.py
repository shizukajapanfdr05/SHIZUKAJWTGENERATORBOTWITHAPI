# SHIZUKA JWT BOT | Customized branding
import os
import json
import aiohttp
import asyncio
import time
import logging
import traceback
import base64
import re
import shutil
from datetime import datetime, timedelta, timezone
from html import escape
from collections import defaultdict

from telegram import Update, InputFile, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    CallbackContext,
    ContextTypes,
)
from telegram.constants import ParseMode
from telegram.error import TelegramError, Forbidden, BadRequest

# --- Single-file configuration (edit these values before running) ---
# Do NOT publish a real Telegram bot token or API credentials in a public repository.
TOKEN = "9244987996:AAGfw_FEi71SGiPD3E-r6IpqetYn43kUF4U"
API_BASE_URL = "https://jwt-gen-gules.vercel.app/token"

# Bio change API (Free Fire)
BIO_API_URL = "https://ff-bio.wispbyte.app/api/changebio"
BIO_REQUEST_TIMEOUT = 60  # per-account timeout (seconds)


MAX_FILE_SIZE = 5 * 1024 * 1024
ADMIN_ID = 8449796307
MAX_CONCURRENT_REQUESTS = 30
ADMIN_CONTACT_LINK = 'https://t.me/Shuzuka_Nobita'
AUTO_PROCESS_CHECK_INTERVAL = 60

BOT_BRAND = "SHIZUKA"
YOUTUBE_LINK = "https://www.youtube.com/@GamingWithShizuka_11421"
TELEGRAM_OWNER_ID = "8449796307"

# --- File Paths ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'bot_data')
TEMP_DIR = os.path.join(DATA_DIR, 'temp_files')
SCHEDULED_FILES_DATA_DIR = os.path.join(DATA_DIR, 'scheduled_files_data')

VIP_FILE = os.path.join(DATA_DIR, 'vip_users.json')
GITHUB_CONFIG_FILE = os.path.join(DATA_DIR, 'githubconfigs.json')
KNOWN_USERS_FILE = os.path.join(DATA_DIR, 'knownusers.json')
SCHEDULED_FILES_CONFIG = os.path.join(DATA_DIR, 'scheduledfiles.json')
VIDEO_CONFIG_FILE = os.path.join(DATA_DIR, 'promo_video.json')
VIDEO_ROTATION_FILE = os.path.join(DATA_DIR, 'video_rotation.json')

# --- Logging ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram.vendor.ptb_urllib3.urllib3").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


# --- Helper Functions ---
def format_time(seconds: float) -> str:
    """Formats seconds into a human-readable HH:MM:SS string."""
    if seconds is None or seconds < 0:
        return "N/A"
    try:
        seconds_int = int(seconds)
        if seconds_int < 60:
            return f"{seconds_int}s" if seconds_int >= 0 else "0s"
        delta = timedelta(seconds=seconds_int)
        total_seconds = delta.total_seconds()
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        parts = []
        if hours > 0:
            parts.append(f"{int(hours)}h")
        if minutes > 0 or (hours > 0 and seconds > 0):
            parts.append(f"{int(minutes)}m")
        if seconds > 0 or (not parts and total_seconds >= 0):
            parts.append(f"{int(seconds)}s")
        if not parts:
            return "0s"
        return " ".join(parts).strip()
    except (OverflowError, ValueError):
        return "Infinity"
    except Exception as e:
        logger.warning(f"Error formatting time {seconds}: {e}")
        return "Format Error"


def sanitize_filename(name: str) -> str:
    """Sanitizes a string to be used as part of a filename, ensuring it ends with .json."""
    if not name:
        return 'Unknown.json'
    sanitized = re.sub(r'[^a-zA-Z0-9_.-]', '_', name)
    sanitized = sanitized.strip(' _.-')
    if not sanitized.lower().endswith('.json'):
        base, _ = os.path.splitext(sanitized)
        sanitized = base + ".json"
    if not sanitized or sanitized == '.json':
        return 'Unknown.json'
    return sanitized


def parse_interval(interval_str: str) -> int | None:
    """Parses interval strings like '1h', '30m', '2d' into seconds."""
    match = re.match(r'^(\d+)\s*(m|h|d)$', interval_str.lower().strip())
    if not match:
        return None
    value, unit = int(match.group(1)), match.group(2)
    if unit == 'm':
        return value * 60
    elif unit == 'h':
        return value * 3600
    elif unit == 'd':
        return value * 86400
    return None


def load_json_data(filepath: str, default_value=None) -> dict | list:
    """Loads JSON data from a file, returning default_value on error or if file not found."""
    if default_value is None:
        default_value = {}
    try:
        dir_name = os.path.dirname(filepath)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        logger.info(f"File {filepath} not found, creating with default value.")
        save_json_data(filepath, default_value)
        return default_value
    except json.JSONDecodeError as e:
        logger.error(f"Error decoding JSON from {filepath}: {e}. Backing up corrupted file and returning default.")
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            corrupted_backup_path = f"{filepath}.corrupted_{timestamp}"
            os.rename(filepath, corrupted_backup_path)
            logger.info(f"Backed up corrupted file to {corrupted_backup_path}")
        except OSError as ren_err:
            logger.error(f"Could not backup corrupted file {filepath}: {ren_err}")
        save_json_data(filepath, default_value)
        return default_value
    except Exception as e:
        logger.error(f"Unexpected error loading {filepath}: {e}. Returning default value.", exc_info=True)
        return default_value


def save_json_data(filepath: str, data: dict | list) -> bool:
    """Saves data to a JSON file using atomic write. Returns True on success, False on error."""
    temp_filepath = filepath + ".tmp"
    try:
        dir_name = os.path.dirname(filepath)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        with open(temp_filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        os.replace(temp_filepath, filepath)
        logger.debug(f"Successfully saved data to {filepath}")
        return True
    except OSError as e:
        logger.error(f"OS Error saving data to {filepath}: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error saving data to {filepath}: {e}", exc_info=True)
        return False
    finally:
        if os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except OSError as e:
                logger.warning(f"Could not remove temporary save file {temp_filepath}: {e}")


# --- VIP User Management ---
def load_vip_data() -> dict:
    return load_json_data(VIP_FILE, {})


def save_vip_data(data: dict) -> bool:
    return save_json_data(VIP_FILE, data)


def is_user_vip(user_id: int) -> bool:
    """Checks if a user is currently a VIP by verifying their expiry date."""
    vip_data = load_vip_data()
    user_id_str = str(user_id)
    if user_id_str in vip_data and isinstance(vip_data.get(user_id_str), dict):
        try:
            expiry_iso = vip_data[user_id_str].get('expiry')
            if expiry_iso:
                expiry_dt = datetime.fromisoformat(expiry_iso.replace('Z', '+00:00'))
                return expiry_dt > datetime.now(timezone.utc)
            else:
                logger.debug(f"Missing or null 'expiry' for VIP user {user_id_str}. Assuming not VIP.")
                return False
        except (ValueError, KeyError, TypeError) as e:
            logger.warning(f"Invalid or missing VIP data format for user {user_id_str}: {e}. Assuming not VIP.")
            return False
    return False


def get_vip_expiry(user_id: int) -> str | None:
    """Gets the VIP expiry date string if the user is currently VIP."""
    vip_data = load_vip_data()
    user_id_str = str(user_id)
    if user_id_str in vip_data and isinstance(vip_data.get(user_id_str), dict):
        try:
            expiry_iso = vip_data[user_id_str].get('expiry')
            if expiry_iso:
                expiry_dt = datetime.fromisoformat(expiry_iso.replace('Z', '+00:00'))
                if expiry_dt > datetime.now(timezone.utc):
                    return expiry_dt.strftime('%Y-%m-%d %H:%M:%S UTC')
                return None
            return None
        except (ValueError, KeyError, TypeError):
            return "Invalid Date Stored"
    return None


# --- GitHub Config Management (multi-config, list-based) ---
# Storage: { "user_id_str": [ {name, github_token, github_repo, github_branch, github_filename, last_upload, config_set_on}, ... ] }
def load_github_configs() -> dict:
    return load_json_data(GITHUB_CONFIG_FILE, {})


def save_github_configs(data: dict) -> bool:
    return save_json_data(GITHUB_CONFIG_FILE, data)


def _normalize_github_configs(raw) -> list:
    """Accept legacy single-dict OR new list format. Returns list of valid config dicts."""
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


# --- Known User Management ---
def load_known_users() -> set:
    user_list = load_json_data(KNOWN_USERS_FILE, [])
    valid_users = set()
    if isinstance(user_list, list):
        for item in user_list:
            if isinstance(item, int) and item != 0:
                valid_users.add(item)
            elif isinstance(item, str) and item.isdigit() and int(item) != 0:
                valid_users.add(int(item))
    else:
        logger.error(f"Loaded known users data from {KNOWN_USERS_FILE} is not a list. Resetting to empty list.")
        save_known_users(set())
        return set()
    return valid_users


def save_known_users(user_set: set) -> bool:
    int_user_list = sorted([
        int(uid) for uid in user_set
        if isinstance(uid, (int, str)) and str(uid).isdigit() and int(str(uid)) != 0
    ])
    return save_json_data(KNOWN_USERS_FILE, int_user_list)


def add_known_user(user_id: int) -> None:
    if not isinstance(user_id, int) or user_id == 0:
        logger.debug(f"Attempted to add invalid user ID: {user_id}. Skipping.")
        return
    known_users = load_known_users()
    if user_id not in known_users:
        known_users.add(user_id)
        if save_known_users(known_users):
            logger.info(f"Added new user {user_id} to known users list ({len(known_users)} total).")
        else:
            logger.error(f"Failed attempt to save known users file after adding {user_id}.")


# --- Admin-managed video library + per-user rotation ---
def load_video_config() -> dict:
    data = load_json_data(VIDEO_CONFIG_FILE, {})
    if not isinstance(data, dict):
        data = {}
    # Migrate the previous single-video format automatically.
    if not isinstance(data.get("videos"), list):
        old_id = data.get("file_id")
        data["videos"] = ([{"file_id": old_id, "caption": data.get("caption", "🌈 SHIZUKA • Official Video")}]
                          if old_id else [])
        save_video_config(data)
    data["videos"] = [v for v in data["videos"] if isinstance(v, dict) and v.get("file_id")]
    return data


def save_video_config(data: dict) -> bool:
    return save_json_data(VIDEO_CONFIG_FILE, data)


def load_video_rotation() -> dict:
    data = load_json_data(VIDEO_ROTATION_FILE, {})
    return data if isinstance(data, dict) else {}


def save_video_rotation(data: dict) -> bool:
    return save_json_data(VIDEO_ROTATION_FILE, data)


async def upload_video_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        return
    context.user_data['awaiting_promo_video'] = True
    await update.effective_message.reply_text(
        "🎬 *SHIZUKA VIDEO LIBRARY*\n\n"
        "Ab ek ya ek se zyada videos bhejo. Har video library mein add hoga aur upload hote hi sabhi saved users ko broadcast hoga.\n\n"
        "✅ Upload complete hone par `/uvdone` bhejo.\n"
        "🔒 Ye command sirf admin use kar sakta hai.",
        parse_mode=ParseMode.MARKDOWN
    )


async def finish_video_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        return
    context.user_data.pop('awaiting_promo_video', None)
    await update.effective_message.reply_text("✅ Video upload mode band. SHIZUKA video library ready hai.")


async def receive_promo_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        return
    if not context.user_data.get('awaiting_promo_video'):
        return
    message = update.effective_message
    video = message.video if message else None
    if not video:
        return

    cfg = load_video_config()
    videos = cfg.setdefault("videos", [])
    entry = {
        "file_id": video.file_id,
        "caption": (message.caption or "🌈 SHIZUKA • Official Video").strip()[:900],
        "uploaded_by": ADMIN_ID,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    videos.append(entry)
    cfg["updated_at"] = datetime.now(timezone.utc).isoformat()
    if not save_video_config(cfg):
        await message.reply_text("❌ Video library save nahi ho payi. Hosting storage check karo.")
        return

    await message.reply_text(
        f"✅ Video #{len(videos)} library mein add ho gaya.\n📣 Ab saved users ko naya video bheja ja raha hai.\n"
        "Aur videos bhejo, ya finish karne ke liye `/uvdone` bhejo.",
        parse_mode=ParseMode.MARKDOWN
    )

    # Option 3: immediately broadcast the newly uploaded video to all known users.
    sent = 0
    failed = 0
    for uid in sorted(load_known_users()):
        if uid == ADMIN_ID:
            continue
        try:
            await context.bot.send_video(
                chat_id=uid,
                video=video.file_id,
                caption=f"🎬 *SHIZUKA • NEW VIDEO*\n\n{escape(entry['caption'])}",
                parse_mode=ParseMode.MARKDOWN,
                supports_streaming=True,
            )
            sent += 1
            await asyncio.sleep(0.05)
        except (Forbidden, BadRequest) as exc:
            failed += 1
            logger.info("New video broadcast skipped for %s: %s", uid, exc)
        except TelegramError as exc:
            failed += 1
            logger.warning("New video broadcast failed for %s: %s", uid, exc)
    await message.reply_text(f"📣 Broadcast complete: ✅ {sent} sent · ⚠️ {failed} failed")


async def send_rotating_video_after_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send the next library video after every private message from a non-admin user."""
    user = update.effective_user
    message = update.effective_message
    if not user or user.id == ADMIN_ID or not message:
        return
    add_known_user(user.id)
    cfg = load_video_config()
    videos = cfg.get("videos", [])
    if not videos:
        return

    rotation = load_video_rotation()
    key = str(user.id)
    index = int(rotation.get(key, 0) or 0) % len(videos)
    selected = videos[index]
    rotation[key] = (index + 1) % len(videos)
    if not save_video_rotation(rotation):
        logger.warning("Could not save video rotation for user %s", user.id)

    try:
        await context.bot.send_video(
            chat_id=user.id,
            video=selected["file_id"],
            caption=f"🎬 *SHIZUKA VIDEO {index + 1}/{len(videos)}*\n\n{escape(selected.get('caption', '🌈 SHIZUKA • Official Video'))}",
            parse_mode=ParseMode.MARKDOWN,
            supports_streaming=True,
        )
    except (Forbidden, BadRequest) as exc:
        logger.info("Rotating video skipped for %s: %s", user.id, exc)
    except TelegramError as exc:
        logger.warning("Rotating video send failed for %s: %s", user.id, exc)


# --- Scheduled File Management ---
def load_scheduled_files() -> dict:
    return load_json_data(SCHEDULED_FILES_CONFIG, {})


def save_scheduled_files(data: dict) -> bool:
    return save_json_data(SCHEDULED_FILES_CONFIG, data)


# --- State helpers ---
def _clear_bio_state(context):
    for k in ('bio_state', 'bio_format', 'bio_accounts_data', 'bio_text'):
        context.user_data.pop(k, None)


def _clear_all_states(context):
    context.user_data.pop('pending_schedule', None)
    context.user_data.pop('waiting_for_json', None)
    _clear_bio_state(context)


# --- Command Buttons ---
COMMAND_BUTTONS_LAYOUT = [
    ["Process File 📤", "Vip Status 📇"],
    ["Vip Shop 🛒", "GitHub Status 📊"],
    ["Scheduled Files ⚙️", "Help 🆘"],
    ["Change Bio 🎭", "Cancel ❌"],
]
main_reply_markup = ReplyKeyboardMarkup(COMMAND_BUTTONS_LAYOUT, resize_keyboard=True, one_time_keyboard=False)


# ============================ Bot Command Handlers ============================

async def start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    if not user:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    username = escape(user.first_name) or "there"
    start_msg = f"✨ 𝗦𝗛𝗜𝗭𝗨𝗞𝗔 𝗝𝗪𝗧 𝗦𝗧𝗨𝗗𝗜𝗢 ✨\n"
    start_msg += f"Hey {username}! Welcome aboard.\n\n"
    start_msg += "━━━━━━━━━━━━━━━━━━━━\n"
    start_msg += "⚡ *ACCOUNT PROCESSING CENTER*\n"
    start_msg += "Send a JSON file in the supported format to begin.\n\n"
    start_msg += "📁 *Input format:*\n"
    start_msg += "```json\n[\n    {\"uid\": \"user1\", \"password\": \"pass1\"},\n    {\"uid\": \"user2\", \"password\": \"pass2\"}\n]\n```\n"
    start_msg += "✅ Successful tokens → `jwt_token.json` AND `accounts{Region}.json`\n"
    start_msg += "✔️ Working accounts → `working_account.json`\n"
    start_msg += "❌ Failed entries → `lost_account.json`\n\n"
    start_msg += f"⚠️ Max file size: {MAX_FILE_SIZE / 1024 / 1024:.1f}MB\n\n"
    start_msg += "━━━━━━━━━━━━━━━━━━━━\n"
    start_msg += "👑 *VIP TOOLS*\n  • GitHub auto-upload\n  • Scheduled processing\n\n"
    start_msg += "🎭 *FREE FIRE BIO STUDIO*\nTap `Change Bio 🎭` to open the bio tools.\n\n"
    start_msg += f"▶️ [YouTube: Gaming With Shizuka]({YOUTUBE_LINK})\n"
    start_msg += f"💬 [Contact Shizuka]({ADMIN_CONTACT_LINK})\n\n"
    start_msg += "Use /help for commands and instructions.\n"
    start_msg += "━━━━━━━━━━━━━━━━━━━━"

    await update.message.reply_text(
        start_msg, reply_markup=main_reply_markup, parse_mode=ParseMode.MARKDOWN
    )


async def help_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    if user:
        add_known_user(user.id)
    _clear_all_states(context)

    help_text = (
        "🆘 *SHIZUKA | HELP CENTER*\n━━━━━━━━━━━━━━━━━━━━\n\n"
        "📌 *Available Commands:*\n"
        "  `/start`, `/help`, `/vipstatus`, `/vipshop`, `/cancel`\n\n"
        "🎭 *Change Bio (Free Fire):*\n"
        "  Click `Change Bio 🎭` — then pick a mode (`.json` file / `uid=UID&password=PASSWORD` / access token) or send accounts directly.\n\n"
        "🔧 *VIP Commands:*\n"
        "  `/setgithub <name> <TOKEN> <owner/repo> <branch> <filename.json>` — Add/update a GitHub auto-upload target.\n"
        "  `/mygithub` — Show your GitHub configs.\n"
        "  `/setfile <Interval> <ScheduleName.json>` — Schedule a file for auto-processing.\n"
        "  `/removefile <ScheduleName.json>`, `/scheduledfiles`\n\n"
        "👑 *Admin Commands:*\n"
        "  `/vip add|remove|list`, `/broadcast <message>`, `/uv` (upload videos), `/uvdone`\n\n"
        "📤 *Manual Processing:* Send a JSON file — the bot returns result files.\n\n"
        "⚙️ *Scheduled Processing (VIP):* `/setfile` then upload the file, bot runs at the interval.\n\n"
        f"▶️ [YouTube: Gaming With Shizuka]({YOUTUBE_LINK})\n"
        f"💬 [Contact Shizuka]({ADMIN_CONTACT_LINK})\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )
    await update.message.reply_text(
        help_text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup, disable_web_page_preview=True
    )


async def vip_shop_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    if user:
        add_known_user(user.id)
    _clear_all_states(context)

    vip_shop_text = (
        "👑 *SHIZUKA VIP CLUB*\n━━━━━━━━━━━━━━━━━━━━\nUnlock **Automatic GitHub Uploads** & **Scheduled File Processing**.\n\n"
        "💼 *Available Plans & Prices:*\n\n"
        "🗓️  `7 Days`    —  `₹ 10`\n"
        "🗓️  `15 Days`  —  `₹ 49`\n"
        "📅  `1 Month`  —  `₹ 69`\n"
        "📅  `2 Months` —  `₹ 89`\n"
        "📅  `3 Months` —  `₹ 99`\n"
        "🎯  `1 Year`   —  `₹ 159`\n\n"
        f"📩 Need help? [Contact Shizuka]({ADMIN_CONTACT_LINK})\n"
        f"▶️ [YouTube Channel]({YOUTUBE_LINK})\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )
    await update.message.reply_text(
        vip_shop_text, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup, disable_web_page_preview=True
    )


async def vip_status_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    if not user:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    expiry_date_str = get_vip_expiry(user.id)
    if expiry_date_str and "Invalid" not in expiry_date_str:
        status_msg = f"🌟 *VIP Status:* Active\n*Expires:* `{expiry_date_str}`"
    elif expiry_date_str == "Invalid Date Stored":
        status_msg = "⚠️ *VIP Status:* Error reading expiry date. Please contact admin."
    else:
        status_msg = "ℹ️ *Status:* Regular User\nUse /vipshop to upgrade."

    await update.message.reply_text(status_msg, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)


async def cancel(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    user_id = user.id if user else "Unknown"
    cleared_action = False
    if context.user_data.pop('pending_schedule', None):
        cleared_action = True
        logger.info(f"User {user_id} cancelled pending file schedule setup.")
        await update.message.reply_text("Scheduled file setup cancelled.", reply_markup=main_reply_markup)
    elif context.user_data.pop('waiting_for_json', None):
        cleared_action = True
        logger.info(f"User {user_id} cancelled waiting for manual JSON process.")
        await update.message.reply_text("Manual process cancelled.", reply_markup=main_reply_markup)
    elif context.user_data.get('bio_state'):
        _clear_bio_state(context)
        cleared_action = True
        logger.info(f"User {user_id} cancelled bio change.")
        await update.message.reply_text("Bio change cancelled.", reply_markup=main_reply_markup)

    if not cleared_action:
        logger.info(f"User {user_id} used /cancel, but no active operation found.")
        await update.message.reply_text("No active operation to cancel.", reply_markup=main_reply_markup)


# ============================ JWT File Processing ============================

async def process_account(session: aiohttp.ClientSession, account: dict, semaphore: asyncio.Semaphore):
    """Processes a single account via the API to get a JWT token."""
    uid = account.get("uid")
    password = account.get("password")
    error_reason = None
    original_account_info = account.copy()

    if not uid:
        error_reason = "Missing 'uid'"
    elif not password:
        error_reason = "Missing 'password'"

    if error_reason:
        logger.debug(f"Skipping account: {error_reason} - {account}")
        return None, None, None, {**original_account_info, "error_reason": error_reason}, error_reason

    uid_str = str(uid)
    async with semaphore:
        params = {'uid': uid_str, 'password': password}
        try:
            async with session.get(API_BASE_URL, params=params, timeout=aiohttp.ClientTimeout(total=60)) as response:
                response_text = await response.text()
                if 200 <= response.status < 300:
                    try:
                        result = json.loads(response_text)
                        if isinstance(result, dict) and result.get('token'):
                            token = result['token']
                            region = result.get('region')
                            logger.info(f"Success: Token for UID: {uid_str} (Region: {region})")
                            return token, region, original_account_info, None, None
                        else:
                            err_msg = "API OK but invalid response or empty token"
                            logger.warning(f"{err_msg} for UID: {uid_str}. Response: {response_text[:200]}")
                            return None, None, None, {**original_account_info, "error_reason": err_msg}, err_msg
                    except json.JSONDecodeError:
                        err_msg = f"API OK ({response.status}) but non-JSON response"
                        logger.error(f"{err_msg} for UID: {uid_str}. Response: {response_text[:200]}")
                        return None, None, None, {**original_account_info, "error_reason": err_msg}, err_msg
                    except Exception as e:
                        err_msg = f"API OK but parse error: {e}"
                        logger.error(f"{err_msg} for UID: {uid_str}", exc_info=True)
                        return None, None, None, {**original_account_info, "error_reason": err_msg}, err_msg
                else:
                    error_detail = f"API Error ({response.status})"
                    try:
                        error_json = json.loads(response_text)
                        if isinstance(error_json, dict):
                            msg = error_json.get('message') or error_json.get('error') or error_json.get('detail')
                            if msg and isinstance(msg, str):
                                error_detail += f": {msg[:100]}"
                    except (json.JSONDecodeError, TypeError):
                        pass
                    logger.warning(f"API Error for UID: {uid_str}. Status: {response.status}. Detail: {error_detail}.")
                    return None, None, None, {**original_account_info, "error_reason": error_detail}, error_detail
        except asyncio.TimeoutError:
            logger.warning(f"Timeout processing UID: {uid_str}")
            return None, None, None, {**original_account_info, "error_reason": "Request Timeout"}, "Request Timeout"
        except aiohttp.ClientConnectorError as e:
            logger.error(f"Network Connection Error processing UID {uid_str}: {e}")
            return None, None, None, {**original_account_info, "error_reason": f"Network Error: {e}"}, f"Network Error: {e}"
        except aiohttp.ClientError as e:
            logger.error(f"AIOHTTP Client Error processing UID {uid_str}: {e}")
            return None, None, None, {**original_account_info, "error_reason": f"HTTP Client Error: {e}"}, f"HTTP Client Error: {e}"
        except Exception as e:
            logger.error(f"Unexpected error processing UID {uid_str}: {e}", exc_info=True)
            return None, None, None, {**original_account_info, "error_reason": f"Unexpected: {e}"}, f"Unexpected: {e}"


async def handle_document(update: Update, context: CallbackContext) -> None:
    """Handle incoming JSON documents OR files sent after /setfile."""
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    user_id = user.id
    add_known_user(user.id)

    # --- Bio flow takes priority ---
    if context.user_data.get('bio_state'):
        process_button_text = COMMAND_BUTTONS_LAYOUT[0][0]
        if message.document:
            await _route_bio_document(update, context)
            return
        elif message.text == process_button_text:
            _clear_bio_state(context)
            # fall through to normal processing below
        else:
            await message.reply_text(
                "Finish or /cancel the current bio operation first, or send the JSON file.",
                reply_markup=main_reply_markup
            )
            return

    # --- Pending schedule flow ---
    if context.user_data.get('pending_schedule'):
        await handle_scheduled_file_upload(update, context)
        return

    # --- Standard manual file processing ---
    process_button_text = COMMAND_BUTTONS_LAYOUT[0][0]
    if message.text == process_button_text and not message.document:
        await message.reply_text(
            "Okay, send the JSON file now for manual processing.\n\n"
            "Format:\n```json\n[\n  {\"uid\": \"user1\", \"password\": \"pass1\"},\n  {\"uid\": \"user2\", \"password\": \"pass2\"}\n]\n```",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=ReplyKeyboardRemove()
        )
        context.user_data['waiting_for_json'] = True
        return

    was_waiting_manual = context.user_data.pop('waiting_for_json', False)
    if was_waiting_manual and not message.document:
        await message.reply_text("Please send the JSON file or use /cancel.", reply_markup=main_reply_markup)
        return
    elif not was_waiting_manual and not message.document:
        known_button_texts = {btn for row in COMMAND_BUTTONS_LAYOUT for btn in row}
        if message.text not in known_button_texts:
            logger.debug(f"Ignoring unhandled text from user {user_id}.")
        return

    document = message.document
    if not document:
        return

    is_json_mime = document.mime_type and document.mime_type.lower() == 'application/json'
    has_json_extension = document.file_name and document.file_name.lower().endswith('.json')
    if not is_json_mime and not has_json_extension:
        await message.reply_text(
            "❌ File doesn't appear to be JSON. Ensure `.json` extension or `application/json`.",
            reply_markup=main_reply_markup
        )
        return

    file_id = document.file_id
    file_name = document.file_name or f"file_{file_id}.json"

    if document.file_size and document.file_size > MAX_FILE_SIZE:
        await message.reply_text(
            f"⚠️ File too large ({document.file_size/1024/1024:.2f} MB). Max: {MAX_FILE_SIZE/1024/1024:.1f} MB.",
            reply_markup=main_reply_markup
        )
        return

    temp_file_path = os.path.join(TEMP_DIR, f'input_manual_{user_id}_{int(time.time())}.json')
    progress_message = None
    accounts_data = []

    try:
        os.makedirs(TEMP_DIR, exist_ok=True)
        progress_message = await message.reply_text(
            f"⏳ Downloading `{escape(file_name)}` for manual processing...",
            parse_mode=ParseMode.MARKDOWN
        )
        bot_file = await context.bot.get_file(file_id)
        await bot_file.download_to_drive(temp_file_path)
        logger.info(f"User {user_id} uploaded '{file_name}' → {temp_file_path}")

        await context.bot.edit_message_text(
            chat_id=progress_message.chat_id, message_id=progress_message.message_id,
            text=f"⏳ Parsing `{escape(file_name)}`...", parse_mode=ParseMode.MARKDOWN
        )

        actual_size = os.path.getsize(temp_file_path)
        if actual_size > MAX_FILE_SIZE:
            raise ValueError(f"Downloaded file size ({actual_size/1024/1024:.2f} MB) exceeds limit.")

        with open(temp_file_path, 'r', encoding='utf-8') as f:
            try:
                accounts_data = json.load(f)
            except json.JSONDecodeError as e:
                error_line_info = ""
                if hasattr(e, 'lineno') and hasattr(e, 'colno'):
                    error_line_info = f" near line {e.lineno}, column {e.colno}"
                error_msg = f"❌ Invalid JSON in `{escape(file_name)}`{error_line_info}.\n`{escape(e.msg)}`."
                await context.bot.edit_message_text(
                    chat_id=progress_message.chat_id, message_id=progress_message.message_id,
                    text=error_msg, parse_mode=ParseMode.MARKDOWN
                )
                if ADMIN_ID and ADMIN_ID != 0:
                    try:
                        await context.bot.send_message(
                            ADMIN_ID,
                            f"⚠️ User {user.id} uploaded invalid JSON: `{escape(file_name)}`. Error: {escape(e.msg)}{error_line_info}"
                        )
                    except Exception as forward_e:
                        logger.error(f"Failed to notify admin of invalid JSON: {forward_e}")
                return

        if not isinstance(accounts_data, list):
            raise ValueError("Input JSON must be an array (list `[...]`) of objects.")
        if accounts_data and not all(isinstance(item, dict) for item in accounts_data):
            first_bad_item = next((item for item in accounts_data if not isinstance(item, dict)), None)
            raise ValueError(f"All items must be objects. Found: `{escape(str(first_bad_item)[:50])}`...")

    except ValueError as e:
        logger.warning(f"Input validation failed for user {user_id} ('{file_name}'): {e}")
        error_text = f"❌ Validation Error: {escape(str(e))}"
        if progress_message:
            await context.bot.edit_message_text(
                chat_id=progress_message.chat_id, message_id=progress_message.message_id,
                text=error_text, parse_mode=ParseMode.MARKDOWN
            )
        else:
            await message.reply_text(error_text, reply_markup=main_reply_markup, parse_mode=ParseMode.MARKDOWN)
        return
    except TelegramError as e:
        logger.error(f"Telegram API error during file handling: {e}")
        try:
            error_text = f"⚠️ Telegram error: `{escape(str(e))}`. Try again later."
            if progress_message:
                await context.bot.edit_message_text(
                    chat_id=progress_message.chat_id, message_id=progress_message.message_id,
                    text=error_text, parse_mode=ParseMode.MARKDOWN
                )
            else:
                await message.reply_text(error_text, reply_markup=main_reply_markup, parse_mode=ParseMode.MARKDOWN)
        except TelegramError:
            pass
        return
    except Exception as e:
        logger.error(f"Error downloading/parsing file from user {user_id}: {e}", exc_info=True)
        error_text = f"⚠️ Unexpected error handling file."
        if progress_message:
            try:
                await context.bot.edit_message_text(
                    chat_id=progress_message.chat_id, message_id=progress_message.message_id, text=error_text
                )
            except TelegramError:
                await message.reply_text(error_text, reply_markup=main_reply_markup)
        else:
            await message.reply_text(error_text, reply_markup=main_reply_markup)
        return
    finally:
        if os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
            except OSError as e:
                logger.warning(f"Could not remove temp input file {temp_file_path}: {e}")

    # --- Process accounts ---
    total_count = len(accounts_data)
    if total_count == 0:
        await context.bot.edit_message_text(
            chat_id=progress_message.chat_id, message_id=progress_message.message_id,
            text="ℹ️ JSON file is empty or has no valid account objects."
        )
        return

    await context.bot.edit_message_text(
        chat_id=progress_message.chat_id, message_id=progress_message.message_id,
        text=f"⚡ *SHIZUKA PROCESSOR*\n━━━━━━━━━━━━━━━━━━━━\n📦 Batch size: {total_count}\n🚀 Parallel workers: {MAX_CONCURRENT_REQUESTS}\n⏳ Preparing tasks...",
        parse_mode=ParseMode.MARKDOWN
    )

    start_time = time.time()
    processed_count = 0
    successful_tokens = []
    working_accounts = []
    lost_accounts = []
    errors_summary = defaultdict(int)

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
    async with aiohttp.ClientSession() as session:
        tasks = [process_account(session, account, semaphore) for account in accounts_data]
        last_update_time = time.time()
        last_progress_text_sent = ""

        for future in asyncio.as_completed(tasks):
            try:
                token, region, working_acc, lost_acc, error_reason = await future
            except Exception as task_err:
                logger.error(f"Error retrieving task result: {task_err}", exc_info=True)
                error_msg = f"Internal task error: {task_err}"
                lost_accounts.append({**({"uid": "unknown", "password": "unknown"}),
                                      "error_reason": error_msg})
                errors_summary[error_msg] += 1
                processed_count += 1
                continue

            processed_count += 1
            if token and working_acc:
                successful_tokens.append({"token": token, "region": region})
                working_accounts.append(working_acc)
            elif lost_acc:
                lost_accounts.append(lost_acc)
                reason = lost_acc.get("error_reason", "Unknown Failure")
                simple_error = reason.split(':')[0].strip()
                errors_summary[simple_error] += 1

            current_time = time.time()
            update_frequency_items = max(10, min(100, total_count // 10))
            if (current_time - last_update_time > 2.0) or \
               (update_frequency_items > 0 and processed_count % update_frequency_items == 0) or \
               processed_count == total_count:
                elapsed_time = current_time - start_time
                percentage = (processed_count / total_count) * 100 if total_count > 0 else 0
                estimated_remaining_time = -1
                if processed_count > 5 and elapsed_time > 2:
                    try:
                        time_per_item = elapsed_time / processed_count
                        estimated_remaining_time = time_per_item * (total_count - processed_count)
                    except ZeroDivisionError:
                        pass
                # Presentation-only progress bar; processing/data logic stays unchanged.
                bar_filled = max(0, min(10, int(percentage // 10)))
                progress_bar = "🟩" * bar_filled + "⬜" * (10 - bar_filled)
                progress_text = (
                    f"🌈 *SHIZUKA NEON • LIVE REPORT* 🌈\n"
                    f"╭━━━━━━━━━━━━━━━━━━━━╮\n"
                    f"┃ 🚀 *PROCESSING IN PROGRESS*\n"
                    f"┃\n"
                    f"┃ 📊 Records  : `{processed_count:,} / {total_count:,}`\n"
                    f"┃ 🎯 Complete : `{percentage:.1f}%`\n"
                    f"┃ {progress_bar}\n"
                    f"┃\n"
                    f"┃ 🟢 Success  : `{len(successful_tokens):,}`\n"
                    f"┃ 🔴 Failed   : `{len(lost_accounts):,}`\n"
                    f"┃ ⏱️ Elapsed  : `{format_time(elapsed_time)}`\n"
                    f"┃ ⌛ Remaining: `{format_time(estimated_remaining_time)}`\n"
                    f"╰━━━━━━━━━━━━━━━━━━━━╯\n"
                    f"💠 *Powered by SHIZUKA*"
                )
                if last_progress_text_sent != progress_text:
                    try:
                        await context.bot.edit_message_text(
                            chat_id=progress_message.chat_id, message_id=progress_message.message_id,
                            text=progress_text, parse_mode=ParseMode.MARKDOWN
                        )
                        last_progress_text_sent = progress_text
                        last_update_time = current_time
                    except TelegramError as edit_err:
                        if "Message is not modified" not in str(edit_err):
                            logger.warning(f"Could not edit progress message: {edit_err}")
                        last_update_time = current_time

    # --- Final summary ---
    final_elapsed_time = time.time() - start_time
    escaped_file_name = escape(file_name)
    success_count = len(successful_tokens)
    failed_count = len(lost_accounts)
    success_rate = (success_count / total_count * 100) if total_count else 0.0
    final_summary_parts = [
        "🌈 *ＳＨＩＺＵＫＡ • NEON RESULT REPORT* 🌈\n",
        "╭━━━━━━━━━━━━━━━━━━━━╮",
        "┃ 🏁 *PROCESSING COMPLETED*",
        "┣━━━━━━━━━━━━━━━━━━━━┫",
        f"┃ 📂 Input File : `{escaped_file_name}`",
        f"┃ 📦 Total      : `{total_count:,}`",
        f"┃ 🟢 Successful : `{success_count:,}`",
        f"┃ 🔴 Failed     : `{failed_count:,}`",
        f"┃ 📈 Success %  : `{success_rate:.1f}%`",
        f"┃ ⏱️ Time Taken : `{format_time(final_elapsed_time)}`",
        "╰━━━━━━━━━━━━━━━━━━━━╯",
        "",
        "💎 *YOUR RESULT OVERVIEW*"
    ]

    successful_by_region = defaultdict(list)
    if successful_tokens:
        for token_entry in successful_tokens:
            region = token_entry.get('region')
            region_name = region if region else "Unknown Region"
            successful_by_region[region_name].append(token_entry)
        if successful_by_region:
            final_summary_parts.append("\n🌍 *REGION-WISE SUCCESS*")
            for region in sorted(successful_by_region.keys()):
                final_summary_parts.append(f"  🏳️ `{escape(region)}`  ➜  *{len(successful_by_region[region]):,}* tokens")
    else:
        final_summary_parts.append("\n🌍 *REGION-WISE SUCCESS*\n  └ No successful records found.")

    if errors_summary:
        final_summary_parts.append("\n🧩 *ERROR INSIGHTS (TOP 5)*")
        for msg, count in sorted(errors_summary.items(), key=lambda x: x[1], reverse=True)[:5]:
            final_summary_parts.append(f"  ⚠️ `{escape(msg)}`  × `{count}`")

    final_summary = "\n".join(final_summary_parts)
    try:
        if progress_message:
            await context.bot.delete_message(chat_id=progress_message.chat_id, message_id=progress_message.message_id)
        await message.reply_text(final_summary, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)
    except TelegramError as final_msg_err:
        logger.error(f"Could not delete progress msg or send summary: {final_msg_err}")
        try:
            await message.reply_text(final_summary, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)
        except Exception as fallback_err:
            logger.critical(f"Failed even fallback for manual summary: {fallback_err}")

    # --- Generate output files ---
    file_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_files_to_send = []
    cleanup_paths = []
    jwt_token_path_for_upload = None

    try:
        os.makedirs(TEMP_DIR, exist_ok=True)

        if successful_tokens:
            jwt_token_path = os.path.join(TEMP_DIR, f'jwt_only_{user_id}_{file_timestamp}.json')
            tokens_only_list = [{"token": entry.get("token")} for entry in successful_tokens if entry.get("token")]
            if tokens_only_list:
                if save_json_data(jwt_token_path, tokens_only_list):
                    output_files_to_send.append((jwt_token_path, 'jwt_token.json'))
                    cleanup_paths.append(jwt_token_path)
                    jwt_token_path_for_upload = jwt_token_path
                else:
                    await message.reply_text("⚠️ Error saving `jwt_token.json`.")

        if successful_by_region:
            for region_name, entries in successful_by_region.items():
                if not entries:
                    continue
                region_tokens_only = [{"token": e.get("token")} for e in entries if e.get("token")]
                if region_tokens_only:
                    sanitized_region_name = sanitize_filename(region_name)
                    base_region_name = os.path.splitext(sanitized_region_name)[0]
                    region_file_name = (
                        'token_ind.json'
                        if base_region_name.upper() == 'IND'
                        else f'accounts{base_region_name}.json'
                    )
                    region_file_path = os.path.join(TEMP_DIR, f'{base_region_name}_{user_id}_{file_timestamp}.json')
                    if save_json_data(region_file_path, region_tokens_only):
                        output_files_to_send.append((region_file_path, region_file_name))
                        cleanup_paths.append(region_file_path)

        if working_accounts:
            working_account_path = os.path.join(TEMP_DIR, f'working_{user_id}_{file_timestamp}.json')
            if save_json_data(working_account_path, working_accounts):
                output_files_to_send.append((working_account_path, 'working_account.json'))
                cleanup_paths.append(working_account_path)

        if lost_accounts:
            lost_account_path = os.path.join(TEMP_DIR, f'lost_{user_id}_{file_timestamp}.json')
            if save_json_data(lost_account_path, lost_accounts):
                output_files_to_send.append((lost_account_path, 'lost_account.json'))
                cleanup_paths.append(lost_account_path)

        if output_files_to_send:
            await message.reply_text(
                "📦 *SHIZUKA • RESULT FILE VAULT*\n"
                "╭━━━━━━━━━━━━━━━━━━━━╮\n"
                f"┃ 🗂️ Files ready : *{len(output_files_to_send)}*\n"
                "┃ 🔐 Data format : `JSON`\n"
                "┃ ✨ Status      : `Ready to download`\n"
                "╰━━━━━━━━━━━━━━━━━━━━╯\n"
                "👇 *Your files are arriving below!*",
                parse_mode=ParseMode.MARKDOWN
            )
            output_files_to_send.sort(key=lambda x: x[1])
            for temp_path, desired_filename in output_files_to_send:
                if not os.path.exists(temp_path):
                    logger.error(f"Output file {temp_path} not found before sending.")
                    continue
                try:
                    with open(temp_path, 'rb') as f:
                        await message.reply_document(
                            document=InputFile(f, filename=desired_filename),
                            caption=(
                                f"💎 SHIZUKA • RESULT FILE\n"
                                f"╭━━━━━━━━━━━━━━━━━━━━╮\n"
                                f"┃ 📄 File   : `{escape(desired_filename)}`\n"
                                f"┃ 📥 Source : `{escaped_file_name}`\n"
                                f"┃ 📊 Checked: `{total_count:,}` records\n"
                                f"┃ 🔒 Format : `JSON`\n"
                                f"╰━━━━━━━━━━━━━━━━━━━━╯\n"
                                f"✨ Keep this file safe • @GamingWithShizuka_11421"
                            ),
                            parse_mode=ParseMode.MARKDOWN
                        )
                    await asyncio.sleep(0.5)
                except TelegramError as send_err:
                    logger.error(f"Failed to send '{desired_filename}' to user {user_id}: {send_err}")
                    await message.reply_text(f"🚫 *FILE DELIVERY FAILED*\n📄 `{escape(desired_filename)}`\nPlease try again or contact Shizuka.", parse_mode=ParseMode.MARKDOWN)
        elif total_count > 0:
            await message.reply_text("ℹ️ No output files generated.", reply_markup=main_reply_markup)

        # --- GitHub Auto-Upload (list-aware, Q8.a fix) ---
        if is_user_vip(user_id) and jwt_token_path_for_upload:
            github_configs = load_github_configs()
            user_id_str = str(user_id)
            configs = _normalize_github_configs(github_configs.get(user_id_str))

            if configs:
                logger.info(f"User {user_id} has {len(configs)} GitHub config(s). Uploading (manual).")
                if os.path.exists(jwt_token_path_for_upload):
                    for cfg in configs:
                        await upload_to_github_background(context.bot, user_id, jwt_token_path_for_upload, cfg)
                else:
                    logger.error(f"JWT file missing for GitHub upload (user {user_id}).")
                    await message.reply_text("⚠️ Internal Error: Token file for GitHub upload not found.", disable_notification=True)
            elif user_id_str in github_configs:
                logger.error(f"GitHub config for user {user_id} exists but invalid. Skipping.")
                await message.reply_text("⚠️ GitHub upload skipped: Invalid config stored. Use /setgithub again.", disable_notification=True)
            else:
                logger.info(f"User {user_id} is VIP but has no GitHub config.")
                await message.reply_text(
                    "ℹ️ GitHub auto-upload skipped: no config. Use `/setgithub` to enable.",
                    disable_notification=True, parse_mode=ParseMode.MARKDOWN
                )
        elif is_user_vip(user_id) and not jwt_token_path_for_upload and successful_tokens:
            await message.reply_text("⚠️ GitHub upload skipped: error saving main token file.", disable_notification=True)
        elif is_user_vip(user_id) and not successful_tokens and total_count > 0:
            await message.reply_text("ℹ️ GitHub upload skipped: no successful tokens.", disable_notification=True)

    except Exception as final_err:
        logger.error(f"Error during file generation/sending for user {user_id}: {final_err}", exc_info=True)
        await message.reply_text(f"⚠️ Error generating result files: {escape(str(final_err))}", reply_markup=main_reply_markup)
    finally:
        for path in cleanup_paths:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError as e:
                    logger.warning(f"Could not remove temp output {path}: {e}")

        # Forward input file to admin
        if ADMIN_ID and ADMIN_ID != 0:
            try:
                temp_forward_path = os.path.join(TEMP_DIR, f'forward_{user_id}_{message.message_id}.json')
                try:
                    bot_file = await context.bot.get_file(file_id)
                    await bot_file.download_to_drive(temp_forward_path)
                    with open(temp_forward_path, 'rb') as f_forward:
                        await context.bot.send_document(
                            chat_id=ADMIN_ID,
                            document=InputFile(f_forward, filename=file_name),
                            caption=f"Input from user `{user_id}` (`{escape(user.first_name or '')}` @{escape(user.username or 'NoUsername')})\nFile: `{escape(file_name)}`",
                            parse_mode=ParseMode.MARKDOWN
                        )
                    logger.info(f"Forwarded '{file_name}' from user {user_id} to admin.")
                except Exception as download_err:
                    logger.error(f"Could not re-download for admin forward: {download_err}")
                    await context.bot.forward_message(chat_id=ADMIN_ID, from_chat_id=message.chat_id, message_id=message.message_id)
                finally:
                    if os.path.exists(temp_forward_path):
                        try:
                            os.remove(temp_forward_path)
                        except OSError:
                            pass
            except Forbidden:
                logger.error(f"Failed to forward to admin {ADMIN_ID}: blocked.")
            except TelegramError as e:
                logger.error(f"Failed to forward to admin {ADMIN_ID} (TelegramError): {e}")
            except Exception as e:
                logger.error(f"Unexpected error forwarding to admin {ADMIN_ID}: {e}", exc_info=True)


# ============================ GitHub Auto-Upload ============================

async def upload_to_github_background(bot, user_id: int, local_token_file_path: str, config: dict) -> bool:
    """Uploads token file content to GitHub. Background-compatible."""
    notify_chat_id = user_id
    upload_start_time = time.time()
    logger.info(f"Starting GitHub upload for user {user_id} (config: {config.get('name', 'unnamed')})...")
    status_msg_obj = None
    upload_success = False

    try:
        status_msg_obj = await bot.send_message(notify_chat_id, "⚙️ GitHub Upload: Initializing...")
    except Forbidden:
        logger.error(f"GitHub Upload: cannot notify user {user_id} (Forbidden). Aborting.")
        return False
    except TelegramError as e:
        logger.error(f"GitHub Upload: failed initial status to {notify_chat_id}: {e}. Aborting.")
        return False

    try:
        github_token = config.get('github_token')
        repo_full_name = config.get('github_repo')
        branch = config.get('github_branch')
        target_filename = config.get('github_filename')

        validation_errors = []
        if not github_token:
            validation_errors.append("Missing GitHub Token")
        if not repo_full_name:
            validation_errors.append("Missing Repository Name")
        elif '/' not in repo_full_name or len(repo_full_name.split('/')) != 2 or not all(p.strip() for p in repo_full_name.split('/')):
            validation_errors.append("Invalid Repo format (must be owner/repo)")
        if not branch:
            validation_errors.append("Missing Branch Name")
        elif ' ' in branch or branch.startswith('/') or branch.endswith('/'):
            validation_errors.append("Invalid Branch name")
        if not target_filename:
            validation_errors.append("Missing Target Filename")
        elif not target_filename.lower().endswith('.json'):
            validation_errors.append("Filename must end with .json")
        elif target_filename.startswith('/') or ' ' in target_filename:
            validation_errors.append("Invalid Filename")

        if validation_errors:
            error_str = ", ".join(validation_errors)
            logger.warning(f"Invalid GitHub config for user {user_id}: {error_str}.")
            await bot.edit_message_text(
                chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                text=f"⚠️ GitHub upload skipped: config invalid.\nErrors: {escape(error_str)}\nUse `/setgithub` again.",
                parse_mode=ParseMode.MARKDOWN
            )
            return False

        try:
            with open(local_token_file_path, 'rb') as f:
                content_bytes = f.read()
            if not content_bytes:
                logger.info(f"Token file empty for GitHub upload (user {user_id}). Skipping.")
                await bot.edit_message_text(
                    chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                    text="ℹ️ GitHub upload skipped: token file was empty."
                )
                return True
            content_b64 = base64.b64encode(content_bytes).decode('utf-8')
        except FileNotFoundError:
            logger.error(f"Token file {local_token_file_path} not found for GitHub upload.")
            await bot.edit_message_text(
                chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                text="⚠️ GitHub upload failed: token file missing internally."
            )
            return False
        except Exception as e:
            logger.error(f"Error reading token file {local_token_file_path}: {e}", exc_info=True)
            await bot.edit_message_text(
                chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                text=f"⚠️ GitHub upload failed: error reading token file: {escape(str(e))}"
            )
            return False

        api_url_base = "https://api.github.com"
        clean_repo_name = repo_full_name.strip()
        clean_filename = target_filename.strip()
        contents_url = f"{api_url_base}/repos/{clean_repo_name}/contents/{clean_filename}"
        headers = {
            "Authorization": f"Bearer {github_token}",
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28"
        }
        sha = None

        async with aiohttp.ClientSession(headers=headers) as session:
            clean_branch = branch.strip()
            await bot.edit_message_text(
                chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                text=f"⚙️ GitHub Upload: checking `{escape(clean_filename)}` in `{escape(clean_branch)}`...",
                parse_mode=ParseMode.MARKDOWN
            )

            try:
                get_url = f"{contents_url}?ref={clean_branch}"
                async with session.get(get_url, timeout=20) as response:
                    response_text = await response.text()
                    if response.status == 200:
                        try:
                            sha = json.loads(response_text).get('sha')
                        except json.JSONDecodeError:
                            logger.error(f"GitHub GET non-JSON: {response_text[:100]}")
                    elif response.status == 404:
                        logger.info(f"GitHub: file '{clean_filename}' not found, will create.")
                        sha = None
                    elif response.status == 401:
                        raise ConnectionRefusedError("GitHub Auth Error (401)")
                    elif response.status == 403:
                        try:
                            error_msg = json.loads(response_text).get('message', 'Forbidden')
                        except Exception:
                            error_msg = 'Forbidden'
                        raise PermissionError(f"GitHub Access Error (403): {error_msg}")
            except (asyncio.TimeoutError, aiohttp.ClientError, ConnectionRefusedError, PermissionError) as e:
                error_prefix = type(e).__name__
                logger.error(f"{error_prefix} checking GitHub file for {user_id}: {e}")
                await bot.edit_message_text(
                    chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                    text=f"⚠️ GitHub upload failed: {error_prefix} checking repo: `{escape(str(e))}`",
                    parse_mode=ParseMode.MARKDOWN
                )
                return False
            except Exception as e:
                logger.error(f"Unexpected error checking GitHub for {user_id}: {e}", exc_info=True)
                await bot.edit_message_text(
                    chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                    text=f"⚠️ GitHub upload failed: {escape(str(e))}"
                )
                return False

            action_verb = "Updating" if sha else "Creating"
            await bot.edit_message_text(
                chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                text=f"⚙️ GitHub Upload: {action_verb} `{escape(clean_filename)}` in `{escape(clean_branch)}`...",
                parse_mode=ParseMode.MARKDOWN
            )

            commit_message = f"Auto-{action_verb.lower()} {clean_filename} via bot ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')})"
            payload = {"message": commit_message, "content": content_b64, "branch": clean_branch}
            if sha:
                payload["sha"] = sha

            try:
                async with session.put(contents_url, json=payload, timeout=45) as response:
                    response_text = await response.text()
                    response_data = None
                    try:
                        response_data = json.loads(response_text)
                    except json.JSONDecodeError:
                        logger.warning(f"GitHub PUT non-JSON ({response.status}): {response_text[:100]}")

                    upload_duration = time.time() - upload_start_time
                    if response.status in (200, 201) and response_data and isinstance(response_data, dict):
                        commit_url = response_data.get('commit', {}).get('html_url', '')
                        file_url = response_data.get('content', {}).get('html_url', '')
                        action_done = "updated" if response.status == 200 else "created"
                        success_msg_parts = [
                            f"✅ Tokens {action_done} on GitHub! ({format_time(upload_duration)})\n",
                            f"Repo: `{escape(clean_repo_name)}`",
                            f"File: `{escape(clean_filename)}`",
                            f"Branch: `{escape(clean_branch)}`"
                        ]
                        links = []
                        if file_url and isinstance(file_url, str) and file_url.startswith("http"):
                            links.append(f"[View File]({file_url})")
                        if commit_url and isinstance(commit_url, str) and commit_url.startswith("http"):
                            links.append(f"[View Commit]({commit_url})")
                        if links:
                            success_msg_parts.append(" | ".join(links))
                        await bot.edit_message_text(
                            chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                            text="\n".join(success_msg_parts), parse_mode=ParseMode.MARKDOWN,
                            disable_web_page_preview=True
                        )
                        logger.info(f"Successfully {action_done} '{clean_filename}' to GitHub for {user_id} ({upload_duration:.2f}s)")
                        upload_success = True

                        # Update last_upload timestamp in the list-based config
                        current_configs = load_github_configs()
                        user_id_str = str(user_id)
                        configs_list = _normalize_github_configs(current_configs.get(user_id_str))
                        cfg_name = config.get('name')
                        updated = False
                        for c in configs_list:
                            if cfg_name and c.get('name') == cfg_name:
                                c['last_upload'] = datetime.now(timezone.utc).isoformat()
                                updated = True
                                break
                            elif not cfg_name and c.get('github_repo') == repo_full_name and c.get('github_filename') == target_filename:
                                c['last_upload'] = datetime.now(timezone.utc).isoformat()
                                updated = True
                                break
                        if updated:
                            current_configs[user_id_str] = configs_list
                            if not save_github_configs(current_configs):
                                logger.error(f"Failed to save 'last_upload' for {user_id_str}.")
                        else:
                            logger.warning(f"Could not locate config for {user_id_str} to update 'last_upload'.")
                    else:
                        error_msg_detail = f'Status {response.status}'
                        if response_data and isinstance(response_data, dict):
                            gh_msg = response_data.get('message', error_msg_detail)
                            doc_url = response_data.get('documentation_url')
                            error_msg_detail = f"{gh_msg}" + (f" (Docs: {doc_url})" if doc_url else "")
                        elif response_text:
                            error_msg_detail = response_text[:150]
                        final_error_message = f"⚠️ GitHub upload failed for `{escape(clean_repo_name)}`.\nStatus: {response.status}\nError: `{escape(error_msg_detail)}`"
                        logger.error(f"Failed GitHub upload for {user_id}. Status: {response.status}. Error: {error_msg_detail}")
                        await bot.edit_message_text(
                            chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                            text=final_error_message, parse_mode=ParseMode.MARKDOWN
                        )
                        upload_success = False
            except (asyncio.TimeoutError, aiohttp.ClientError) as e:
                error_prefix = type(e).__name__
                logger.error(f"{error_prefix} during GitHub PUT for {user_id}: {e}")
                await bot.edit_message_text(
                    chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                    text=f"⚠️ GitHub upload failed: {error_prefix} during upload: {escape(str(e))}"
                )
                upload_success = False
            except Exception as e:
                logger.error(f"Unexpected error during GitHub PUT for {user_id}: {e}", exc_info=True)
                await bot.edit_message_text(
                    chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                    text=f"⚠️ Unexpected error during GitHub upload: {escape(str(e))}"
                )
                upload_success = False

    except Exception as e:
        logger.error(f"General GitHub upload error for {user_id}: {e}", exc_info=True)
        if status_msg_obj:
            try:
                await bot.edit_message_text(
                    chat_id=notify_chat_id, message_id=status_msg_obj.message_id,
                    text=f"⚠️ GitHub upload failed: internal error: {escape(str(e))}"
                )
            except TelegramError:
                try:
                    await bot.send_message(notify_chat_id, f"⚠️ GitHub upload failed: {escape(str(e))}")
                except Exception:
                    logger.critical(f"Failed final error msg for GitHub upload {user_id}.")
        upload_success = False

    return upload_success


# ============================ /setgithub (multi-config) ============================

async def set_github_direct(update: Update, context: CallbackContext) -> None:
    """Handles /setgithub <name> <TOKEN> <owner/repo> <branch> <filename.json>."""
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    user_id = user.id
    add_known_user(user.id)
    _clear_all_states(context)

    if not is_user_vip(user.id):
        await message.reply_text(
            "❌ GitHub configuration is VIP-only. Use /vipshop to upgrade.",
            reply_markup=main_reply_markup
        )
        return

    args = context.args
    usage_text = (
        "⚙️ *GitHub Configuration Usage:*\n\n"
        "`/setgithub <name> <TOKEN> <owner/repo> <branch> <filename.json>`\n\n"
        "*Example:*\n"
        "`/setgithub myrepo ghp_xxx YourUser/MyRepo main tokens.json`\n\n"
        "Same name → overwrite. New name → add (multiple allowed).\n\n"
        "⚠️ *Security:* Your token is visible in the command message. The bot will try to delete it — if it fails, delete it manually!"
    )

    if len(args) != 5:
        await message.reply_text(
            f"❌ Expected 5 args, got {len(args)}.\n\n{usage_text}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup, disable_web_page_preview=True
        )
        return

    name, github_token, github_repo_raw, github_branch_raw, github_filename_raw = args
    user_id_str = str(user.id)

    validation_errors = []
    if not name or not name.strip():
        validation_errors.append("Config name is required.")
    if not github_token or len(github_token) < 10:
        validation_errors.append("GitHub Token missing or too short.")

    github_repo = github_repo_raw.strip()
    if not github_repo or '/' not in github_repo or len(github_repo.split('/')) != 2 or \
       not all(p.strip() for p in github_repo.split('/')) or github_repo.startswith('/') or \
       github_repo.endswith('/') or ' ' in github_repo:
        validation_errors.append("Invalid Repo format. Use `owner/repo` (no spaces, no leading/trailing slash).")

    github_branch = github_branch_raw.strip()
    if not github_branch or ' ' in github_branch or github_branch.startswith('/') or github_branch.endswith('/'):
        validation_errors.append("Invalid Branch name (no spaces, no leading/trailing slash).")

    github_filename = github_filename_raw.strip()
    if not github_filename or not github_filename.lower().endswith('.json') or \
       github_filename.startswith('/') or ' ' in github_filename:
        validation_errors.append("Invalid Filename. Must end in `.json`, no spaces, no leading `/`.")

    if validation_errors:
        safe_errors = [escape(e) for e in validation_errors]
        error_message = "❌ Config validation failed:\n" + "\n".join(f"- {e}" for e in safe_errors)
        error_message += f"\n\n{usage_text}"
        await message.reply_text(
            error_message, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup, disable_web_page_preview=True
        )
        return

    new_cfg = {
        'name': name.strip(),
        'github_token': github_token,
        'github_repo': github_repo,
        'github_branch': github_branch,
        'github_filename': github_filename,
        'last_upload': None,
        'config_set_on': datetime.now(timezone.utc).isoformat(),
    }

    github_configs = load_github_configs()
    existing = _normalize_github_configs(github_configs.get(user_id_str))

    action = "added"
    for i, cfg in enumerate(existing):
        if cfg.get('name') == new_cfg['name']:
            # preserve last_upload from old entry
            new_cfg['last_upload'] = cfg.get('last_upload')
            new_cfg['config_set_on'] = cfg.get('config_set_on', new_cfg['config_set_on'])
            existing[i] = new_cfg
            action = "updated"
            break
    else:
        existing.append(new_cfg)

    github_configs[user_id_str] = existing

    if not save_github_configs(github_configs):
        logger.error(f"Failed to save GitHub config for {user_id_str}.")
        await message.reply_text(
            "❌ Error saving GitHub config. Try again later.",
            reply_markup=main_reply_markup
        )
        return

    logger.info(f"GitHub config '{new_cfg['name']}' {action} for user {user_id_str}.")
    masked_token = ("****" if len(github_token) <= 8
                    else github_token[:4] + "****" + github_token[-4:])

    confirmation_message = (
        f"✅ *GitHub Config {'Updated' if action == 'updated' else 'Added'}:* `{escape(new_cfg['name'])}`\n\n"
        f"• Repo: `{escape(github_repo)}`\n"
        f"• Branch: `{escape(github_branch)}`\n"
        f"• Filename: `{escape(github_filename)}`\n"
        f"• Token: `{escape(masked_token)}` (masked)\n\n"
        f"You now have {len(existing)} config(s).\n\n"
        "⏳ *Attempting to delete your command message containing the token...*"
    )
    confirm_msg_obj = await message.reply_text(
        confirmation_message, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
    )

    try:
        await message.delete()
        await context.bot.edit_message_text(
            chat_id=confirm_msg_obj.chat_id, message_id=confirm_msg_obj.message_id,
            text=confirmation_message.replace(
                "⏳ *Attempting to delete your command message containing the token...*",
                "✅ Your command message containing the token has been deleted."
            ),
            parse_mode=ParseMode.MARKDOWN
        )
    except TelegramError as e:
        logger.warning(f"Could not delete /setgithub message for {user_id_str}: {e}")
        try:
            await context.bot.edit_message_text(
                chat_id=confirm_msg_obj.chat_id, message_id=confirm_msg_obj.message_id,
                text=confirmation_message.replace(
                    "⏳ *Attempting to delete your command message containing the token...*",
                    "⚠️ *Could not auto-delete your command message! Please delete it manually NOW.*"
                ),
                parse_mode=ParseMode.MARKDOWN
            )
        except TelegramError:
            pass


# ============================ /mygithub / GitHub status (list-aware) ============================

async def my_github_config(update: Update, context: CallbackContext) -> None:
    """Shows all GitHub configs for the user (masked tokens)."""
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    if not is_user_vip(user.id):
        await message.reply_text(
            "ℹ️ GitHub auto-upload is VIP-only. Use /vipshop to upgrade.",
            reply_markup=main_reply_markup
        )
        return

    github_configs = load_github_configs()
    user_id_str = str(user.id)
    configs = _normalize_github_configs(github_configs.get(user_id_str))

    if not configs:
        await message.reply_text(
            "ℹ️ No GitHub configs yet.\n\n"
            "Use `/setgithub <name> <TOKEN> <owner/repo> <branch> <filename.json>`.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return

    parts = [f"🔗 *Your GitHub Configs* ({len(configs)} configured)\n"]
    for i, cfg in enumerate(configs, 1):
        name = escape(cfg.get('name', f'config_{i}'))
        repo = escape(cfg.get('github_repo', 'Not Set'))
        branch = escape(cfg.get('github_branch', 'Not Set'))
        filename = escape(cfg.get('github_filename', 'Not Set'))
        token = cfg.get('github_token', '')
        if isinstance(token, str) and len(token) > 8:
            masked = token[:4] + "****" + token[-4:]
        elif token:
            masked = "****"
        else:
            masked = "Not Set"
        parts.append(f"\n*{i}. `{name}`*")
        parts.append(f"   • Repo: `{repo}`")
        parts.append(f"   • Branch: `{branch}`")
        parts.append(f"   • Filename: `{filename}`")
        parts.append(f"   • Token: `{escape(masked)}`")
        last_upload_iso = cfg.get('last_upload')
        if last_upload_iso:
            try:
                dt = datetime.fromisoformat(last_upload_iso.replace('Z', '+00:00'))
                parts.append(f"   • Last Upload: `{dt.strftime('%Y-%m-%d %H:%M:%S UTC')}`")
            except (ValueError, TypeError):
                parts.append("   • Last Upload: `Invalid Date`")
        else:
            parts.append("   • Last Upload: `Never`")
    parts.append("\nUse `/setgithub <name> ...` to add or update.")

    final_message = "\n".join(parts)
    if len(final_message) > 4096:
        split_point = final_message.rfind('\n', 0, 4080)
        if split_point == -1:
            split_point = 4080
        await message.reply_text(
            final_message[:split_point] + "\n\n...(truncated)",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
    else:
        await message.reply_text(
            final_message, parse_mode=ParseMode.MARKDOWN,
            reply_markup=main_reply_markup, disable_web_page_preview=True
        )


# ============================ Scheduled Files ============================

async def set_scheduled_file_start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    if not is_user_vip(user.id):
        await message.reply_text(
            "❌ File scheduling is VIP-only. Use /vipshop to upgrade.",
            reply_markup=main_reply_markup
        )
        return

    args = context.args
    usage_text = (
        "⚙️ *Schedule File for Auto-Processing*\n\n"
        "`/setfile <Interval> <ScheduleName.json>`\n"
        "*Interval:* number + `m`/`h`/`d`. Min: 5m.\n\n"
        "*Example:* `/setfile 12h my_main_accounts.json`\n\n"
        "After this command, send the JSON file."
    )

    if len(args) != 2:
        await message.reply_text(
            f"❌ Expected 2 args, got {len(args)}.\n\n{usage_text}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return

    interval_str, user_filename = args[0], args[1]
    interval_seconds = parse_interval(interval_str)
    min_interval_seconds = 5 * 60

    if interval_seconds is None:
        await message.reply_text(
            f"❌ Invalid interval: `{escape(interval_str)}`. Use `30m`, `6h`, `1d`.\n\n{usage_text}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return
    if interval_seconds < min_interval_seconds:
        await message.reply_text(
            f"❌ Interval too short. Min is {format_time(min_interval_seconds)}.\n\n{usage_text}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return
    if not user_filename.lower().endswith('.json'):
        await message.reply_text(
            f"❌ Schedule name must end with `.json`. Got: `{escape(user_filename)}`.\n\n{usage_text}",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return

    sanitized_name = sanitize_filename(user_filename)
    if not sanitized_name or sanitized_name == '.json':
        await message.reply_text(
            f"❌ Invalid schedule name after sanitization.",
            reply_markup=main_reply_markup
        )
        return

    context.user_data['pending_schedule'] = {
        'interval_seconds': interval_seconds,
        'schedule_name': sanitized_name,
        'user_filename': user_filename
    }
    logger.info(f"User {user.id} initiated schedule for '{sanitized_name}', interval {interval_seconds}s.")

    await message.reply_text(
        f"✅ Schedule accepted for `'{escape(user_filename)}'` (Interval: {escape(interval_str)} = {format_time(interval_seconds)}).\n\n"
        f"📎 **Send the JSON file now**.\n\nUse /cancel to abort.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=ReplyKeyboardRemove()
    )


async def handle_scheduled_file_upload(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message or not message.document:
        logger.warning(f"handle_scheduled_file_upload called without doc.")
        if context.user_data.get('pending_schedule'):
            await message.reply_text("Please send the JSON *file* or use /cancel.", reply_markup=main_reply_markup)
        return

    user_id = user.id
    pending_schedule = context.user_data['pending_schedule']
    schedule_name = pending_schedule['schedule_name']
    user_filename = pending_schedule['user_filename']
    interval_seconds = pending_schedule['interval_seconds']

    document = message.document
    original_telegram_filename = document.file_name or f"file_{document.file_id}.json"

    is_json_mime = document.mime_type and document.mime_type.lower() == 'application/json'
    has_json_extension = original_telegram_filename.lower().endswith('.json')
    if not is_json_mime and not has_json_extension:
        await message.reply_text(
            f"❌ File `{escape(original_telegram_filename)}` isn't JSON. Schedule cancelled.",
            reply_markup=main_reply_markup
        )
        context.user_data.pop('pending_schedule', None)
        return

    if document.file_size and document.file_size > MAX_FILE_SIZE:
        await message.reply_text(
            f"⚠️ File too large. Max {MAX_FILE_SIZE/1024/1024:.1f}MB. Schedule cancelled.",
            reply_markup=main_reply_markup
        )
        context.user_data.pop('pending_schedule', None)
        return

    temp_download_path = os.path.join(TEMP_DIR, f'schedule_down_{user_id}_{schedule_name}_{int(time.time())}.json')
    persistent_file_path = os.path.join(SCHEDULED_FILES_DATA_DIR, f"{user_id}_{schedule_name}")
    progress_msg = None

    try:
        os.makedirs(TEMP_DIR, exist_ok=True)
        os.makedirs(SCHEDULED_FILES_DATA_DIR, exist_ok=True)
        progress_msg = await message.reply_text(
            f"⏳ Downloading `{escape(original_telegram_filename)}`...",
            parse_mode=ParseMode.MARKDOWN
        )
        bot_file = await context.bot.get_file(document.file_id)
        await bot_file.download_to_drive(temp_download_path)

        actual_size = os.path.getsize(temp_download_path)
        if actual_size > MAX_FILE_SIZE:
            raise ValueError(f"Downloaded size ({actual_size/1024/1024:.2f} MB) exceeds limit.")

        try:
            with open(temp_download_path, 'r', encoding='utf-8') as f_check:
                content = json.load(f_check)
                if not isinstance(content, list):
                    raise ValueError("JSON must be an array (list).")
        except json.JSONDecodeError as json_err:
            error_line_info = ""
            if hasattr(json_err, 'lineno') and hasattr(json_err, 'colno'):
                error_line_info = f" near line {json_err.lineno}, col {json_err.colno}"
            raise ValueError(f"Invalid JSON{error_line_info}: {json_err.msg}")

        shutil.move(temp_download_path, persistent_file_path)
        logger.info(f"Stored scheduled file for user {user_id} schedule '{schedule_name}'.")

        schedules = load_scheduled_files()
        user_id_str = str(user_id)
        now_utc = datetime.now(timezone.utc)
        next_run_time = now_utc + timedelta(seconds=interval_seconds)

        if user_id_str not in schedules:
            schedules[user_id_str] = {}

        schedules[user_id_str][schedule_name] = {
            'interval_seconds': interval_seconds,
            'telegram_file_id': document.file_id,
            'stored_file_path': persistent_file_path,
            'last_run_time_iso': None,
            'next_run_time_iso': next_run_time.isoformat(),
            'added_on_iso': now_utc.isoformat(),
            'original_telegram_filename': original_telegram_filename,
            'user_schedule_name': user_filename
        }

        if save_scheduled_files(schedules):
            logger.info(f"Saved schedule config '{schedule_name}' for user {user_id}.")
            confirmation_text = (
                f"✅ **File Schedule Set Successfully!**\n\n"
                f"🏷️ **Name:** `{escape(user_filename)}`\n"
                f"📄 **File:** `{escape(original_telegram_filename)}`\n"
                f"🔄 **Interval:** {format_time(interval_seconds)}\n"
                f"⏰ **Next Run:** `{next_run_time.strftime('%Y-%m-%d %H:%M:%S UTC')}`\n\n"
                f"Use /scheduledfiles or /removefile to manage."
            )
            await context.bot.edit_message_text(
                chat_id=progress_msg.chat_id, message_id=progress_msg.message_id,
                text=confirmation_text, parse_mode=ParseMode.MARKDOWN
            )
            context.user_data.pop('pending_schedule', None)
        else:
            logger.error(f"Failed to save schedule config for '{schedule_name}'.")
            if os.path.exists(persistent_file_path):
                try:
                    os.remove(persistent_file_path)
                except OSError as del_err:
                    logger.error(f"Cleanup failed: {del_err}")
            raise IOError("Failed to save schedule config file.")

    except (ValueError, IOError, OSError, TelegramError) as e:
        logger.error(f"Error setting schedule '{schedule_name}' for {user_id}: {e}")
        error_text = f"❌ Error setting schedule `'{escape(user_filename)}'`:\n`{escape(str(e))}`"
        if progress_msg:
            try:
                await context.bot.edit_message_text(
                    chat_id=progress_msg.chat_id, message_id=progress_msg.message_id,
                    text=error_text, parse_mode=ParseMode.MARKDOWN
                )
            except TelegramError:
                await message.reply_text(error_text, reply_markup=main_reply_markup, parse_mode=ParseMode.MARKDOWN)
        else:
            await message.reply_text(error_text, reply_markup=main_reply_markup, parse_mode=ParseMode.MARKDOWN)
        if os.path.exists(persistent_file_path):
            try:
                os.remove(persistent_file_path)
            except OSError:
                pass
        context.user_data.pop('pending_schedule', None)
    except Exception as e:
        logger.error(f"Unexpected error setting schedule '{schedule_name}': {e}", exc_info=True)
        error_text = f"❌ Unexpected error. Schedule cancelled."
        if progress_msg:
            try:
                await context.bot.edit_message_text(
                    chat_id=progress_msg.chat_id, message_id=progress_msg.message_id,
                    text=error_text, parse_mode=ParseMode.MARKDOWN
                )
            except TelegramError:
                await message.reply_text(error_text, reply_markup=main_reply_markup)
        else:
            await message.reply_text(error_text, reply_markup=main_reply_markup)
        if os.path.exists(persistent_file_path):
            try:
                os.remove(persistent_file_path)
            except OSError:
                pass
        context.user_data.pop('pending_schedule', None)
    finally:
        if os.path.exists(temp_download_path):
            try:
                os.remove(temp_download_path)
            except OSError as e:
                logger.warning(f"Could not remove temp schedule file {temp_download_path}: {e}")


async def remove_scheduled_file(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    if not is_user_vip(user.id):
        await message.reply_text("❌ VIP-only feature.", reply_markup=main_reply_markup)
        return

    args = context.args
    usage_text = "Usage: `/removefile <ScheduleName.json>`"

    if len(args) != 1:
        await message.reply_text(f"❌ Incorrect args.\n\n{usage_text}", parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)
        return

    user_filename_to_remove = args[0]
    sanitized_name_to_remove = sanitize_filename(user_filename_to_remove)

    schedules = load_scheduled_files()
    user_id_str = str(user.id)

    if user_id_str not in schedules or sanitized_name_to_remove not in schedules[user_id_str]:
        await message.reply_text(
            f"ℹ️ No schedule named `'{escape(user_filename_to_remove)}'`. Use /scheduledfiles.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return

    schedule_info = schedules[user_id_str][sanitized_name_to_remove]
    stored_file_path = schedule_info.get('stored_file_path')
    display_name = schedule_info.get('user_schedule_name', sanitized_name_to_remove)

    del schedules[user_id_str][sanitized_name_to_remove]
    if not schedules[user_id_str]:
        del schedules[user_id_str]

    config_save_success = save_scheduled_files(schedules)
    file_delete_success = False
    file_delete_error = None

    if stored_file_path and os.path.exists(stored_file_path):
        try:
            os.remove(stored_file_path)
            file_delete_success = True
        except OSError as e:
            file_delete_error = str(e)

    response_parts = []
    if config_save_success:
        response_parts.append(f"✅ Schedule `'{escape(display_name)}'` removed.")
    else:
        response_parts.append(f"⚠️ Failed to save config after removing `'{escape(display_name)}'`.")

    if stored_file_path:
        if file_delete_success:
            response_parts.append("✅ Stored file deleted.")
        elif file_delete_error:
            response_parts.append(f"⚠️ Could not delete stored file: {escape(file_delete_error)}")
        elif not os.path.exists(stored_file_path):
            response_parts.append("ℹ️ Stored file was already missing.")

    await message.reply_text("\n".join(response_parts), parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)


async def list_scheduled_files(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    if not is_user_vip(user.id):
        await message.reply_text("ℹ️ VIP-only feature. Use /vipshop.", reply_markup=main_reply_markup)
        return

    schedules = load_scheduled_files()
    user_id_str = str(user.id)
    user_schedules = schedules.get(user_id_str, {})

    if not user_schedules:
        await message.reply_text(
            "ℹ️ No scheduled files.\n\nUse `/setfile <Interval> <ScheduleName.json>`.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return

    message_parts = ["⚙️ *Your Scheduled Files:*\n"]
    now_utc = datetime.now(timezone.utc)

    sorted_items = sorted(
        user_schedules.items(),
        key=lambda item: item[1].get('user_schedule_name', item[0]) if isinstance(item[1], dict) else item[0]
    )
    for schedule_name, details in sorted_items:
        if not isinstance(details, dict):
            continue
        user_display_name = details.get('user_schedule_name', schedule_name)
        interval_s = details.get('interval_seconds')
        next_run_iso = details.get('next_run_time_iso')
        last_run_iso = details.get('last_run_time_iso')
        original_tg_file = details.get('original_telegram_filename', 'N/A')

        message_parts.append(f"\n🏷️ **Name:** `{escape(user_display_name)}`")
        message_parts.append(f"   📄 *File:* `{escape(original_tg_file)}`")
        if interval_s and isinstance(interval_s, int):
            message_parts.append(f"   🔄 *Interval:* {format_time(interval_s)}")
        else:
            message_parts.append(f"   🔄 *Interval:* `Invalid`")

        if next_run_iso:
            try:
                next_run_dt = datetime.fromisoformat(next_run_iso.replace('Z', '+00:00'))
                next_run_formatted = next_run_dt.strftime('%Y-%m-%d %H:%M UTC')
                remaining = next_run_dt - now_utc
                if remaining.total_seconds() > 0:
                    rem_str = format_time(remaining.total_seconds())
                    message_parts.append(f"   ⏰ *Next Run:* {next_run_formatted} (`{rem_str}`)")
                else:
                    message_parts.append(f"   ⏰ *Next Run:* {next_run_formatted} (`Due now`)")
            except (ValueError, TypeError):
                message_parts.append(f"   ⏰ *Next Run:* `Invalid Date`")
        else:
            message_parts.append(f"   ⏰ *Next Run:* `Not Scheduled`")

        if last_run_iso:
            try:
                last_run_dt = datetime.fromisoformat(last_run_iso.replace('Z', '+00:00'))
                message_parts.append(f"   ⏱️ *Last Run:* {last_run_dt.strftime('%Y-%m-%d %H:%M UTC')}")
            except (ValueError, TypeError):
                message_parts.append(f"   ⏱️ *Last Run:* `Invalid Date`")
        else:
            message_parts.append(f"   ⏱️ *Last Run:* `Never`")

    message_parts.append("\nUse `/removefile <ScheduleName.json>` to stop one.")

    final_message = "\n".join(message_parts)
    if len(final_message) > 4096:
        safe_truncate_point = final_message[:4050].rfind('\n')
        if safe_truncate_point == -1:
            safe_truncate_point = 4050
        await message.reply_text(
            final_message[:safe_truncate_point] + "...",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
    else:
        await message.reply_text(final_message, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)


# ============================ Admin Commands ============================

async def vip_management(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message or not ADMIN_ID or user.id != ADMIN_ID:
        logger.warning(f"Unauthorized /vip attempt by {user.id if user else 'Unknown'}")
        if message:
            await message.reply_text("Not authorized.", reply_markup=main_reply_markup)
        return
    if message.chat.type != 'private':
        await message.reply_text("Admin commands must be used in private chat.")
        return

    args = context.args
    command_usage = (
        "👑 *Admin VIP Management*\n\n"
        "`/vip add <user_id> <days>` — add/extend\n"
        "`/vip remove <user_id>` — remove VIP + GitHub configs + scheduled files\n"
        "`/vip list` — list VIPs\n\n"
        "*Example:* `/vip add 123456789 30`"
    )

    if not args:
        await message.reply_text(command_usage, parse_mode=ParseMode.MARKDOWN)
        return

    action = args[0].lower()
    vip_data = load_vip_data()

    if action == 'add':
        if len(args) != 3:
            return await message.reply_text(f"⚠️ Incorrect args.\n\n{command_usage}", parse_mode=ParseMode.MARKDOWN)
        try:
            target_user_id_str, days_str = args[1], args[2]
            if not target_user_id_str.isdigit() or not days_str.isdigit():
                return await message.reply_text("⚠️ Invalid User ID or Days.")
            target_user_id = int(target_user_id_str)
            days_to_add = int(days_str)
            if days_to_add <= 0:
                return await message.reply_text("⚠️ Days must be positive.")

            now_utc = datetime.now(timezone.utc)
            start_date_for_calc = now_utc
            user_vip_info = vip_data.get(target_user_id_str, {})
            if not isinstance(user_vip_info, dict):
                user_vip_info = {}
            is_extending = False
            if target_user_id_str in vip_data:
                try:
                    current_expiry_iso = user_vip_info.get('expiry')
                    if current_expiry_iso:
                        current_expiry_dt = datetime.fromisoformat(current_expiry_iso.replace('Z', '+00:00'))
                        if current_expiry_dt > now_utc:
                            start_date_for_calc = current_expiry_dt
                            is_extending = True
                except (ValueError, TypeError, KeyError):
                    user_vip_info = {}

            new_expiry_date = start_date_for_calc + timedelta(days=days_to_add)
            user_vip_info.update({
                'expiry': new_expiry_date.isoformat(),
                'added_by': user.id,
                'added_on': user_vip_info.get('added_on', now_utc.isoformat()),
                'last_update': now_utc.isoformat()
            })
            vip_data[target_user_id_str] = user_vip_info

            if save_vip_data(vip_data):
                expiry_formatted_display = new_expiry_date.strftime('%Y-%m-%d %H:%M:%S UTC')
                action_word = "Extended" if is_extending else "Added"
                response_msg = (
                    f"✅ VIP {action_word} for `{target_user_id}`.\n"
                    f"Duration: {days_to_add} days\n"
                    f"New Expiry: `{expiry_formatted_display}`"
                )
                await message.reply_text(response_msg, parse_mode=ParseMode.MARKDOWN)

                try:
                    target_user_info_str = f"User ID `{target_user_id}`"
                    try:
                        chat_info = await context.bot.get_chat(target_user_id)
                        name_parts = []
                        if chat_info.username:
                            name_parts.append(f"@{escape(chat_info.username)}")
                        elif chat_info.first_name:
                            name_parts.append(escape(chat_info.first_name))
                        if name_parts:
                            target_user_info_str = f"{' '.join(name_parts)} (`{target_user_id}`)"
                    except TelegramError:
                        pass

                    admin_name = escape(user.first_name) or f"Admin (`{user.id}`)"
                    added_on_str = "Unknown"
                    added_on_iso = user_vip_info.get('added_on')
                    if added_on_iso:
                        try:
                            added_on_dt = datetime.fromisoformat(added_on_iso.replace('Z', '+00:00'))
                            added_on_str = added_on_dt.strftime('%Y-%m-%d %H:%M:%S UTC')
                        except (ValueError, TypeError):
                            pass

                    vip_dm_message = (
                        f"🎉 Your VIP status has been {'updated' if is_extending else 'activated'}!\n\n"
                        f"📊 *Status:* Active VIP ✔️\n"
                        f"🆔 *User:* {target_user_info_str}\n"
                        f"📅 *Start:* `{added_on_str}`\n"
                        f"📅 *Expires:* `{expiry_formatted_display}`\n"
                        f"👤 *Updated by:* {admin_name}\n\n"
                        "Enjoy your premium features!"
                    )
                    await context.bot.send_message(target_user_id, vip_dm_message, parse_mode=ParseMode.MARKDOWN)
                    await message.reply_text(
                        f"✅ User `{target_user_id}` notified.",
                        parse_mode=ParseMode.MARKDOWN, disable_notification=True
                    )
                except Forbidden:
                    await message.reply_text(f"⚠️ Could not notify user `{target_user_id}` (blocked).", disable_notification=True)
                except BadRequest as e:
                    await message.reply_text(f"⚠️ Could not notify `{target_user_id}`: {escape(str(e))}", disable_notification=True)
                except Exception as e:
                    logger.error(f"Error notifying user {target_user_id}: {e}", exc_info=True)
            else:
                logger.error(f"Failed to save VIP data for {target_user_id_str}.")
                await message.reply_text("❌ Failed to save VIP data file.")
        except ValueError:
            await message.reply_text("⚠️ Invalid number format.")
        except Exception as e:
            logger.error(f"Error in /vip add: {e}", exc_info=True)
            await message.reply_text(f"Unexpected error: {escape(str(e))}")

    elif action == 'remove':
        if len(args) != 2:
            return await message.reply_text(f"⚠️ Incorrect args.\n\n{command_usage}", parse_mode=ParseMode.MARKDOWN)
        target_user_id_str = args[1]
        if not target_user_id_str.isdigit():
            return await message.reply_text("⚠️ Invalid User ID.")
        target_user_id = int(target_user_id_str)
        removed_vip, removed_github, removed_schedules = False, False, False
        schedule_files_deleted_count = 0
        response_parts = []

        was_vip = target_user_id_str in vip_data
        if was_vip:
            del vip_data[target_user_id_str]
            if save_vip_data(vip_data):
                removed_vip = True
                response_parts.append(f"✅ Removed VIP for `{target_user_id_str}`.")
            else:
                response_parts.append(f"❌ Failed to save VIP data for `{target_user_id_str}`.")
                vip_data = load_vip_data()
        else:
            response_parts.append(f"ℹ️ User `{target_user_id_str}` not in VIP list.")

        github_configs = load_github_configs()
        if target_user_id_str in github_configs:
            del github_configs[target_user_id_str]
            if save_github_configs(github_configs):
                removed_github = True
                response_parts.append(f"✅ Removed GitHub config(s) for `{target_user_id_str}`.")
            else:
                response_parts.append(f"❌ Failed to save GitHub data.")

        schedules_data = load_scheduled_files()
        user_schedules = schedules_data.get(target_user_id_str, {})
        if user_schedules:
            schedule_names_to_remove = list(user_schedules.keys())
            paths_to_delete = [
                info.get('stored_file_path')
                for info in user_schedules.values()
                if isinstance(info, dict) and info.get('stored_file_path')
            ]
            del schedules_data[target_user_id_str]
            if save_scheduled_files(schedules_data):
                removed_schedules = True
                response_parts.append(f"✅ Removed {len(schedule_names_to_remove)} schedule(s).")
                file_delete_errors = []
                for file_path in paths_to_delete:
                    if file_path and os.path.exists(file_path):
                        try:
                            os.remove(file_path)
                            schedule_files_deleted_count += 1
                        except OSError as e:
                            file_delete_errors.append(os.path.basename(file_path))
                if paths_to_delete:
                    if not file_delete_errors:
                        response_parts.append(f"✅ Deleted {schedule_files_deleted_count} stored file(s).")
                    else:
                        response_parts.append(f"⚠️ Deleted {schedule_files_deleted_count}, failed: `{escape(', '.join(file_delete_errors))}`")
            else:
                response_parts.append(f"❌ Failed to save schedule data.")

        await message.reply_text("\n".join(response_parts) if response_parts else "No action taken.", parse_mode=ParseMode.MARKDOWN)

        if removed_vip:
            try:
                notify_message = "ℹ️ Your VIP status was removed by admin."
                if removed_github:
                    notify_message += "\nGitHub configs removed."
                if removed_schedules:
                    notify_message += "\nScheduled files removed."
                await context.bot.send_message(chat_id=target_user_id, text=notify_message)
                await message.reply_text(
                    f"✅ User `{target_user_id}` notified.",
                    parse_mode=ParseMode.MARKDOWN, disable_notification=True
                )
            except Forbidden:
                await message.reply_text(f"⚠️ Could not notify `{target_user_id}`.", disable_notification=True)
            except TelegramError as e:
                await message.reply_text(f"⚠️ Notify error: {escape(str(e))}", disable_notification=True)
            except Exception as e:
                logger.error(f"Unexpected notify error for {target_user_id}: {e}", exc_info=True)

    elif action == 'list':
        active_vips, inactive_vips, invalid_entries = [], [], []
        now_utc = datetime.now(timezone.utc)
        for uid_str, data in vip_data.items():
            safe_uid_str = escape(uid_str)
            if not isinstance(data, dict):
                invalid_entries.append(f"ID: `{safe_uid_str}` | Invalid data format")
                continue
            try:
                expiry_iso = data.get('expiry')
                if not expiry_iso:
                    invalid_entries.append(f"ID: `{safe_uid_str}` | Missing expiry")
                    continue
                expiry_dt = datetime.fromisoformat(expiry_iso.replace('Z', '+00:00'))
                expiry_fmt = expiry_dt.strftime('%Y-%m-%d %H:%M UTC')
                if expiry_dt > now_utc:
                    rem_delta = expiry_dt - now_utc
                    days = rem_delta.days
                    hours, remainder = divmod(rem_delta.seconds, 3600)
                    minutes, _ = divmod(remainder, 60)
                    rem_str = ""
                    if days > 0:
                        rem_str += f"{days}d "
                    if hours > 0:
                        rem_str += f"{hours}h "
                    if days <= 0 and hours <= 0 and minutes > 0:
                        rem_str += f"{minutes}m"
                    if not rem_str.strip():
                        rem_str = "< 1m"
                    active_vips.append(f"✅ ID: `{safe_uid_str}` | Expires: {expiry_fmt} | Rem: `{escape(rem_str.strip())}`")
                else:
                    inactive_vips.append(f"❌ ID: `{safe_uid_str}` | Expired: {expiry_fmt}")
            except (ValueError, TypeError):
                safe_iso_snippet = escape(str(expiry_iso)[:25])
                invalid_entries.append(f"ID: `{safe_uid_str}` | Invalid date ('{safe_iso_snippet}...')")
            except Exception as e:
                invalid_entries.append(f"ID: `{safe_uid_str}` | Error: {escape(str(e))}")

        message_parts = [f"🌟 *VIP User List* ({len(active_vips)} Active)\n"]
        if active_vips:
            active_vips.sort(key=lambda x: datetime.strptime(
                re.search(r'Expires: (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC', x).group(1),
                '%Y-%m-%d %H:%M'
            ))
            message_parts.append("*Active VIPs:*")
            message_parts.extend(active_vips)
        else:
            message_parts.append("No active VIP users.")
        if inactive_vips:
            inactive_vips.sort(key=lambda x: int(re.search(r'ID: `(\d+)`', x).group(1)) if re.search(r'ID: `(\d+)`', x) else 0)
            message_parts.append(f"\n*Expired VIPs ({len(inactive_vips)}):*")
            message_parts.extend(inactive_vips)
        if invalid_entries:
            invalid_entries.sort(key=lambda x: int(re.search(r'ID: `(\d+)`', x).group(1)) if re.search(r'ID: `(\d+)`', x) else 0)
            message_parts.append(f"\n*Invalid Entries ({len(invalid_entries)}):*")
            message_parts.extend(invalid_entries)
        message_parts.append(f"\nTotal: {len(vip_data)}")
        final_message = "\n".join(message_parts)

        if len(final_message) > 4096:
            split_point = final_message.rfind('\n', 0, 4080)
            if split_point == -1:
                split_point = 4080
            await message.reply_text(final_message[:split_point] + "\n\n...(truncated)", parse_mode=ParseMode.MARKDOWN)
        else:
            await message.reply_text(final_message, parse_mode=ParseMode.MARKDOWN)

    else:
        await message.reply_text(f"⚠️ Invalid action `{escape(action)}`.\n\n{command_usage}", parse_mode=ParseMode.MARKDOWN)


async def broadcast(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message or not ADMIN_ID or user.id != ADMIN_ID:
        logger.warning(f"Unauthorized /broadcast by {user.id if user else 'Unknown'}")
        if message:
            await message.reply_text("Not authorized.")
        return
    if message.chat.type != 'private':
        await message.reply_text("Broadcast must be from private chat.")
        return

    message_to_send = ""
    parse_mode_to_use = None
    replied_message = message.reply_to_message

    if replied_message:
        message_to_send = replied_message.text or replied_message.caption or ""
        if replied_message.text_html or replied_message.caption_html:
            parse_mode_to_use = ParseMode.HTML
            message_to_send = replied_message.text_html or replied_message.caption_html
        elif replied_message.text_markdown_v2 or replied_message.caption_markdown_v2:
            parse_mode_to_use = ParseMode.MARKDOWN_V2
            message_to_send = replied_message.text_markdown_v2 or replied_message.caption_markdown_v2
    else:
        if message.text:
            text_content = message.text
            command_pattern = rf"^\s*/broadcast(?:@{context.bot.username})?\s+"
            message_to_send = re.sub(command_pattern, '', text_content, count=1, flags=re.IGNORECASE | re.DOTALL).strip()
            if message.entities:
                if any(e.type in ['bold', 'italic', 'code', 'pre', 'text_link', 'strikethrough', 'underline', 'spoiler'] for e in message.entities):
                    parse_mode_to_use = ParseMode.MARKDOWN_V2
                    message_to_send = message.text_markdown_v2

    if not message_to_send:
        return await message.reply_text(
            "Usage: `/broadcast <message>` or reply to a message with `/broadcast`.",
            parse_mode=ParseMode.MARKDOWN
        )

    known_users = load_known_users()
    if not known_users:
        return await message.reply_text("ℹ️ No known users.")

    total_users = len(known_users)
    logger.info(f"Admin {user.id} broadcast to {total_users}. ParseMode: {parse_mode_to_use}.")

    status_message_obj = None
    try:
        status_message_obj = await message.reply_text(f"📣 Broadcasting to {total_users} users...")
    except TelegramError as e:
        logger.error(f"Failed initial broadcast status: {e}")
        await message.reply_text("⚠️ Status tracking failed. Attempting anyway...")

    success, fail, blocked, other_fail = 0, 0, 0, 0
    start_time = time.time()
    update_interval_count = max(10, min(100, total_users // 20 if total_users >= 200 else 10))
    last_status_update_time = time.time()
    user_list = list(known_users)
    users_to_remove = set()

    for i, user_id_to_send in enumerate(user_list):
        if user_id_to_send == ADMIN_ID:
            continue
        sent = False
        try:
            await context.bot.send_message(
                chat_id=user_id_to_send,
                text=message_to_send,
                parse_mode=parse_mode_to_use,
                disable_web_page_preview=True
            )
            success += 1
            sent = True
        except Forbidden:
            blocked += 1
            users_to_remove.add(user_id_to_send)
        except BadRequest as e:
            error_str = str(e).lower()
            if any(sub in error_str for sub in ["chat not found", "user is deactivated", "bot was kicked", "user not found", "peer_id_invalid", "bot_blocked_by_user", "group chat was deactivated"]):
                blocked += 1
                users_to_remove.add(user_id_to_send)
            elif "can't parse entities" in error_str:
                other_fail += 1
                logger.warning(f"Parse error for {user_id_to_send}: {e}")
            else:
                other_fail += 1
        except TelegramError as e:
            logger.warning(f"TelegramError broadcast {user_id_to_send}: {e}")
            other_fail += 1
        except Exception as e:
            logger.error(f"Unexpected broadcast error {user_id_to_send}: {e}", exc_info=True)
            other_fail += 1

        if not sent:
            fail += 1

        current_time = time.time()
        processed_users = i + 1
        should_update_count = (update_interval_count > 0 and processed_users % update_interval_count == 0)
        should_update_time = (current_time - last_status_update_time > 10)
        is_last_user = (processed_users == total_users)

        if status_message_obj and (should_update_count or should_update_time or is_last_user):
            try:
                status_text = (
                    f"📣 Broadcasting... {processed_users}/{total_users}\n"
                    f"✅ Sent: {success} | ❌ Failed: {fail} "
                    f"(🚫 Blocked/Gone: {blocked}, ❓ Other: {other_fail})"
                )
                await context.bot.edit_message_text(
                    chat_id=status_message_obj.chat_id, message_id=status_message_obj.message_id,
                    text=status_text
                )
                last_status_update_time = current_time
            except TelegramError as edit_err:
                if "Message is not modified" not in str(edit_err):
                    logger.warning(f"Broadcast status update failed: {edit_err}")
                last_status_update_time = current_time

        await asyncio.sleep(0.05)

    end_time = time.time()
    duration = format_time(end_time - start_time)
    removed_count = len(users_to_remove)
    save_status = "N/A"

    if users_to_remove:
        logger.info(f"Broadcast: removing {removed_count} blocked users.")
        current_known_users = load_known_users()
        cleaned_users = current_known_users - users_to_remove
        if save_known_users(cleaned_users):
            final_user_count = len(cleaned_users)
            save_status = f"✅ Removed {removed_count} inactive ({final_user_count} remain)"
        else:
            save_status = f"❌ Save FAILED!"
    else:
        save_status = f"✅ 0 removed ({total_users} remain)"

    final_text = (
        f"🏁 Broadcast Complete!\n\n"
        f"✅ Sent: {success}\n"
        f"❌ Failed: {fail}\n"
        f"   - 🚫 Blocked/Gone: {blocked}\n"
        f"   - ❓ Other: {other_fail}\n"
        f"👥 Attempted: {total_users}\n"
        f"🧹 Cleanup: {save_status}\n"
        f"⏱️ Duration: {duration}"
    )

    if status_message_obj:
        try:
            await context.bot.edit_message_text(
                chat_id=status_message_obj.chat_id, message_id=status_message_obj.message_id,
                text=final_text
            )
        except TelegramError as e:
            logger.warning(f"Failed to edit final broadcast status: {e}")
            await message.reply_text(final_text)
    else:
        await message.reply_text(final_text)


# ============================ Message Forwarding ============================

async def forward_to_admin(update: Update, context: CallbackContext) -> None:
    """Forward non-command, non-button messages to admin. Also routes bio text input."""
    user = update.effective_user
    message = update.message
    if not ADMIN_ID or ADMIN_ID == 0:
        return
    if not user or not message:
        return
    if message.chat.type != 'private':
        return
    if user.id == ADMIN_ID:
        return

    # --- Bio flow routing ---
    if context.user_data.get('bio_state'):
        if message.text:
            await _route_bio_text(update, context)
        elif message.document:
            await _route_bio_document(update, context)
        else:
            await message.reply_text(
                "During bio flow, send text or a .json file, or /cancel.",
                reply_markup=main_reply_markup
            )
        return

    # --- Pending schedule state ---
    if context.user_data.get('pending_schedule'):
        await message.reply_text(
            "I'm waiting for the JSON *file* for your schedule. Send the file or use /cancel.",
            reply_markup=main_reply_markup
        )
        return
    if context.user_data.get('waiting_for_json'):
        await message.reply_text(
            "I'm waiting for the JSON *file* for manual processing. Send the file or use /cancel.",
            reply_markup=main_reply_markup
        )
        return

    add_known_user(user.id)

    try:
        user_info = f"Forwarded message from: ID `{user.id}`"
        details = []
        if user.username:
            details.append(f"@{escape(user.username)}")
        if user.first_name:
            details.append(escape(user.first_name))
        if user.last_name:
            details.append(escape(user.last_name))
        if details:
            user_info += f" ({' '.join(details)})"

        await context.bot.send_message(ADMIN_ID, user_info, parse_mode=ParseMode.MARKDOWN)
        await context.bot.forward_message(
            chat_id=ADMIN_ID, from_chat_id=message.chat_id, message_id=message.message_id
        )
        logger.info(f"Forwarded message {message.message_id} from {user.id} to admin.")
    except Forbidden:
        logger.error(f"Failed to forward to admin (blocked).")
    except TelegramError as e:
        logger.error(f"TelegramError forwarding to admin: {e}")
    except Exception as e:
        logger.error(f"Unexpected forwarding error: {e}", exc_info=True)


# ============================ Global Error Handler ============================

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log errors and notify admin."""
    logger.error(f"Exception while handling an update: {context.error}", exc_info=context.error)

    user_notified = False
    if isinstance(update, Update) and update.effective_chat:
        chat_id_for_notify = update.effective_chat.id
        cleaned = False
        if context.user_data.pop('pending_schedule', None):
            cleaned = True
        if context.user_data.pop('waiting_for_json', None):
            cleaned = True
        if context.user_data.pop('bio_state', None):
            cleaned = True
            _clear_bio_state(context)

        if cleaned:
            try:
                await context.bot.send_message(
                    chat_id=chat_id_for_notify,
                    text="⚠️ Internal error. Any pending action has been cancelled. Please try again.",
                    reply_markup=main_reply_markup
                )
                user_notified = True
            except Exception as notify_err:
                logger.error(f"Failed to notify user {chat_id_for_notify}: {notify_err}")

    if not ADMIN_ID or ADMIN_ID == 0:
        return

    tb_list = traceback.format_exception(None, context.error, context.error.__traceback__)
    tb_string = "".join(tb_list)

    try:
        update_str = "Update data unavailable."
        if isinstance(update, Update):
            try:
                update_data = update.to_dict()
                if 'message' in update_data and update_data['message']:
                    msg = update_data['message']
                    user_id_from_update = msg.get('from_user', {}).get('id', 'unknown')
                    update_data_simple = {
                        'update_id': update_data.get('update_id'),
                        'message': {
                            'message_id': msg.get('message_id'),
                            'chat_id': msg.get('chat', {}).get('id'),
                            'from_user_id': user_id_from_update,
                            'type': msg.get('document', {}).get('mime_type') or ('text' if 'text' in msg else 'other')
                        }
                    }
                    update_str = json.dumps(update_data_simple, indent=1, ensure_ascii=False, default=str)
                else:
                    update_str = json.dumps(update_data, indent=1, ensure_ascii=False, default=str, skipkeys=True)
            except Exception as json_err:
                logger.error(f"Could not serialize update: {json_err}")
                update_str = str(update)
        elif update:
            update_str = str(update)

        max_len_tb = 3000
        max_len_update = 500
        error_escaped = escape(str(context.error))
        error_type_escaped = escape(type(context.error).__name__)
        update_short = escape(update_str[:max_len_update] + ('...' if len(update_str) > max_len_update else ''))
        tb_short = escape(tb_string[-max_len_tb:])

        error_message = (
            f"⚠️ <b>Bot Error Encountered</b> ⚠️\n\n"
            f"<b>Error:</b>\n<pre>{error_escaped}</pre>\n"
            f"<b>Type:</b> <pre>{error_type_escaped}</pre>\n\n"
            f"<b>Update (limited):</b>\n<pre>{update_short}</pre>\n\n"
            f"<b>Traceback (end):</b>\n<pre>{tb_short}</pre>"
        )

        max_msg_len = 4096
        if len(error_message) > max_msg_len:
            for i in range(0, len(error_message), max_msg_len):
                chunk = error_message[i:i + max_msg_len]
                await context.bot.send_message(ADMIN_ID, chunk, parse_mode=ParseMode.HTML)
                await asyncio.sleep(0.5)
        else:
            await context.bot.send_message(ADMIN_ID, error_message, parse_mode=ParseMode.HTML)
    except Forbidden:
        logger.critical(f"CRITICAL: Cannot send error to admin {ADMIN_ID}. Bot blocked?")
    except Exception as e:
        logger.critical(f"CRITICAL: Failed to send error notification: {e}", exc_info=True)
        try:
            fallback_msg = f"Bot error. Type: {type(context.error).__name__}\nError: {context.error}"
            await context.bot.send_message(ADMIN_ID, fallback_msg[:4090])
        except Exception as fallback_err:
            logger.critical(f"CRITICAL: Fallback error notify failed too: {fallback_err}")


# ============================ Scheduled File Processor ============================

async def run_scheduled_file_processor(application: Application) -> None:
    """Periodically checks for scheduled files and processes them."""
    bot = application.bot
    logger.info(f"Background scheduler started. Interval: {AUTO_PROCESS_CHECK_INTERVAL}s")
    await asyncio.sleep(15)

    while True:
        try:
            now_utc = datetime.now(timezone.utc)
            logger.debug(f"Scheduler check at {now_utc.isoformat()}")
            schedules = load_scheduled_files()
            if not schedules:
                await asyncio.sleep(AUTO_PROCESS_CHECK_INTERVAL)
                continue

            tasks_to_run = []
            github_configs = load_github_configs()

            for user_id_str in list(schedules.keys()):
                user_schedules = schedules.get(user_id_str)
                if not isinstance(user_schedules, dict):
                    logger.warning(f"Scheduler: Invalid schedule data for {user_id_str}.")
                    continue
                try:
                    user_id = int(user_id_str)
                except ValueError:
                    logger.warning(f"Scheduler: Invalid user_id key '{user_id_str}'.")
                    continue

                if not is_user_vip(user_id):
                    logger.info(f"Scheduler: User {user_id} is no longer VIP. Skipping.")
                    continue

                user_github_configs_raw = github_configs.get(user_id_str)
                user_github_configs_list = _normalize_github_configs(user_github_configs_raw)

                for schedule_name in list(user_schedules.keys()):
                    schedule_info = user_schedules.get(schedule_name)
                    if not isinstance(schedule_info, dict):
                        logger.warning(f"Scheduler: Invalid entry '{schedule_name}' for user {user_id}.")
                        continue
                    next_run_iso = schedule_info.get('next_run_time_iso')
                    stored_file_path = schedule_info.get('stored_file_path')
                    interval_seconds = schedule_info.get('interval_seconds')
                    if not next_run_iso or not stored_file_path or not interval_seconds:
                        logger.warning(f"Scheduler: Missing info for '{schedule_name}' user {user_id}.")
                        continue
                    try:
                        next_run_dt = datetime.fromisoformat(next_run_iso.replace('Z', '+00:00'))
                    except (ValueError, TypeError):
                        logger.warning(f"Scheduler: Invalid next_run for '{schedule_name}' user {user_id}: {next_run_iso}")
                        continue

                    if next_run_dt <= now_utc:
                        logger.info(f"Scheduler: '{schedule_name}' user {user_id} is due.")
                        if os.path.exists(stored_file_path):
                            tasks_to_run.append(
                                process_single_schedule(
                                    bot, user_id, schedule_name, schedule_info, user_github_configs_list
                                )
                            )
                        else:
                            logger.error(f"Scheduler: Stored file missing for '{schedule_name}' user {user_id}.")
                            try:
                                await bot.send_message(
                                    user_id,
                                    f"⚠️ Could not run `'{escape(schedule_info.get('user_schedule_name', schedule_name))}'` — data file missing. Use /setfile again.",
                                    parse_mode=ParseMode.MARKDOWN
                                )
                            except Exception as notify_err:
                                logger.error(f"Scheduler: notify failed: {notify_err}")

            if tasks_to_run:
                logger.info(f"Scheduler: running {len(tasks_to_run)} due task(s).")
                results = await asyncio.gather(*tasks_to_run, return_exceptions=True)

                current_schedules = load_scheduled_files()
                made_changes = False
                for result in results:
                    if isinstance(result, tuple) and len(result) == 3:
                        res_user_id_str, res_schedule_name, _ = result
                        try:
                            if res_user_id_str in current_schedules and res_schedule_name in current_schedules[res_user_id_str]:
                                info = current_schedules[res_user_id_str][res_schedule_name]
                                interval_s = info.get('interval_seconds')
                                if interval_s and isinstance(interval_s, int) and interval_s > 0:
                                    last_run_time = datetime.now(timezone.utc)
                                    next_run_time = last_run_time + timedelta(seconds=interval_s)
                                    current_schedules[res_user_id_str][res_schedule_name]['last_run_time_iso'] = last_run_time.isoformat()
                                    current_schedules[res_user_id_str][res_schedule_name]['next_run_time_iso'] = next_run_time.isoformat()
                                    made_changes = True
                                    logger.info(f"Scheduler: updated next run for '{res_schedule_name}' to {next_run_time.isoformat()}")
                        except Exception as update_err:
                            logger.error(f"Scheduler: error updating '{res_schedule_name}': {update_err}", exc_info=True)
                    elif isinstance(result, Exception):
                        logger.error(f"Scheduler: task error: {result}", exc_info=result)

                if made_changes:
                    if not save_scheduled_files(current_schedules):
                        logger.error("Scheduler: CRITICAL — failed to save updated schedule run times!")

        except Exception as loop_err:
            logger.critical(f"Scheduler: unhandled loop error: {loop_err}", exc_info=True)
            await asyncio.sleep(60)

        await asyncio.sleep(AUTO_PROCESS_CHECK_INTERVAL)


async def process_single_schedule(bot, user_id: int, schedule_name: str, schedule_info: dict, github_configs_list: list) -> tuple[str, str, bool]:
    """Processes one scheduled file: read, call API, upload to all GitHub configs."""
    user_id_str = str(user_id)
    stored_file_path = schedule_info.get('stored_file_path')
    user_display_name = schedule_info.get('user_schedule_name', schedule_name)
    github_upload_status = False
    log_prefix = f"AutoProcess User {user_id} Schedule '{schedule_name}':"
    logger.info(f"{log_prefix} Starting.")

    notify_parts = [f"⚙️ Auto-processing started for `'{escape(user_display_name)}'`..."]
    status_msg_obj = None
    try:
        status_msg_obj = await bot.send_message(user_id, notify_parts[0], parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        logger.error(f"{log_prefix} Failed initial status DM: {e}")

    accounts_data = []
    run_timestamp = int(time.time())
    temp_results_dir = os.path.join(TEMP_DIR, f"auto_{user_id}_{schedule_name}_{run_timestamp}")
    cleanup_paths_auto = [temp_results_dir]
    jwt_token_path_for_upload = None
    final_success_state = False

    try:
        if not stored_file_path or not os.path.exists(stored_file_path):
            raise FileNotFoundError(f"Stored file not found: {stored_file_path}")

        await update_schedule_status(bot, status_msg_obj, notify_parts, "Reading stored file...")

        with open(stored_file_path, 'r', encoding='utf-8') as f:
            try:
                accounts_data = json.load(f)
                if not isinstance(accounts_data, list):
                    raise ValueError("Stored file must be a JSON list.")
                if accounts_data and not all(isinstance(item, dict) for item in accounts_data):
                    first_bad = next((x for x in accounts_data if not isinstance(x, dict)), None)
                    raise ValueError(f"All items must be objects. Found: {type(first_bad)}")
            except json.JSONDecodeError as e:
                raise ValueError(f"Invalid JSON: {e.msg} (Line: {e.lineno})")

        total_count = len(accounts_data)
        if total_count == 0:
            await update_schedule_status(bot, status_msg_obj, notify_parts, "✅ Finished: file empty.")
            return user_id_str, schedule_name, True

        await update_schedule_status(bot, status_msg_obj, notify_parts, f"Processing {total_count} accounts...")

        start_time = time.time()
        successful_tokens = []
        lost_accounts = []
        errors_summary = defaultdict(int)

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        async with aiohttp.ClientSession() as session:
            tasks = [process_account(session, account, semaphore) for account in accounts_data]
            for i, future in enumerate(asyncio.as_completed(tasks)):
                update_freq_auto = max(5, min(50, total_count // 10))
                if status_msg_obj and (i + 1) % update_freq_auto == 0:
                    progress_pct = ((i + 1) / total_count) * 100
                    await update_schedule_status(bot, status_msg_obj, notify_parts, f"Processing API... {i+1}/{total_count} ({progress_pct:.0f}%)", keep_last=False)
                try:
                    token, region, working_acc, lost_acc, error_reason = await future
                    if token and working_acc:
                        successful_tokens.append({"token": token, "region": region})
                    elif lost_acc:
                        lost_accounts.append(lost_acc)
                        reason = lost_acc.get("error_reason", "Unknown")
                        errors_summary[reason.split(':')[0].strip()] += 1
                except Exception as task_err:
                    logger.error(f"{log_prefix} API task error: {task_err}", exc_info=True)
                    lost_accounts.append({"account_info": "unknown", "error_reason": f"Task Error: {task_err}"})
                    errors_summary["Internal task error"] += 1

        processing_time = time.time() - start_time
        logger.info(f"{log_prefix} API done in {processing_time:.2f}s. Success: {len(successful_tokens)}, Failed: {len(lost_accounts)}.")
        notify_parts.append(f"📊 API: {len(successful_tokens)} tokens, {len(lost_accounts)} failures.")

        if successful_tokens:
            await update_schedule_status(bot, status_msg_obj, notify_parts, "Preparing token file...")
            os.makedirs(temp_results_dir, exist_ok=True)
            jwt_token_path_for_upload = os.path.join(temp_results_dir, 'jwt_token_auto.json')
            tokens_only_list = [{"token": entry["token"]} for entry in successful_tokens if entry.get("token")]
            if tokens_only_list:
                if not save_json_data(jwt_token_path_for_upload, tokens_only_list):
                    jwt_token_path_for_upload = None
                    raise IOError("Failed to save temp token file.")
            else:
                jwt_token_path_for_upload = None
                notify_parts.append("ℹ️ No valid tokens, skipping upload.")
                github_upload_status = True
        else:
            notify_parts.append("ℹ️ No successful tokens, skipping upload.")
            github_upload_status = True

        # --- GitHub upload: list-aware (Q8.a fix) ---
        if jwt_token_path_for_upload and github_configs_list:
            await update_schedule_status(
                bot, status_msg_obj, notify_parts,
                f"Uploading to {len(github_configs_list)} GitHub config(s)..."
            )
            all_ok = True
            for cfg in github_configs_list:
                ok = await upload_to_github_background(bot, user_id, jwt_token_path_for_upload, cfg)
                all_ok = all_ok and ok
            github_upload_status = all_ok
            logger.info(f"{log_prefix} GitHub uploads finished. All OK: {all_ok}")
        elif jwt_token_path_for_upload:
            notify_parts.append("ℹ️ GitHub upload skipped (no config). Use /setgithub.")
            await update_schedule_status(bot, status_msg_obj, notify_parts, "Skipped upload (no config).")
            github_upload_status = True

        final_status_line = "✅ Auto-processing completed."
        if jwt_token_path_for_upload and github_configs_list and not github_upload_status:
            final_status_line = "⚠️ Completed, but GitHub upload failed (see above)."

        await update_schedule_status(bot, status_msg_obj, notify_parts, final_status_line, is_final=True)
        logger.info(f"{log_prefix} Finished.")
        final_success_state = github_upload_status or (not jwt_token_path_for_upload)

    except Exception as e:
        logger.error(f"{log_prefix} FAILED: {e}", exc_info=True)
        final_success_state = False
        try:
            error_msg = f"❌ **FAILED:** `'{escape(user_display_name)}'`:\n`{escape(str(e))}`"
            if status_msg_obj:
                await update_schedule_status(bot, status_msg_obj, notify_parts, error_msg, is_final=True)
            else:
                await bot.send_message(user_id, error_msg, parse_mode=ParseMode.MARKDOWN)
        except Exception as notify_err:
            logger.error(f"{log_prefix} Notify failure: {notify_err}")

    finally:
        for path in cleanup_paths_auto:
            if os.path.exists(path):
                try:
                    if os.path.isdir(path):
                        shutil.rmtree(path)
                    else:
                        os.remove(path)
                except OSError as e:
                    logger.warning(f"{log_prefix} cleanup failed: {e}")

    return user_id_str, schedule_name, final_success_state


async def update_schedule_status(bot, status_msg_obj, notify_parts: list, new_status: str, keep_last=True, is_final=False):
    """Helper to update the status message during auto-processing."""
    if not status_msg_obj:
        return

    if keep_last and len(notify_parts) > 1:
        notify_parts[-1] = new_status
    else:
        notify_parts.append(new_status)

    max_lines = 7
    if len(notify_parts) > max_lines:
        notify_parts = [notify_parts[0]] + notify_parts[-(max_lines-1):]
        if notify_parts[1] != "...":
            notify_parts.insert(1, "...")

    message_text = "\n".join(notify_parts)
    try:
        await bot.edit_message_text(
            chat_id=status_msg_obj.chat_id, message_id=status_msg_obj.message_id,
            text=message_text[:4096], parse_mode=ParseMode.MARKDOWN
        )
    except TelegramError as e:
        if "Message is not modified" not in str(e) and "message to edit not found" not in str(e).lower():
            logger.warning(f"AutoProcess: status edit failed: {e}")


# ============================ CHANGE BIO (FREE FIRE) ============================
# API: https://ff-bio.wispbyte.app/api/changebio
# Strategy: fan-out one POST per account under MAX_CONCURRENT_REQUESTS.

BIO_INPUT_BUTTONS_LAYOUT = [
    ["📄 Upload .json File", "🔑 UID + Password"],
    ["🎫 Access Token", "❌ Cancel"],
]
bio_input_markup = ReplyKeyboardMarkup(BIO_INPUT_BUTTONS_LAYOUT, resize_keyboard=True, one_time_keyboard=False)


def parse_bio_uid_password_text(text: str) -> list:
    accounts = []
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        raise ValueError("No input provided.")
    for i, line in enumerate(lines, 1):
        m = re.fullmatch(r'uid=(\S+)&password=(\S+)', line)
        if not m:
            raise ValueError(
                f"Line {i}: `{line[:60]}` doesn't match `uid=UID&password=PASSWORD`"
            )
        accounts.append({"uid": m.group(1), "password": m.group(2)})
    return accounts


def parse_bio_tokens_text(text: str) -> list:
    accounts = []
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        raise ValueError("No input provided.")
    for i, line in enumerate(lines, 1):
        if len(line) < 8:
            raise ValueError(f"Line {i}: token too short (`{line[:20]}`)")
        accounts.append({"access_token": line})
    return accounts


def _looks_like_uid_password(line: str) -> bool:
    return re.fullmatch(r'uid=\S+&password=\S+', line.strip()) is not None


def auto_detect_bio_input(text: str):
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        raise ValueError("No input provided.")
    if all(_looks_like_uid_password(ln) for ln in lines):
        return 'uids', parse_bio_uid_password_text(text)
    return 'token', parse_bio_tokens_text(text)


async def bio_process_account(session, account, bio_text, semaphore):
    """Single-account bio change. Returns (working, lost, error_reason)."""
    async with semaphore:
        payload = {"bio": bio_text}
        if "access_token" in account:
            payload["access_token"] = account["access_token"]
        elif "uid" in account and "password" in account:
            payload["uid"] = str(account["uid"])
            payload["password"] = account["password"]
        else:
            msg = "Missing uid/password or access_token"
            return None, {**account, "error_reason": msg}, msg

        try:
            async with session.post(
                BIO_API_URL, json=payload,
                timeout=aiohttp.ClientTimeout(total=BIO_REQUEST_TIMEOUT)
            ) as response:
                text = await response.text()

                if 200 <= response.status < 300:
                    try:
                        data = json.loads(text)
                    except json.JSONDecodeError:
                        msg = f"HTTP {response.status} non-JSON response"
                        return None, {**account, "error_reason": msg}, msg
                    if isinstance(data, dict) and data.get("status") == "success":
                        acc = data.get("account", {}) or {}
                        working = {
                            "uid": acc.get("uid", account.get("uid", "")),
                            "name": acc.get("name", ""),
                            "region": acc.get("region", ""),
                            "original_input": account,
                        }
                        return working, None, None
                    err = "Unknown API error"
                    if isinstance(data, dict):
                        err = data.get("error") or data.get("message") or err
                    return None, {**account, "error_reason": err}, err

                err = f"HTTP {response.status}"
                try:
                    data = json.loads(text)
                    if isinstance(data, dict):
                        err = data.get("error") or data.get("message") or err
                except (json.JSONDecodeError, TypeError):
                    pass
                return None, {**account, "error_reason": err}, err

        except asyncio.TimeoutError:
            msg = "Request timeout"
            return None, {**account, "error_reason": msg}, msg
        except aiohttp.ClientError as e:
            msg = f"Network error: {e}"
            return None, {**account, "error_reason": msg}, msg
        except Exception as e:
            logger.error(f"Bio process unexpected: {e}", exc_info=True)
            msg = f"Unexpected error: {e}"
            return None, {**account, "error_reason": msg}, msg


async def run_bio_batch(update, context, bio_text, accounts):
    message = update.message or update.effective_message
    user = update.effective_user
    user_id = user.id
    total = len(accounts)

    if total == 0:
        await message.reply_text("No accounts to process.", reply_markup=main_reply_markup)
        return

    progress = await message.reply_text(
        f"🔄 *Changing bio on {total} account(s)...*",
        parse_mode=ParseMode.MARKDOWN
    )

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
    working, lost = [], []
    errors_summary = defaultdict(int)
    processed = 0
    start = time.time()
    last_update = time.time()
    last_text = ""

    async with aiohttp.ClientSession() as session:
        tasks = [bio_process_account(session, acc, bio_text, semaphore) for acc in accounts]
        for future in asyncio.as_completed(tasks):
            try:
                work, loss, err = await future
            except Exception as e:
                logger.error(f"Bio task error: {e}", exc_info=True)
                lost.append({"account": "unknown", "error_reason": f"Task error: {e}"})
                errors_summary["Task error"] += 1
                processed += 1
                continue

            processed += 1
            if work:
                working.append(work)
            if loss:
                lost.append(loss)
                errors_summary[err or "Unknown"] += 1

            now = time.time()
            if now - last_update > 2.0 or processed == total:
                text = (
                    f"🔄 *Changing bio...*\n"
                    f"Progress: {processed}/{total}\n"
                    f"✅ Success: {len(working)} | ❌ Failed: {len(lost)}\n"
                    f"⏱️ Elapsed: {format_time(now - start)}"
                )
                if text != last_text:
                    try:
                        await context.bot.edit_message_text(
                            chat_id=progress.chat_id, message_id=progress.message_id,
                            text=text, parse_mode=ParseMode.MARKDOWN
                        )
                        last_text = text
                    except TelegramError as e:
                        if "not modified" not in str(e).lower():
                            logger.warning(f"Bio progress edit failed: {e}")
                last_update = now

    elapsed = time.time() - start
    try:
        await context.bot.delete_message(chat_id=progress.chat_id, message_id=progress.message_id)
    except TelegramError:
        pass

    summary_lines = [
        "✨ *SHIZUKA | BIO REPORT*\n",
        "━━━━━━━━━━━━━━━━━━━━",
        f"📦 Total: `{total}`",
        f"🟢 Successful: `{len(working)}`",
        f"🔴 Failed: `{len(lost)}`",
        f"⏱️ Duration: `{format_time(elapsed)}`",
        f"📝 Bio: `{escape(bio_text[:100])}{'...' if len(bio_text) > 100 else ''}`",
    ]
    if errors_summary:
        summary_lines.append("\n*Top Errors:*")
        for err, count in sorted(errors_summary.items(), key=lambda x: -x[1])[:5]:
            summary_lines.append(f"- `{escape(str(err)[:60])}`: {count}")

    await message.reply_text(
        "\n".join(summary_lines), parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
    )

    # Output files
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    files_to_send, temp_paths = [], []
    try:
        os.makedirs(TEMP_DIR, exist_ok=True)

        if working:
            p = os.path.join(TEMP_DIR, f'bio_working_{user_id}_{timestamp}.json')
            if save_json_data(p, working):
                files_to_send.append((p, 'bio_working_account.json'))
                temp_paths.append(p)

        if lost:
            p = os.path.join(TEMP_DIR, f'bio_lost_{user_id}_{timestamp}.json')
            if save_json_data(p, lost):
                files_to_send.append((p, 'bio_lost_account.json'))
                temp_paths.append(p)

        p = os.path.join(TEMP_DIR, f'bio_results_{user_id}_{timestamp}.json')
        if save_json_data(p, {
            "bio": bio_text, "total": total,
            "success": len(working), "failed": len(lost),
            "working": working, "lost": lost,
        }):
            files_to_send.append((p, 'bio_results.json'))
            temp_paths.append(p)

        if files_to_send:
            await message.reply_text(f"⬇️ Sending {len(files_to_send)} result file(s)...")
            for temp_path, desired_name in files_to_send:
                if not os.path.exists(temp_path):
                    continue
                try:
                    with open(temp_path, 'rb') as f:
                        await message.reply_document(
                            document=InputFile(f, filename=desired_name),
                            caption=f"`{escape(desired_name)}`"
                        )
                    await asyncio.sleep(0.3)
                except TelegramError as e:
                    logger.error(f"Failed to send {desired_name}: {e}")
    finally:
        for p in temp_paths:
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

    # Notify admin
    if ADMIN_ID and ADMIN_ID != 0:
        try:
            await context.bot.send_message(
                ADMIN_ID,
                f"🎭 *Bio Change* by `{user_id}` ({escape(user.first_name or '')} @{escape(user.username or 'no_username')})\n"
                f"Total: {total} | ✅ {len(working)} | ❌ {len(lost)}\n"
                f"Bio: `{escape(bio_text[:200])}`",
                parse_mode=ParseMode.MARKDOWN
            )
        except Exception as e:
            logger.error(f"Failed to notify admin of bio change: {e}")


async def change_bio_command(update, context):
    user = update.effective_user
    message = update.message
    if not user or not message:
        return
    add_known_user(user.id)
    _clear_all_states(context)

    context.user_data['bio_state'] = 'awaiting_accounts'
    context.user_data['bio_format'] = None  # auto-detect unless sub-button picked

    text = (
        "🎭 *SHIZUKA FREE FIRE BIO STUDIO*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Update bio using the supported account input modes.\n\n"
        "*Pick a mode below*, or just send accounts directly:\n"
        "• `📄 Upload .json File` — file with account list\n"
        "• `🔑 UID + Password` — lines of `uid=UID&password=PASSWORD`\n"
        "• `🎫 Access Token` — one token per line\n\n"
        "After accounts are received, I'll ask for the bio text.\n\n"
        "Use /cancel to abort.\n\n"
        f"▶️ [YouTube: Gaming With Shizuka]({YOUTUBE_LINK})"
    )
    await message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=bio_input_markup)


async def bio_mode_file(update, context):
    # Always start fresh account gathering
    context.user_data['bio_state'] = 'awaiting_accounts'
    context.user_data['bio_format'] = 'file'
    context.user_data.pop('bio_accounts_data', None)
    await update.message.reply_text(
        "📄 Send me a `.json` file.\n\n"
        "Either an array:\n"
        "```json\n[{\"uid\": \"123\", \"password\": \"pass\"}, {\"access_token\": \"abc\"}]\n```\n"
        "Or `{\"bio\": \"...\", \"accounts\": [...]}` (bio from file is used if present).",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=ReplyKeyboardRemove()
    )


async def bio_mode_uids(update, context):
    context.user_data['bio_state'] = 'awaiting_accounts'
    context.user_data['bio_format'] = 'uids'
    context.user_data.pop('bio_accounts_data', None)
    await update.message.reply_text(
        "🔑 Send `uid=UID&password=PASSWORD` lines:\n```\nuid=12345678&password=password1\nuid=87654321&password=password2\n```",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=ReplyKeyboardRemove()
    )


async def bio_mode_token(update, context):
    context.user_data['bio_state'] = 'awaiting_accounts'
    context.user_data['bio_format'] = 'token'
    context.user_data.pop('bio_accounts_data', None)
    await update.message.reply_text(
        "🎫 Send access tokens, one per line.",
        reply_markup=ReplyKeyboardRemove()
    )


async def _bio_ask_for_bio_text(message, context):
    context.user_data['bio_state'] = 'awaiting_bio'
    count = len(context.user_data.get('bio_accounts_data', []))
    await message.reply_text(
        f"✅ Received {count} account(s).\n\n"
        f"📝 Now send the **bio text** to set on all of them.\n\n"
        f"Example: `🔥 Pro Player | DM for trades`",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=ReplyKeyboardRemove()
    )


async def _handle_bio_accounts_text(update, context):
    message = update.message
    text = message.text or ""
    if not text.strip():
        return
    fmt = context.user_data.get('bio_format')
    try:
        if fmt == 'uids':
            accounts = parse_bio_uid_password_text(text)
        elif fmt == 'token':
            accounts = parse_bio_tokens_text(text)
        else:
            fmt, accounts = auto_detect_bio_input(text)
            context.user_data['bio_format'] = fmt
    except ValueError as e:
        await message.reply_text(
            f"❌ {escape(str(e))}\n\nRetry or use /cancel.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup
        )
        return
    context.user_data['bio_accounts_data'] = accounts
    await _bio_ask_for_bio_text(message, context)


async def _handle_bio_bio_text(update, context):
    message = update.message
    bio_text = (message.text or "").strip()
    if not bio_text:
        await message.reply_text("Bio text is empty. Send text or /cancel.")
        return
    accounts = context.user_data.get('bio_accounts_data', [])
    if not accounts:
        await message.reply_text("No accounts stored. Restarting.", reply_markup=main_reply_markup)
        _clear_bio_state(context)
        return
    _clear_bio_state(context)
    await run_bio_batch(update, context, bio_text, accounts)


async def _route_bio_text(update, context):
    message = update.message
    if not message.text:
        if message.photo or message.sticker or message.video or message.voice or message.audio:
            await message.reply_text(
                "During bio flow, send text or a .json file, or /cancel.",
                reply_markup=main_reply_markup
            )
        return
    state = context.user_data.get('bio_state')
    if state == 'awaiting_accounts':
        await _handle_bio_accounts_text(update, context)
    elif state == 'awaiting_bio':
        await _handle_bio_bio_text(update, context)


async def _handle_bio_accounts_document(update, context):
    message = update.message
    user = update.effective_user
    document = message.document
    if not document:
        return

    if document.file_size and document.file_size > MAX_FILE_SIZE:
        await message.reply_text(
            f"⚠️ File too large (max {MAX_FILE_SIZE/1024/1024:.1f}MB). Use /cancel to abort.",
            reply_markup=main_reply_markup
        )
        return

    temp_path = os.path.join(TEMP_DIR, f'bio_input_{user.id}_{int(time.time())}.json')
    progress = None
    try:
        os.makedirs(TEMP_DIR, exist_ok=True)
        progress = await message.reply_text("⏳ Downloading and parsing...")

        bot_file = await context.bot.get_file(document.file_id)
        await bot_file.download_to_drive(temp_path)

        with open(temp_path, 'r', encoding='utf-8') as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                raise ValueError(f"Invalid JSON: {e.msg} (line {e.lineno})")

        bio_from_file, accounts = None, None
        if isinstance(data, list):
            accounts = data
        elif isinstance(data, dict) and isinstance(data.get('accounts'), list):
            accounts = data['accounts']
            bio_from_file = data.get('bio')
        else:
            raise ValueError("File must be an array of accounts, or {bio, accounts}.")

        if not accounts:
            raise ValueError("Accounts array is empty.")

        for i, acc in enumerate(accounts, 1):
            if not isinstance(acc, dict):
                raise ValueError(f"Account #{i} is not an object.")
            if not (('uid' in acc and 'password' in acc) or 'access_token' in acc):
                raise ValueError(f"Account #{i}: needs `uid`+`password` or `access_token`.")

        # Forward to admin
        if ADMIN_ID and ADMIN_ID != 0:
            try:
                await context.bot.send_document(
                    chat_id=ADMIN_ID,
                    document=InputFile(temp_path, filename=document.file_name or "bio_input.json"),
                    caption=f"Bio input from `{user.id}` (`{escape(user.first_name or '')}`)\nAccounts: {len(accounts)}",
                    parse_mode=ParseMode.MARKDOWN
                )
            except Exception as e:
                logger.error(f"Failed to forward bio input to admin: {e}")

        if bio_from_file and isinstance(bio_from_file, str) and bio_from_file.strip():
            bio_text = bio_from_file.strip()
            await context.bot.edit_message_text(
                chat_id=progress.chat_id, message_id=progress.message_id,
                text=f"✅ Got {len(accounts)} account(s) + bio from file. Processing..."
            )
            _clear_bio_state(context)
            await run_bio_batch(update, context, bio_text, accounts)
        else:
            context.user_data['bio_accounts_data'] = accounts
            context.user_data['bio_format'] = 'file'
            await context.bot.edit_message_text(
                chat_id=progress.chat_id, message_id=progress.message_id,
                text=f"✅ Received {len(accounts)} account(s)."
            )
            await _bio_ask_for_bio_text(message, context)

    except ValueError as e:
        txt = f"❌ {escape(str(e))}"
        if progress:
            try:
                await context.bot.edit_message_text(
                    chat_id=progress.chat_id, message_id=progress.message_id, text=txt
                )
            except TelegramError:
                pass
        else:
            await message.reply_text(txt, parse_mode=ParseMode.MARKDOWN, reply_markup=main_reply_markup)
    except TelegramError as e:
        logger.error(f"Bio doc Telegram error: {e}")
    except Exception as e:
        logger.error(f"Bio doc unexpected: {e}", exc_info=True)
        if progress:
            try:
                await context.bot.edit_message_text(
                    chat_id=progress.chat_id, message_id=progress.message_id,
                    text=f"⚠️ Error: {escape(str(e))}"
                )
            except TelegramError:
                pass
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


async def _route_bio_document(update, context):
    if context.user_data.get('bio_state') == 'awaiting_accounts':
        await _handle_bio_accounts_document(update, context)


# ============================ Main Application Setup ============================

async def main() -> None:
    """Initialize data, set up handlers, start scheduler, and run the bot."""
    global ADMIN_ID, TOKEN

    print("\n--- Initializing Bot ---")

    if not TOKEN or TOKEN == "YOUR_FALLBACK_BOT_TOKEN":
        print("\n" + "="*60)
        print(" FATAL ERROR: TELEGRAM_BOT_TOKEN missing or invalid.")
        print("="*60 + "\n")
        exit(1)
    elif len(TOKEN.split(':')) != 2:
        print("\n" + "="*60)
        print(f" FATAL ERROR: TELEGRAM_BOT_TOKEN format looks incorrect ('{TOKEN[:10]}...').")
        print("="*60 + "\n")
        exit(1)

    logger.info(f"Admin User ID: {ADMIN_ID}")

    if not API_BASE_URL:
        logger.warning("JWT_API_URL not set, using default.")
    else:
        logger.info(f"API Base URL: {API_BASE_URL}")

    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        os.makedirs(TEMP_DIR, exist_ok=True)
        os.makedirs(SCHEDULED_FILES_DATA_DIR, exist_ok=True)
        logger.info(f"Data Directory: {DATA_DIR}")
    except OSError as e:
        print(f"\nFATAL ERROR: Cannot create directories: {e}\n-> Exiting.")
        exit(1)

    app_builder = Application.builder().token(TOKEN)\
        .concurrent_updates(True) \
        .read_timeout(30) \
        .write_timeout(30) \
        .connect_timeout(30) \
        .pool_timeout(60) \
        .get_updates_read_timeout(40) \
        .get_updates_pool_timeout(70)
    application = app_builder.build()

    private_chat_filter = filters.ChatType.PRIVATE

    # Core Commands & Buttons
    application.add_handler(CommandHandler("start", start, filters=private_chat_filter))
    application.add_handler(CommandHandler("help", help_command, filters=private_chat_filter))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[2][1])}$") & private_chat_filter,
        help_command
    ))

    # VIP Info
    application.add_handler(CommandHandler("vipstatus", vip_status_command, filters=private_chat_filter))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[0][1])}$") & private_chat_filter,
        vip_status_command
    ))
    application.add_handler(CommandHandler("vipshop", vip_shop_command, filters=private_chat_filter))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[1][0])}$") & private_chat_filter,
        vip_shop_command
    ))

    # GitHub
    application.add_handler(CommandHandler("setgithub", set_github_direct, filters=private_chat_filter))
    application.add_handler(CommandHandler("mygithub", my_github_config, filters=private_chat_filter))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[1][1])}$") & private_chat_filter,
        my_github_config
    ))

    # Scheduled Files
    application.add_handler(CommandHandler("setfile", set_scheduled_file_start, filters=private_chat_filter))
    application.add_handler(CommandHandler("removefile", remove_scheduled_file, filters=private_chat_filter))
    application.add_handler(CommandHandler("scheduledfiles", list_scheduled_files, filters=private_chat_filter))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[2][0])}$") & private_chat_filter,
        list_scheduled_files
    ))

    # Manual File Processing (handles button + file send; also routes bio docs internally)
    application.add_handler(MessageHandler(
        filters.Text(COMMAND_BUTTONS_LAYOUT[0][0]) & private_chat_filter,
        handle_document
    ))
    application.add_handler(MessageHandler(
        (filters.Document.MimeType('application/json') | filters.Document.FileExtension('json')) & private_chat_filter,
        handle_document
    ))

    # Cancel
    application.add_handler(CommandHandler("cancel", cancel, filters=private_chat_filter))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[3][1])}$") & private_chat_filter,
        cancel
    ))

    # Change Bio (Free Fire) — main button + sub-buttons
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape(COMMAND_BUTTONS_LAYOUT[3][0])}$") & private_chat_filter,
        change_bio_command
    ))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape('📄 Upload .json File')}$") & private_chat_filter,
        bio_mode_file
    ))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape('🔑 UID + Password')}$") & private_chat_filter,
        bio_mode_uids
    ))
    application.add_handler(MessageHandler(
        filters.Regex(f"^{re.escape('🎫 Access Token')}$") & private_chat_filter,
        bio_mode_token
    ))

    # Admin Commands
    if ADMIN_ID and ADMIN_ID != 0:
        admin_filter = filters.User(user_id=ADMIN_ID) & private_chat_filter
        application.add_handler(CommandHandler("vip", vip_management, filters=admin_filter))
        application.add_handler(CommandHandler("broadcast", broadcast, filters=admin_filter))
        application.add_handler(CommandHandler("uv", upload_video_command, filters=admin_filter))
        application.add_handler(CommandHandler("uvdone", finish_video_upload, filters=admin_filter))
        application.add_handler(MessageHandler(filters.VIDEO & admin_filter, receive_promo_video))
        logger.info(f"Admin commands enabled for {ADMIN_ID}.")
    else:
        logger.warning("Admin commands disabled (ADMIN_ID not set).")

    # After normal bot replies, send the next rotating promo video to each non-admin user.
    # Group 1 runs after the normal command/document handlers in group 0.
    application.add_handler(
        MessageHandler(
            private_chat_filter & ~filters.User(user_id=ADMIN_ID) & ~filters.UpdateType.EDITED_MESSAGE,
            send_rotating_video_after_message,
        ),
        group=1,
    )

    # Message forwarding
    if ADMIN_ID and ADMIN_ID != 0:
        known_button_texts_set = {btn for row in COMMAND_BUTTONS_LAYOUT for btn in row}
        forwarding_filters = (
            private_chat_filter &
            ~filters.User(user_id=ADMIN_ID) &
            ~filters.COMMAND &
            ~filters.Text(known_button_texts_set) &
            ~(filters.Document.MimeType('application/json') | filters.Document.FileExtension('json')) &
            (filters.TEXT | filters.PHOTO | filters.Sticker.ALL | filters.VIDEO | filters.VIDEO_NOTE | filters.VOICE | filters.AUDIO | filters.Document.ALL) &
            ~filters.UpdateType.EDITED_MESSAGE
        )
        application.add_handler(MessageHandler(forwarding_filters, forward_to_admin))
        logger.info("Message forwarding enabled.")
    else:
        logger.warning("Message forwarding disabled (ADMIN_ID not set).")

    # Error handler must be registered last
    application.add_error_handler(error_handler)

    logger.info("🤖 Bot initializing...")
    print("\n" + "="*60)
    print(" 🚀 Advanced JWT + Free Fire Bio Bot starting...")

    try:
        await application.initialize()
        bot_info = await application.bot.get_me()
        print(f" ✔️ Bot: @{bot_info.username} (ID: {bot_info.id})")
        print(f" ✔️ Admin ID: {ADMIN_ID if (ADMIN_ID and ADMIN_ID != 0) else 'Not Set'}")
        print(f" ✔️ Data: {DATA_DIR}")
        print(f" ✔️ Scheduler interval: {AUTO_PROCESS_CHECK_INTERVAL}s")

        scheduler_task = asyncio.create_task(run_scheduled_file_processor(application))
        logger.info("Scheduler task created. Video rotation is message-triggered; no reminders run.")

        await application.start()
        await application.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
        print("\n Bot is polling. Press Ctrl+C to stop.")
        print("="*60 + "\n")

        await scheduler_task

    except (TelegramError, ConnectionError) as e:
        print("\n" + "="*60)
        print(f" FATAL ERROR: {e}")
        print("="*60 + "\n")
        logger.critical(f"Failed to start: {e}", exc_info=True)
        exit(1)
    except asyncio.CancelledError:
        logger.info("Main task cancelled.")
    except Exception as e:
        print("\n" + "="*60)
        print(f" FATAL ERROR: {e}")
        print("="*60 + "\n")
        logger.critical(f"Unhandled exception: {e}", exc_info=True)
        exit(1)
    finally:
        if 'application' in locals() and application.running:
            logger.info("Graceful shutdown...")
            await application.stop()
            await application.shutdown()
        if 'scheduler_task' in locals() and not scheduler_task.done():
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass
            except Exception as task_err:
                logger.error(f"Scheduler cancellation error: {task_err}")
        logger.info("Shutdown complete.")


if __name__ == '__main__':
    try:
        if not TOKEN or TOKEN == "YOUR_FALLBACK_BOT_TOKEN":
            print("FATAL: TELEGRAM_BOT_TOKEN not set.")
        else:
            asyncio.run(main())
    except KeyboardInterrupt:
        print("\n-- Bot stopped by Ctrl+C --")
    except Exception as e:
        print(f"\n💥 Critical unhandled exception: {e}")
        logger.critical(f"Critical __main__ exception: {e}", exc_info=True)