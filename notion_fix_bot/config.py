import os
from dataclasses import dataclass

from dotenv import load_dotenv


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as error:
        raise RuntimeError(f"Переменная окружения {name} должна быть целым числом") from error


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    database_url: str
    target_chat_id: int
    pending_topic_id: int
    closed_topic_id: int

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError("Переменная окружения BOT_TOKEN не задана")

        return cls(
            bot_token=token,
            database_url=os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./notion_fix.db"),
            target_chat_id=_env_int("TARGET_CHAT_ID", -1004222168262),
            pending_topic_id=_env_int("PENDING_TOPIC_ID", 3),
            closed_topic_id=_env_int("CLOSED_TOPIC_ID", 5),
        )
