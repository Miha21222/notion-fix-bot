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
    assert _request_id("answer:42") == 42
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
    bot = SimpleNamespace(delete_message=AsyncMock())
    message = SimpleNamespace(
        message_id=1,
        chat=SimpleNamespace(id=123),
        bot=bot,
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(
            side_effect=[
                SimpleNamespace(message_id=2),
                SimpleNamespace(message_id=3),
            ]
        ),
    )
    state = SimpleNamespace(
        clear=AsyncMock(),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
    )
    repository = SimpleNamespace(get_user=AsyncMock(return_value=SimpleNamespace(id=1)))

    await handler.request_start(message, state, repository)

    first_reply_markup = message.answer.await_args_list[0].kwargs["reply_markup"]
    assert isinstance(first_reply_markup, ReplyKeyboardRemove)
    assert state.update_data.await_args_list[0].kwargs == {"max_step": 1}
    assert state.update_data.await_args_list[1].kwargs == {"form_prompt_message_id": 3}
    assert [call.kwargs["message_id"] for call in bot.delete_message.await_args_list] == [2]
    assert message.answer.await_count == 2


def test_screenshot_keyboards_include_back_navigation() -> None:
    initial_data = [
        button.callback_data
        for row in handler.kb.screenshots_skip_keyboard.inline_keyboard
        for button in row
    ]
    uploaded_data = [
        button.callback_data
        for row in handler.kb.screenshots_done_keyboard.inline_keyboard
        for button in row
    ]

    assert initial_data == ["screens:skip", "nav:3"]
    assert uploaded_data == ["screens:done", "screens:clear", "nav:3"]


def test_forward_navigation_only_appears_for_revisited_steps() -> None:
    first_visit = handler.kb.scale_keyboard("importance", 2, can_next=False)
    revisit = handler.kb.scale_keyboard("importance", 2, can_next=True)

    first_callbacks = [
        button.callback_data for row in first_visit.inline_keyboard for button in row
    ]
    revisit_callbacks = [button.callback_data for row in revisit.inline_keyboard for button in row]

    assert "nav:3" not in first_callbacks
    assert "nav:3" in revisit_callbacks
    assert "nav:1" in first_callbacks


async def test_screenshots_can_be_skipped_and_advance_to_description() -> None:
    callback = SimpleNamespace(message=None, answer=AsyncMock())
    state = SimpleNamespace(
        update_data=AsyncMock(),
        set_state=AsyncMock(),
        get_data=AsyncMock(return_value={"max_step": 4, "screenshots": []}),
    )

    await handler.screenshots_skipped(callback, state)

    assert state.update_data.await_args_list[0].kwargs == {"screenshots": []}
    assert state.update_data.await_args_list[1].kwargs == {"max_step": 5}
    callback.answer.assert_awaited_once_with()


async def test_screenshot_upload_replaces_prior_bot_prompt_without_deleting_user_upload() -> None:
    bot = SimpleNamespace(delete_message=AsyncMock(), edit_message_text=AsyncMock())
    message = SimpleNamespace(
        message_id=20,
        chat=SimpleNamespace(id=123),
        bot=bot,
        photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id="large")],
        answer=AsyncMock(return_value=SimpleNamespace(message_id=21)),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(
            side_effect=[
                {"screenshots": [], "max_step": 4, "form_prompt_message_id": 10},
                {
                    "screenshots": ["large"],
                    "max_step": 4,
                    "form_prompt_message_id": 10,
                },
                {"form_prompt_message_id": 10},
            ]
        ),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
    )

    await handler.screenshot_received(message, state)

    bot.delete_message.assert_awaited_once_with(chat_id=123, message_id=10)
    bot.edit_message_text.assert_not_awaited()
    assert "1/20" in message.answer.await_args.args[0]
    assert state.update_data.await_args_list[-1].args == ({"form_prompt_message_id": 21},)


async def test_answer_text_reuses_prompt_without_deleting_user_input() -> None:
    bot = SimpleNamespace(delete_message=AsyncMock(), edit_message_text=AsyncMock())
    message = SimpleNamespace(
        message_id=20,
        chat=SimpleNamespace(id=-1001),
        bot=bot,
        text="Исправление готово",
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"answer_prompt_message_id": 10}),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
    )

    await handler.answer_text_received(message, state)

    bot.delete_message.assert_not_awaited()
    assert bot.edit_message_text.await_args.kwargs["message_id"] == 10
    assert "изображение" in bot.edit_message_text.await_args.kwargs["text"]
    message.answer.assert_not_awaited()


async def test_finalized_answer_cleans_only_bot_prompt_and_old_control() -> None:
    bot = SimpleNamespace(delete_message=AsyncMock())
    message = SimpleNamespace(
        message_id=20,
        chat=SimpleNamespace(id=-1001),
        bot=bot,
        answer=AsyncMock(),
    )
    responder = SimpleNamespace(id=456, full_name="Администратор")
    state = SimpleNamespace(
        get_data=AsyncMock(
            return_value={
                "answer_request_id": 7,
                "answer_control_message_id": 11,
                "answer_reply_to_message_id": 10,
                "answer_prompt_message_id": 12,
                "answer_text": "Исправление готово",
                "answer_text_message_id": 19,
            }
        ),
        clear=AsyncMock(),
    )
    item = SimpleNamespace(id=7)
    repository = SimpleNamespace(
        claim_request_for_answer=AsyncMock(return_value=item),
        save_answer=AsyncMock(),
        release_answer=AsyncMock(),
    )
    publisher = SimpleNamespace(
        publish_answer=AsyncMock(return_value=SimpleNamespace(message_id=30)),
        delete_message=AsyncMock(),
    )

    await handler._finalize_answer(
        message,
        responder,
        state,
        repository,
        publisher,
        image_file_id="image-id",
        admin_image_message_id=20,
    )

    publisher.delete_message.assert_awaited_once_with(11)
    assert repository.save_answer.await_args.kwargs["admin_message_ids"] == [19, 20]
    assert [call.kwargs["message_id"] for call in bot.delete_message.await_args_list] == [12]
    state.clear.assert_awaited_once_with()
    message.answer.assert_not_awaited()


async def test_completion_cleans_linked_admin_response_messages(monkeypatch) -> None:
    monkeypatch.setattr(handler, "Message", SimpleNamespace)
    message = SimpleNamespace(message_id=30, chat=SimpleNamespace(id=-1001), message_thread_id=3)
    callback = SimpleNamespace(
        data="complete:7",
        message=message,
        from_user=SimpleNamespace(id=456, full_name="Администратор"),
        answer=AsyncMock(),
    )
    answer = SimpleNamespace(
        reply_message_id=30,
        admin_message_ids="[19, 20]",
        text="Исправление готово",
        image_file_id="answer-image",
    )
    item = SimpleNamespace(
        id=7,
        answer=answer,
        user=SimpleNamespace(tg_id=123),
        pending_message_ids="[10]",
    )
    repository = SimpleNamespace(
        claim_answered_request=AsyncMock(return_value=item),
        complete_request=AsyncMock(),
    )
    publisher = SimpleNamespace(
        is_pending_message=lambda _: True,
        publish_closed=AsyncMock(),
        delete_pending=AsyncMock(),
        notify_completed=AsyncMock(),
    )

    await handler.complete_request(callback, repository, publisher)

    publisher.delete_pending.assert_awaited_once_with([10, 30, 19, 20])
    publisher.notify_completed.assert_awaited_once_with(
        123, 7, "Исправление готово", "answer-image"
    )


async def test_answer_navigation_preserves_text_and_moves_between_steps(monkeypatch) -> None:
    monkeypatch.setattr(handler, "Message", SimpleNamespace)
    bot = SimpleNamespace(edit_message_text=AsyncMock())
    message = SimpleNamespace(chat=SimpleNamespace(id=-1001), bot=bot, answer=AsyncMock())
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    state = SimpleNamespace(
        get_data=AsyncMock(
            side_effect=[
                {"answer_text": "Исправление готово", "answer_prompt_message_id": 10},
                {"answer_text": "Исправление готово", "answer_prompt_message_id": 10},
                {"answer_text": "Исправление готово", "answer_prompt_message_id": 10},
                {"answer_text": "Исправление готово", "answer_prompt_message_id": 10},
            ]
        ),
        set_state=AsyncMock(),
    )

    await handler.answer_navigate_to_text(callback, state)
    await handler.answer_navigate_to_image(callback, state)

    assert state.set_state.await_args_list[0].args == (handler.AnswerForm.text,)
    assert state.set_state.await_args_list[1].args == (handler.AnswerForm.image,)
    first_markup = bot.edit_message_text.await_args_list[0].kwargs["reply_markup"]
    assert first_markup.inline_keyboard[0][0].callback_data == "answer-nav:image"
    assert "Исправление готово" in bot.edit_message_text.await_args_list[0].kwargs["text"]
    second_markup = bot.edit_message_text.await_args_list[1].kwargs["reply_markup"]
    assert second_markup.inline_keyboard[1][0].callback_data == "answer-nav:text"


async def test_answer_cancel_removes_only_bot_prompt(monkeypatch) -> None:
    monkeypatch.setattr(handler, "Message", SimpleNamespace)
    bot = SimpleNamespace(delete_message=AsyncMock())
    message = SimpleNamespace(chat=SimpleNamespace(id=-1001), bot=bot)
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"answer_prompt_message_id": 10}),
        clear=AsyncMock(),
    )

    await handler.answer_cancelled(callback, state)

    bot.delete_message.assert_awaited_once_with(chat_id=-1001, message_id=10)
    state.clear.assert_awaited_once_with()
    callback.answer.assert_awaited_once_with("Ответ отменён")


async def test_navigation_rejects_skipping_an_unvisited_step() -> None:
    callback = SimpleNamespace(data="nav:3", message=None, answer=AsyncMock())
    state = SimpleNamespace(
        get_state=AsyncMock(return_value=handler.RequestForm.importance.state),
        get_data=AsyncMock(return_value={"max_step": 2, "importance": 4}),
    )

    await handler.navigate_form(callback, state)

    callback.answer.assert_awaited_once_with("Сначала заполните текущий шаг", show_alert=True)
