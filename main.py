import asyncio
import logging

logging.basicConfig(level=logging.INFO)


async def run_telegram():
    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from config import BOT_TOKEN
    from handlers import router

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


async def run_vk():
    from config import VK_TOKEN
    from vk_bot import create_vk_bot

    bot = create_vk_bot(VK_TOKEN)
    await bot.run_polling()


async def _run_isolated(name: str, coro_factory):
    """Запускает бота так, чтобы падение одного не останавливало остальных."""
    try:
        await coro_factory()
    except asyncio.CancelledError:
        raise
    except Exception:
        logging.exception(
            "Бот %s остановился с ошибкой; остальные боты продолжают работу", name
        )


async def main():
    from config import BOT_TOKEN, VK_TOKEN

    tasks = []
    if BOT_TOKEN:
        tasks.append(_run_isolated("telegram", run_telegram))
    if VK_TOKEN:
        tasks.append(_run_isolated("vk", run_vk))

    if not tasks:
        raise RuntimeError("Не заданы BOT_TOKEN и VK_TOKEN — нечего запускать.")

    logging.info("Запуск: telegram=%s, vk=%s", bool(BOT_TOKEN), bool(VK_TOKEN))
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
