import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import SimpleEventIsolation

from .config import Settings
from .handler import router
from .models import create_engine_and_session, init_models
from .publisher import RequestPublisher
from .requests import Repository

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    settings = Settings.from_env()
    engine, session_factory = create_engine_and_session(settings.database_url)
    await init_models(engine)

    bot = Bot(settings.bot_token)
    dispatcher = Dispatcher(events_isolation=SimpleEventIsolation())
    dispatcher.include_router(router)
    repository = Repository(session_factory)
    publisher = RequestPublisher(bot, settings)

    logger.info("Бот запущен")
    try:
        await dispatcher.start_polling(
            bot,
            repository=repository,
            publisher=publisher,
        )
    finally:
        await bot.session.close()
        await engine.dispose()
        logger.info("Бот остановлен")


def cli() -> None:
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановка по команде пользователя")


if __name__ == "__main__":
    cli()
