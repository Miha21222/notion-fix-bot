from importlib import import_module
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.types import ReplyKeyboardRemove

handler = import_module("notion_fix_bot.handler")
_request_id = handler._request_id
_scale_value = handler._scale_value


def test_scale_value_accepts_only_values_from_one_to_five() -> None:
    assert _scale_value("urgency:1") == 1
    assert _scale_value("importance:5") == 5
    assert _scale_value("urgency:0") is None
    assert _scale_value("urgency:6") is None
    assert _scale_value("urgency:nope") is None
    assert _scale_value(None) is None


def test_request_id_accepts_only_positive_integer() -> None:
    assert _request_id("complete:42") == 42
    assert _request_id("complete:0") is None
    assert _request_id("complete:nope") is None


async def test_registration_extracts_profile_data_from_telegram() -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(
            id=123,
            username="ivan",
            full_name="Иван Иванов",
        ),
        contact=SimpleNamespace(user_id=123, phone_number="+79990000000"),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock())
    repository = SimpleNamespace(register_user=AsyncMock())

    await handler.registration_phone(message, state, repository)

    repository.register_user.assert_awaited_once_with(
        tg_id=123,
        username="ivan",
        full_name="Иван Иванов",
        phone_number="+79990000000",
    )
    state.clear.assert_awaited_once_with()


async def test_starting_form_removes_default_menu_button() -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock(), set_state=AsyncMock())
    repository = SimpleNamespace(get_user=AsyncMock(return_value=SimpleNamespace(id=1)))

    await handler.request_start(message, state, repository)

    first_reply_markup = message.answer.await_args_list[0].kwargs["reply_markup"]
    assert isinstance(first_reply_markup, ReplyKeyboardRemove)
    assert message.answer.await_count == 2


def test_initial_screenshot_keyboard_only_has_skip_button() -> None:
    callback_data = [
        button.callback_data
        for row in handler.kb.screenshots_skip_keyboard.inline_keyboard
        for button in row
    ]

    assert callback_data == ["screens:skip"]


def test_screenshot_done_keyboard_only_appears_after_upload() -> None:
    callback_data = [
        button.callback_data
        for row in handler.kb.screenshots_done_keyboard.inline_keyboard
        for button in row
    ]

    assert callback_data == ["screens:done"]


async def test_screenshots_can_be_skipped() -> None:
    callback = SimpleNamespace(message=None, answer=AsyncMock())
    state = SimpleNamespace(update_data=AsyncMock(), set_state=AsyncMock())

    await handler.screenshots_skipped(callback, state)

    state.update_data.assert_awaited_once_with(screenshots=[])
    state.set_state.assert_awaited_once_with(handler.RequestForm.description)
    callback.answer.assert_awaited_once_with()
