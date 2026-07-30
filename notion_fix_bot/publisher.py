import html
import logging
from collections.abc import Sequence

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InputMediaPhoto, MediaUnion, Message, ReplyParameters

from . import config
from .keyboards import answer_keyboard, complete_keyboard
from .models import ChangeRequest, RequestAnswer, User
from .requests import decode_json_list

logger = logging.getLogger(__name__)

TYPE_LABELS = {"fix": "🐞 Исправление", "feature": "✨ Новая функция"}


def request_hashtag(request_id: int) -> str:
    return f"#request_{request_id}"


def format_request(item: ChangeRequest, user: User, *, closed_by: str | None = None) -> str:
    username = f"@{html.escape(user.username)}" if user.username else "не указан"
    status = "✅ <b>Заявка выполнена</b>" if closed_by else "📥 <b>Новая заявка</b>"
    lines = [
        status,
        f"<b>Заявка:</b> {request_hashtag(item.id)}",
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


def format_answer(answer_text: str, answered_by: str, request_id: int) -> str:
    return "\n".join(
        [
            f"💬 <b>Ответ на {request_hashtag(request_id)}</b>",
            f"<b>Ответил(а):</b> {html.escape(answered_by)}",
            "",
            html.escape(answer_text),
        ]
    )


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
                text=f"Управление {request_hashtag(item.id)}",
                reply_markup=answer_keyboard(item.id),
            )
        except TelegramAPIError:
            await self.delete_pending([message.message_id for message in messages])
            raise
        return [message.message_id for message in messages] + [controls.message_id]

    async def publish_answer(
        self,
        item: ChangeRequest,
        answer_text: str,
        image_file_id: str | None,
        answered_by: str,
        reply_to_message_id: int,
    ) -> Message:
        text = format_answer(answer_text, answered_by, item.id)
        reply_parameters = ReplyParameters(message_id=reply_to_message_id)
        if image_file_id:
            return await self._bot.send_photo(
                chat_id=self._settings.target_chat_id,
                message_thread_id=self._settings.pending_topic_id,
                photo=image_file_id,
                caption=text,
                parse_mode="HTML",
                reply_parameters=reply_parameters,
                reply_markup=complete_keyboard(item.id),
            )
        return await self._bot.send_message(
            chat_id=self._settings.target_chat_id,
            message_thread_id=self._settings.pending_topic_id,
            text=text,
            parse_mode="HTML",
            reply_parameters=reply_parameters,
            reply_markup=complete_keyboard(item.id),
        )

    async def enable_complete(self, request_id: int, control_message_id: int) -> None:
        await self._bot.edit_message_reply_markup(
            chat_id=self._settings.target_chat_id,
            message_id=control_message_id,
            reply_markup=complete_keyboard(request_id),
        )

    async def restore_answer(self, request_id: int, control_message_id: int) -> None:
        await self._bot.edit_message_reply_markup(
            chat_id=self._settings.target_chat_id,
            message_id=control_message_id,
            reply_markup=answer_keyboard(request_id),
        )

    async def publish_closed(
        self,
        item: ChangeRequest,
        user: User,
        completed_by: str,
    ) -> None:
        screenshots = [str(value) for value in decode_json_list(item.screenshot_file_ids)]
        request_messages = await self._send_screenshots(
            screenshots,
            self._settings.closed_topic_id,
            caption=format_request(item, user, closed_by=completed_by),
        )
        if item.answer is not None:
            await self._publish_archived_answer(item, item.answer, request_messages[0].message_id)

    async def _publish_archived_answer(
        self,
        item: ChangeRequest,
        answer: RequestAnswer,
        reply_to_message_id: int,
    ) -> Message:
        text = format_answer(answer.text, answer.answered_by_name, item.id)
        reply_parameters = ReplyParameters(message_id=reply_to_message_id)
        if answer.image_file_id:
            return await self._bot.send_photo(
                chat_id=self._settings.target_chat_id,
                message_thread_id=self._settings.closed_topic_id,
                photo=answer.image_file_id,
                caption=text,
                parse_mode="HTML",
                reply_parameters=reply_parameters,
            )
        return await self._bot.send_message(
            chat_id=self._settings.target_chat_id,
            message_thread_id=self._settings.closed_topic_id,
            text=text,
            parse_mode="HTML",
            reply_parameters=reply_parameters,
        )

    def is_pending_message(self, message: Message) -> bool:
        return (
            message.chat.id == self._settings.target_chat_id
            and message.message_thread_id == self._settings.pending_topic_id
        )

    async def notify_completed(
        self,
        user_tg_id: int,
        request_id: int,
        answer_text: str,
    ) -> None:
        try:
            await self._bot.send_message(
                chat_id=user_tg_id,
                text=(
                    f"✅ Ваша заявка {request_hashtag(request_id)} выполнена.\n\n"
                    f"Ответ:\n{answer_text}"
                ),
            )
        except TelegramAPIError:
            logger.info("Не удалось уведомить пользователя %s", user_tg_id)

    async def delete_pending(self, message_ids: Sequence[int]) -> None:
        for start in range(0, len(message_ids), 100):
            await self._bot.delete_messages(
                chat_id=self._settings.target_chat_id,
                message_ids=list(message_ids[start : start + 100]),
            )

    async def delete_message(self, message_id: int) -> None:
        await self._bot.delete_message(
            chat_id=self._settings.target_chat_id,
            message_id=message_id,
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
