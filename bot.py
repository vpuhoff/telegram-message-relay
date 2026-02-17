import os
import logging
import uuid
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv

from utils import build_chat_link_with_fragment, generate_thread_secret_b64
from database import add_message, get_active_session, Direction, upsert_thread_secret

load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
# Configurable Base URL
BASE_URL = os.getenv("BASE_URL")
if not BASE_URL:
    # Construct from components if BASE_URL not set
    protocol = os.getenv("PROTOCOL", "http")
    host = os.getenv("HOST", "localhost")
    port = os.getenv("PORT", "8000")
    BASE_URL = f"{protocol}://{host}:{port}"

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()

class ReplyState(StatesGroup):
    waiting_for_reply = State()

@router.message(CommandStart())
async def command_start_handler(message: Message):
    chat_id = message.chat.id
    thread_id = str(uuid.uuid4())
    thread_secret = generate_thread_secret_b64()
    await upsert_thread_secret(thread_id, thread_secret)
    link = build_chat_link_with_fragment(BASE_URL, chat_id, thread_id, thread_secret)
    await message.answer(f"Hash link for anonymous chat:\n{link}")

@router.callback_query(F.data.startswith("reply_"))
async def reply_callback(callback: CallbackQuery, state: FSMContext):
    # Extract thread_id from callback data "reply_{thread_id}"
    thread_id = callback.data.split("_", 1)[1]
    
    await callback.message.answer("Write your reply:")
    await state.update_data(thread_id=thread_id)
    await state.set_state(ReplyState.waiting_for_reply)
    await callback.answer()

@router.message(ReplyState.waiting_for_reply)
async def process_reply(message: Message, state: FSMContext):
    text = message.text
    chat_id = message.chat.id
    data = await state.get_data()
    thread_id = data.get("thread_id")
    
    if not thread_id:
        await message.answer("Error: Context lost.")
        await state.clear()
        return
    
    # Get active session for this thread
    session_id = await get_active_session(thread_id)
    
    if not session_id:
        # If no session active, we might fallback to just storing it without session? 
        # But schema requires session_id.
        # This case happens if user generated link but never opened it, or DB was wiped.
        await message.answer("No active web session found for this thread.")
        await state.clear()
        return

    # Add message to DB
    await add_message(session_id, chat_id, thread_id, Direction.TG_TO_WEB, text)
    await message.answer("Reply sent.")
    await state.clear()

@router.message()
async def unknown_message(message: Message):
    """Fallback for unhandled messages."""
    await message.answer(
        "I don't understand this message.\n"
        "Use /start to generate a chat link.\n"
        "To reply to a web user, click the 'Reply' button on their message."
    )

async def send_telegram_message(chat_id: int, text: str, thread_id: str):
    """Helper to send message from Web to TG."""
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Reply", callback_data=f"reply_{thread_id}")]
    ])
    try:
        await bot.send_message(chat_id, f"Anonymous: {text}", reply_markup=keyboard)
    except Exception as e:
        logging.error(f"Failed to send message to TG: {e}")

async def start_bot():
    dp.include_router(router)
    await dp.start_polling(bot)
