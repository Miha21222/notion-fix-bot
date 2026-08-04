from importlib import import_module
from pathlib import Path

models = import_module("notion_fix_bot.models")
requests = import_module("notion_fix_bot.requests")
create_engine_and_session = models.create_engine_and_session
init_models = models.init_models
Repository = requests.Repository
decode_json_list = requests.decode_json_list


async def test_request_requires_answer_before_completion(tmp_path: Path) -> None:
    database_path = (tmp_path / "test.db").as_posix()
    engine, session_factory = create_engine_and_session(f"sqlite+aiosqlite:///{database_path}")
    await init_models(engine)
    repository = Repository(session_factory)

    user = await repository.register_user(
        tg_id=123,
        username="tester",
        full_name="Иван Иванов",
        phone_number="+79990000000",
    )
    item = await repository.create_request(
        user_id=user.id,
        urgency=5,
        importance=4,
        change_type="fix",
        description="Исправить заголовок страницы",
        screenshot_file_ids=["file-1", "file-2"],
    )
    await repository.set_pending_message_ids(item.id, [10, 11, 12])

    assert await repository.claim_answered_request(item.id) is None
    answering = await repository.claim_request_for_answer(item.id)
    assert answering is not None
    assert answering.user.tg_id == 123
    assert decode_json_list(answering.screenshot_file_ids) == ["file-1", "file-2"]
    assert await repository.claim_request_for_answer(item.id) is None

    answer = await repository.save_answer(
        request_id=item.id,
        text="Исправление готово",
        image_file_id="answer-image",
        answered_by_tg_id=456,
        answered_by_name="Администратор",
        reply_message_id=13,
        admin_message_ids=[14, 15],
    )
    assert answer.reply_message_id == 13
    assert decode_json_list(answer.admin_message_ids) == [14, 15]

    claimed = await repository.claim_answered_request(item.id)
    assert claimed is not None
    assert claimed.answer is not None
    assert claimed.answer.text == "Исправление готово"
    assert claimed.answer.image_file_id == "answer-image"
    assert await repository.claim_answered_request(item.id) is None

    await repository.complete_request(item.id, 456, "Администратор")
    assert await repository.claim_answered_request(item.id) is None

    await engine.dispose()


def test_decode_json_list_handles_corrupt_data() -> None:
    assert decode_json_list(None) == []
    assert decode_json_list("not-json") == []
    assert decode_json_list('{"not": "a list"}') == []
