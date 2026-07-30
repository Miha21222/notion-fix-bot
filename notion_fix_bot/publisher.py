import html
import logging
from collections.abc import Sequence

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InputMediaPhoto, MediaUnion, Message

from . import config
from .keyboards import complete_keyboard
from .models import ChangeRequest, User
from .requests import decode_json_list

logger = logging.getLogger(__name__)

TYPE_LABELS = {"fix": "🐞 Исправление", "feature": "✨ Новая функция"}


def format_request(item: ChangeRequest, user: User, *, closed_by: str | None = None) -> str:
    username = f"@{html.escape(user.username)}" if user.username else "не указан"
    status = "✅ <b>Заявка выполнена</b>" if closed_by else "📥 <b>Новая заявка</b>"
    lines = [
        status,
        f"<b>Номер:</b> #{item.id}",
        f"<b>Автор:</b> {html.escape(user.full_name)} ({username})",
        f"<b>Telegram ID:</b> <code>{user.tg_id}</code>",
        f"<b>Телефон:</b> <code>{html.escape(user.phone_number)}</code>",
        f"<b>Срочность:</b> {item.urgency}/5",
        f"<b>Важность:</b> {item.importance}/5",
        f"<b>Тип:</b> {TYPE_LABELS.get(item.change_type, html.escape(item.change_type))}",
        "",
        "<b>Описание:</b>",
        html.escape(item.description),
    ]
    if closed_by:
        lines.extend(["", f"<b>Выполнил(а):</b> {html.escape(closed_by)}"])
    return "\n".join(lines)


class RequestPublisher:
    def __init__(self, bot: Bot, settings: config.Settings) -> None:
        self._bot = bot
        self._settings = settings

    async def publish_pending(self, item: ChangeRequest, user: User) -> list[int]:
        screenshots = [str(value) for value in decode_json_list(item.screenshot_file_ids)]
        messages = await self._send_screenshots(
            screenshots,
            self._settings.pending_topic_id,
            caption=format_request(item, user),
        )
        try:
            controls = await self._bot.send_message(
                chat_id=self._settings.target_chat_id,
                message_thread_id=self._settings.pending_topic_id,
                text=f"Управление заявкой #{item.id}",
                reply_markup=complete_keyboard(item.id),
            )
        except TelegramAPIError:
            await self.delete_pending([message.message_id for message in messages])
            raise
        return [message.message_id for message in messages] + [controls.message_id]

    async def publish_closed(
        self,
        item: ChangeRequest,
        user: User,
        completed_by: str,
    ) -> None:
        screenshots = [str(value) for value in decode_json_list(item.screenshot_file_ids)]
        await self._send_screenshots(
            screenshots,
            self._settings.closed_topic_id,
            caption=format_request(item, user, closed_by=completed_by),
        )

    def is_pending_message(self, message: Message) -> bool:
        return (
            message.chat.id == self._settings.target_chat_id
            and message.message_thread_id == self._settings.pending_topic_id
        )

    async def notify_completed(self, user_tg_id: int, request_id: int) -> None:
        try:
            await self._bot.send_message(
                chat_id=user_tg_id,
                text=f"✅ Ваша заявка #{request_id} выполнена.",
            )
        except TelegramAPIError:
            logger.info("Не удалось уведомить пользователя %s", user_tg_id)

    async def delete_pending(self, message_ids: Sequence[int]) -> None:
        for start in range(0, len(message_ids), 100):
            await self._bot.delete_messages(
                chat_id=self._settings.target_chat_id,
                message_ids=list(message_ids[start : start + 100]),
            )

    async def _send_screenshots(
        self,
        screenshot_file_ids: Sequence[str],
        topic_id: int,
        *,
        caption: str,
    ) -> list[Message]:
        if not screenshot_file_ids:
            message = await self._bot.send_message(
                chat_id=self._settings.target_chat_id,
                message_thread_id=topic_id,
                text=caption,
                parse_mode="HTML",
            )
            return [message]

        sent: list[Message] = []
        for start in range(0, len(screenshot_file_ids), 10):
            chunk = screenshot_file_ids[start : start + 10]
            chunk_caption = caption if start == 0 else None
            if len(chunk) == 1:
                sent.append(
                    await self._bot.send_photo(
                        chat_id=self._settings.target_chat_id,
                        message_thread_id=topic_id,
                        photo=chunk[0],
                        caption=chunk_caption,
                        parse_mode="HTML" if chunk_caption else None,
                    )
                )
            elif chunk:
                media: list[MediaUnion] = [
                    InputMediaPhoto(
                        media=file_id,
                        caption=chunk_caption if index == 0 else None,
                        parse_mode="HTML" if index == 0 and chunk_caption else None,
                    )
                    for index, file_id in enumerate(chunk)
                ]
                chunk_messages = await self._bot.send_media_group(
                    chat_id=self._settings.target_chat_id,
                    message_thread_id=topic_id,
                    media=media,
                )
                sent.extend(chunk_messages)
        return sent
