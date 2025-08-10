# Імпортуємо необхідні бібліотеки
import asyncio
import logging
import random
import os
import aiohttp
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Message, CallbackQuery, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.filters import CommandStart
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiohttp import web

# --- Налаштування для Render та вебхука ---
# Отримуємо токен та URL із змінних оточення Render
BOT_TOKEN = os.environ.get("BOT_TOKEN")
WEBHOOK_HOST = os.environ.get("WEBHOOK_HOST")

# Перевірка наявності токенів та URL
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не встановлено у змінних оточення Render.")
if not WEBHOOK_HOST:
    raise ValueError("WEBHOOK_HOST не встановлено у змінних оточення Render.")

WEBHOOK_URL = f"{WEBHOOK_HOST}/"

# Логи для відстеження подій
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger(__name__)

# Ініціалізація бота та диспетчера
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()

# --- Стани гри ---
class GameStates(StatesGroup):
    bot_guessing = State()  # Бот вгадує число користувача
    user_guessing = State() # Користувач вгадує число бота

# --- Рекорди (зберігаємо в пам'яті) ---
records = {
    "guess_human": {"attempts": float("inf"), "username": "Немає"},
    "guess_bot": {"attempts": float("inf"), "username": "Немає"}
}

# --- Клавіатури ---
def get_start_keyboard():
    """Створює клавіатуру для вибору режиму гри."""
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="🤖 Бот вгадує моє число"))
    builder.add(KeyboardButton(text="👤 Я вгадую число бота"))
    builder.add(KeyboardButton(text="🏆 Переглянути рекорди"))
    return builder.as_markup(resize_keyboard=True)

def get_feedback_keyboard(guess):
    """Створює інлайн-клавіатуру для підказки боту."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬆️ Вище", callback_data=f"higher_{guess}")],
        [InlineKeyboardButton(text="⬇️ Нижче", callback_data=f"lower_{guess}")],
        [InlineKeyboardButton(text="✅ Вгадав", callback_data=f"correct_{guess}")]
    ])

# --- Обробники команд та повідомлень ---

@router.message(CommandStart())
async def start_command(message: Message, state: FSMContext):
    """Обробник команди /start. Починає гру та очищає стан."""
    logger.info(f"Користувач @{message.from_user.username} почав гру.")
    await state.clear()
    await message.answer("🎮 Обери режим гри:", reply_markup=get_start_keyboard())

@router.message(lambda m: m.text in ["🤖 Бот вгадує моє число", "👤 Я вгадую число бота", "🏆 Переглянути рекорди"])
async def handle_mode(message: Message, state: FSMContext):
    """Обробник для вибору режиму гри з клавіатури."""
    username = message.from_user.username or message.from_user.first_name

    if message.text == "🏆 Переглянути рекорди":
        record_human = "🤖 Бот вгадав за нескінченність спроб. 🏅 "
        record_bot = "👤 Ви вгадали за нескінченність спроб.   "
        
        if records["guess_human"]["attempts"] != float("inf"):
            record_human = f"🤖 Бот вгадав за {records['guess_human']['attempts']} спроб. 🏅 @{records['guess_human']['username']}"
        if records["guess_bot"]["attempts"] != float("inf"):
            record_bot = f"👤 Ви вгадали за {records['guess_bot']['attempts']} спроб. 🏅 @{records['guess_bot']['username']}"
        
        await message.answer(f"🏆 Рекорди\n{record_human}\n{record_bot}")
        return

    if message.text == "🤖 Бот вгадує моє число":
        logger.info(f"Режим: Бот вгадує число користувача (@{username}).")
        await state.set_state(GameStates.bot_guessing)
        await state.update_data(min_val=1, max_val=100, attempts=0)
        await make_bot_guess(message, state)

    elif message.text == "👤 Я вгадую число бота":
        number = random.randint(1, 100)
        logger.info(f"Режим: Користувач @{username} вгадує число {number}.")
        await state.set_state(GameStates.user_guessing)
        await state.update_data(number=number, attempts=0)
        await message.answer("🔢 Я загадав число від 1 до 100. Спробуй вгадати!")

# --- Логіка: бот вгадує число ---
async def make_bot_guess(message_or_callback, state: FSMContext):
    """Логіка для вгадування числа ботом за допомогою бінарного пошуку."""
    data = await state.get_data()
    min_val = data["min_val"]
    max_val = data["max_val"]
    attempts = data["attempts"] + 1

    guess = (min_val + max_val) // 2
    
    await state.update_data(attempts=attempts)
    await state.update_data(guess=guess)

    logger.info(f"Спроба #{attempts}: бот припустив число {guess}. Діапазон: {min_val}-{max_val}")

    text = f"🤔 Спроба #{attempts}: {guess}\n📌 Натисни кнопку:"
    if isinstance(message_or_callback, Message):
        await message_or_callback.answer(text, reply_markup=get_feedback_keyboard(guess))
    else:
        await message_or_callback.message.edit_text(text, reply_markup=get_feedback_keyboard(guess))

@router.callback_query(lambda c: c.data.startswith(("higher_", "lower_", "correct_")), GameStates.bot_guessing)
async def process_feedback(callback: CallbackQuery, state: FSMContext):
    """Обробник зворотного зв'язку від користувача."""
    await callback.answer()
    
    username = callback.from_user.username or callback.from_user.first_name
    data = await state.get_data()
    action, guess_str = callback.data.split("_")
    guess = int(guess_str)

    min_val = data["min_val"]
    max_val = data["max_val"]

    if action == "higher":
        min_val = guess + 1
        logger.info(f"Відповідь користувача: Число більше {guess}")
    elif action == "lower":
        max_val = guess - 1
        logger.info(f"Відповідь користувача: Число менше {guess}")
    elif action == "correct":
        attempts = data["attempts"]
        await callback.message.edit_text(f"🎉 Я вгадав ваше число {guess} за {attempts} спроб!")
        if attempts < records["guess_human"]["attempts"]:
            records["guess_human"] = {"attempts": attempts, "username": username}
            logger.info(f"🏆 Новий рекорд: бот вгадав за {attempts} спроб (@{username})")
        await state.clear()
        return

    if min_val > max_val:
        await callback.message.edit_text("⚠️ Схоже, ви мене заплутали 😅 Почніть нову гру через /start", reply_markup=get_start_keyboard())
        logger.warning(f"Діапазон вийшов за межі — гра завершена.")
        await state.clear()
        return

    await state.update_data(min_val=min_val, max_val=max_val)
    await make_bot_guess(callback, state)

# --- Логіка: користувач вгадує число ---
@router.message(lambda m: m.text and m.text.isdigit(), GameStates.user_guessing)
async def process_user_guess(message: Message, state: FSMContext):
    """Обробник спроб користувача вгадати число."""
    username = message.from_user.username or message.from_user.first_name
    data = await state.get_data()
    number = data["number"]
    attempts = data["attempts"] + 1
    await state.update_data(attempts=attempts)

    try:
        guess = int(message.text)
    except ValueError:
        await message.answer("⚠️ Будь ласка, введіть ціле число.")
        return

    logger.info(f"Спроба #{attempts}: користувач @{username} ввів {guess}.")

    if guess == number:
        await message.answer(f"🎉 Ви вгадали число {number} за {attempts} спроб!", reply_markup=get_start_keyboard())
        if attempts < records["guess_bot"]["attempts"]:
            records["guess_bot"] = {"attempts": attempts, "username": username}
            logger.info(f"🏆 Новий рекорд: користувач @{username} вгадав за {attempts} спроб.")
        await state.clear()
    elif guess < number:
        await message.answer("⬆️ Моє число більше!")
    else:
        await message.answer("⬇️ Моє число менше!")

# --- Некоректний ввід ---
@router.message()
async def invalid_input(message: Message, state: FSMContext):
    """Обробник некоректного вводу, коли користувач не в грі."""
    current_state = await state.get_state()
    if current_state:
        await message.answer("⚠️ Будь ласка, дотримуйтесь правил гри: або число, або натискайте кнопки.")
    else:
        await message.answer("⚠️ Будь ласка, оберіть режим через /start або за допомогою кнопок.", reply_markup=get_start_keyboard())

# --- Вебсервер для обробки вебхуків ---
async def on_startup(app):
    """Дія при запуску сервера."""
    logger.info("🚀 Запускаю бота на Render...")
    webhook_info = await bot.get_webhook_info()
    if webhook_info.url != WEBHOOK_URL:
        # Встановлюємо вебхук, якщо він ще не встановлений
        await bot.set_webhook(url=WEBHOOK_URL)
        logger.info(f"Вебхук встановлено на {WEBHOOK_URL}.")

async def on_shutdown(app):
    """Дія при завершенні роботи сервера."""
    logger.info("👋 Завершую роботу бота...")
    await bot.delete_webhook()
    
async def handle_telegram_updates(request):
    """Обробник POST-запитів від Telegram API."""
    if request.match_info.get('token') == bot.token:
        request_data = await request.json()
        telegram_update = dp.update.json_loads(request_data)
        asyncio.create_task(dp._process_update(bot, telegram_update))
        return web.Response(text='OK')
    else:
        return web.Response(text='Unauthorized', status=401)

def main():
    """Основна функція для запуску веб-сервера."""
    dp.include_router(router)
    app = web.Application()
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.router.add_post(f'/{bot.token}', handle_telegram_updates)
    web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))

if __name__ == "__main__":
    main()