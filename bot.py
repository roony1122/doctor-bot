import os
import json
import logging
from datetime import datetime
from coincurve import PrivateKey
from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ConversationHandler, filters, ContextTypes
)
from nostr_utils import make_event, publish_event, RELAYS
from availability import filter_slots_by_calendar, publish_busy_range

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DOCTOR_CHAT_ID = os.getenv("DOCTOR_CHAT_ID")
NOSTR_PRIVATE_KEY = os.getenv("NOSTR_PRIVATE_KEY")
FORM_PUBKEY = os.getenv("FORM_PUBKEY")
FORM_ID = os.getenv("FORM_ID", "doctor-appointment")

APPOINTMENTS_FILE = "appointments.json"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _get_privkey():
    if not NOSTR_PRIVATE_KEY:
        return None
    return PrivateKey(bytes.fromhex(NOSTR_PRIVATE_KEY))


FORM_RELAYS = [
    "wss://nostr-01.yakihonne.com/",
    "wss://nos.lol/",
    "wss://relay.nostr.wirednet.jp/",
    "wss://relay.damus.io/",
    "wss://relay.primal.net/",
]

# Field IDs from the actual formstr form (bcCpbT)
FIELD_NAME  = "template_field_1777872927863_11"
FIELD_AGE   = "TbjB44"
FIELD_EMAIL = "MWGdTv"
FIELD_AVAIL = "HTPI9x"


def submit_to_formstr(name: str, age: str, phone: str, day: str, slot: str):
    if not FORM_PUBKEY:
        logger.warning("FORM_PUBKEY not set — skipping formstr submission")
        return
    # Fresh ephemeral keypair per submission so each response has a unique identity
    ephemeral = PrivateKey()
    tags = [
        ["a", f"30168:{FORM_PUBKEY}:{FORM_ID}"],
        ["response", FIELD_NAME,  name],
        ["response", FIELD_AGE,   age],
        ["response", FIELD_EMAIL, phone],
        ["response", FIELD_AVAIL, f"{day} at {slot}"],
    ]
    event = make_event(ephemeral, 1069, tags)
    publish_event(event, FORM_RELAYS)

# Conversation states
NAME, AGE, PHONE, DAY, SLOT, CONFIRM = range(6)

AVAILABLE_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
AVAILABLE_SLOTS = ["10:00 AM", "11:00 AM", "12:00 PM", "2:00 PM", "3:00 PM", "4:00 PM"]


def load_appointments():
    if not os.path.exists(APPOINTMENTS_FILE):
        return []
    with open(APPOINTMENTS_FILE, "r") as f:
        return json.load(f)


def save_appointment(data):
    appointments = load_appointments()
    appointments.append(data)
    with open(APPOINTMENTS_FILE, "w") as f:
        json.dump(appointments, f, indent=2)


def get_booked_slots(day):
    return [
        a["slot"] for a in load_appointments()
        if a["day"] == day and a["status"] == "confirmed"
    ]


def available_slots_for_day(day):
    booked = get_booked_slots(day)
    local_available = [s for s in AVAILABLE_SLOTS if s not in booked]
    if FORM_PUBKEY:
        return filter_slots_by_calendar(day, local_available, FORM_PUBKEY)
    return local_available


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Welcome! I'll help you book an appointment with the doctor.\n\nWhat's your full name?"
    )
    return NAME


async def get_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["name"] = update.message.text.strip()
    await update.message.reply_text("🎂 What's your age?")
    return AGE


async def get_age(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["age"] = update.message.text.strip()
    await update.message.reply_text("📱 Please share your phone number:")
    return PHONE


async def get_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["phone"] = update.message.text.strip()
    keyboard = [[day] for day in AVAILABLE_DAYS]
    await update.message.reply_text(
        "📅 Which day works for you?",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    )
    return DAY


async def get_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    day = update.message.text.strip()
    if day not in AVAILABLE_DAYS:
        await update.message.reply_text("Please pick a valid day from the options.")
        return DAY

    context.user_data["day"] = day
    slots = available_slots_for_day(day)

    if not slots:
        await update.message.reply_text(
            f"Sorry, no slots available on {day}. Please pick another day.",
            reply_markup=ReplyKeyboardRemove()
        )
        keyboard = [[d] for d in AVAILABLE_DAYS]
        await update.message.reply_text(
            "📅 Choose another day:",
            reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
        )
        return DAY

    keyboard = [[s] for s in slots]
    await update.message.reply_text(
        f"🕐 Available slots on {day}:",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    )
    return SLOT


async def get_slot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    slot = update.message.text.strip()
    day = context.user_data["day"]

    if slot not in available_slots_for_day(day):
        await update.message.reply_text("That slot is not available. Please pick another.")
        return SLOT

    context.user_data["slot"] = slot
    name  = context.user_data["name"]
    age   = context.user_data["age"]
    phone = context.user_data["phone"]

    keyboard = [["✅ Confirm", "❌ Cancel"]]
    await update.message.reply_text(
        f"Please confirm your appointment:\n\n"
        f"👤 Name: {name}\n"
        f"🎂 Age: {age}\n"
        f"📱 Phone: {phone}\n"
        f"📅 Day: {day}\n"
        f"🕐 Time: {slot}",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    )
    return CONFIRM


async def confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    response = update.message.text.strip()

    if response == "✅ Confirm":
        name = context.user_data["name"]
        age  = context.user_data["age"]
        phone = context.user_data["phone"]
        day = context.user_data["day"]
        slot = context.user_data["slot"]

        appointment = {
            "name": name,
            "age": age,
            "phone": phone,
            "day": day,
            "slot": slot,
            "status": "confirmed",
            "booked_at": datetime.now().isoformat()
        }
        save_appointment(appointment)
        submit_to_formstr(name, age, phone, day, slot)
        privkey = _get_privkey()
        if privkey:
            publish_busy_range(privkey, day, slot)

        await update.message.reply_text(
            f"✅ Appointment confirmed!\n\n"
            f"📅 {day} at {slot}\n\n"
            f"You'll receive a reminder before your appointment. See you soon!",
            reply_markup=ReplyKeyboardRemove()
        )

        # Notify doctor
        if DOCTOR_CHAT_ID:
            await context.bot.send_message(
                chat_id=DOCTOR_CHAT_ID,
                text=f"🔔 New Appointment\n\n"
                     f"👤 {name}\n"
                     f"📱 {phone}\n"
                     f"📅 {day} at {slot}"
            )

    else:
        await update.message.reply_text(
            "Booking cancelled. Type /start to book again.",
            reply_markup=ReplyKeyboardRemove()
        )

    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Cancelled. Type /start to begin again.", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Your Telegram ID: `{update.effective_user.id}`", parse_mode="Markdown")


def main():
    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_name)],
            AGE:  [MessageHandler(filters.TEXT & ~filters.COMMAND, get_age)],
            PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_phone)],
            DAY: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_day)],
            SLOT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_slot)],
            CONFIRM: [MessageHandler(filters.TEXT & ~filters.COMMAND, confirm)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("myid", my_id))

    print("Bot running...")
    app.run_polling()


if __name__ == "__main__":
    main()
