from importlib import import_module
from types import SimpleNamespace
from unittest.mock import AsyncMock

config = import_module("notion_fix_bot.config")
models = import_module("notion_fix_bot.models")
publisher = import_module("notion_fix_bot.publisher")
ChangeRequest = models.ChangeRequest
RequestPublisher = publisher.RequestPublisher
Settings = config.Settings
User = models.User
format_request = publisher.format_request


def test_format_request_is_russian_and_escapes_html() -> None:
    user = User(
        id=1,
        tg_id=123,
        username="ivan<script>",
        full_name="Иван <Иванов>",
        phone_number="+7999&000",
    )
    item = ChangeRequest(
        id=7,
        user_id=1,
        urgency=5,
        importance=3,
        change_type="feature",
        description="Добавить <новый> блок & кнопку",
        screenshot_file_ids="[]",
    )

    text = format_request(item, user)

    assert "Новая заявка" in text
    assert "Номер:</b> #7" in text
    assert "Новая функция" in text
    assert "&lt;Иванов&gt;" in text
    assert "&lt;новый&gt;" in text
    assert "<script>" not in text


def test_closed_request_contains_executor() -> None:
    user = User(
        id=1,
        tg_id=123,
        full_name="Иван Иванов",
        phone_number="+79990000000",
    )
    item = ChangeRequest(
        id=8,
        user_id=1,
        urgency=1,
        importance=2,
        change_type="fix",
        description="Исправить опечатку",
        screenshot_file_ids="[]",
    )

    text = format_request(item, user, closed_by="Пётр")

    assert "Заявка выполнена" in text
    assert "Выполнил(а):</b> Пётр" in text


async def test_pending_request_is_one_captioned_screenshot_album() -> None:
    bot = SimpleNamespace(
        send_message=AsyncMock(return_value=SimpleNamespace(message_id=12)),
        send_photo=AsyncMock(),
        send_media_group=AsyncMock(
            return_value=[SimpleNamespace(message_id=10), SimpleNamespace(message_id=11)]
        ),
    )
    service = RequestPublisher(
        bot,
        Settings(
            bot_token="token",
            database_url="sqlite+aiosqlite://",
            target_chat_id=-1001,
            pending_topic_id=3,
            closed_topic_id=5,
        ),
    )
    user = User(
        id=1,
        tg_id=123,
        username="ivan",
        full_name="Иван Иванов",
        phone_number="+79990000000",
    )
    item = ChangeRequest(
        id=9,
        user_id=1,
        urgency=5,
        importance=4,
        change_type="fix",
        description="Исправить заголовок страницы",
        screenshot_file_ids='["file-1", "file-2"]',
    )

    message_ids = await service.publish_pending(item, user)

    assert message_ids == [10, 11, 12]
    assert bot.send_message.await_args.kwargs["text"] == "Управление заявкой #9"
    assert bot.send_message.await_args.kwargs["reply_markup"] is not None
    media = bot.send_media_group.await_args.kwargs["media"]
    assert [photo.media for photo in media] == ["file-1", "file-2"]
    assert "Исправить заголовок страницы" in media[0].caption
    assert media[1].caption is None


async def test_pending_request_without_screenshots_is_sent_as_text() -> None:
    bot = SimpleNamespace(
        send_message=AsyncMock(
            side_effect=[
                SimpleNamespace(message_id=10),
                SimpleNamespace(message_id=11),
            ]
        ),
        send_photo=AsyncMock(),
        send_media_group=AsyncMock(),
    )
    service = RequestPublisher(
        bot,
        Settings(
            bot_token="token",
            database_url="sqlite+aiosqlite://",
            target_chat_id=-1001,
            pending_topic_id=3,
            closed_topic_id=5,
        ),
    )
    user = User(
        id=1,
        tg_id=123,
        username="ivan",
        full_name="Иван Иванов",
        phone_number="+79990000000",
    )
    item = ChangeRequest(
        id=10,
        user_id=1,
        urgency=3,
        importance=4,
        change_type="feature",
        description="Добавить новый раздел",
        screenshot_file_ids="[]",
    )

    message_ids = await service.publish_pending(item, user)

    assert message_ids == [10, 11]
    request_call = bot.send_message.await_args_list[0]
    assert "Добавить новый раздел" in request_call.kwargs["text"]
    assert request_call.kwargs["parse_mode"] == "HTML"
    assert bot.send_photo.await_count == 0
    assert bot.send_media_group.await_count == 0
