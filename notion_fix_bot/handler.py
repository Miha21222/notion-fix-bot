import logging
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove, User
from sqlalchemy.exc import SQLAlchemyError

from . import keyboards as kb
from .publisher import RequestPublisher, request_hashtag
from .requests import Repository, decode_json_list
from .states import AnswerForm, Registration, RequestForm

router = Router()
logger = logging.getLogger(__name__)
DESCRIPTION_MAX_LENGTH = 500
ANSWER_MAX_LENGTH = 800

FORM_STATES: dict[int, State] = {
    1: RequestForm.urgency,
    2: RequestForm.importance,
    3: RequestForm.change_type,
    4: RequestForm.screenshots,
    5: RequestForm.description,
    6: RequestForm.review,
}
STATE_STEPS = {state.state: step for step, state in FORM_STATES.items()}


async def _show_start(message: Message, state: FSMContext, repository: Repository) -> None:
    if message.from_user is None:
        return
    data = await state.get_data()
    stale_ids: list[int] = []
    for key in ("form_prompt_message_id", "answer_prompt_message_id"):
        message_id = data.get(key)
        if isinstance(message_id, int):
            stale_ids.append(message_id)
    await _delete_messages(message, stale_ids)
    await state.clear()
    user = await repository.get_user(message.from_user.id)
    if user is None:
        await state.set_state(Registration.phone)
        await message.answer(
            "👋 Добро пожаловать!\n\n"
            "Чтобы начать, нажмите кнопку «📱 Поделиться номером» внизу. "
            "Имя и данные Telegram подтянутся автоматически — вручную ничего вводить не нужно.",
            reply_markup=kb.phone_menu,
        )
        return
    await message.answer(
        f"Здравствуйте, {user.full_name}! Здесь можно отправить заявку на изменение в Notion.",
        reply_markup=kb.main_menu,
    )


@router.message(CommandStart(), F.chat.type == "private")
async def start_handler(message: Message, state: FSMContext, repository: Repository) -> None:
    await _show_start(message, state, repository)


@router.message(F.text == kb.CANCEL_BUTTON, F.chat.type == "private")
async def cancel_handler(message: Message, state: FSMContext, repository: Repository) -> None:
    await _show_start(message, state, repository)


@router.message(Registration.phone, F.contact)
async def registration_phone(message: Message, state: FSMContext, repository: Repository) -> None:
    if message.from_user is None or message.contact is None:
        return
    if message.contact.user_id != message.from_user.id:
        await message.answer("Пожалуйста, отправьте именно свой номер кнопкой ниже.")
        return
    await repository.register_user(
        tg_id=message.from_user.id,
        username=message.from_user.username,
        full_name=message.from_user.full_name,
        phone_number=message.contact.phone_number,
    )
    await state.clear()
    await message.answer(
        "✅ Регистрация завершена!\n\n"
        "Нажмите «📝 Заполнить заявку» внизу, чтобы создать новую заявку.",
        reply_markup=kb.main_menu,
    )


@router.message(Registration.phone)
async def registration_phone_invalid(message: Message) -> None:
    await message.answer("Используйте кнопку «📱 Поделиться номером».")


@router.message(F.text == kb.MENU_BUTTON, F.chat.type == "private")
async def request_start(message: Message, state: FSMContext, repository: Repository) -> None:
    if message.from_user is None:
        return
    if await repository.get_user(message.from_user.id) is None:
        await _show_start(message, state, repository)
        return
    await state.clear()
    await state.update_data(max_step=1)
    await state.set_state(RequestForm.urgency)
    keyboard_removal = await message.answer(
        "Заполнение заявки начато. Всего будет 5 коротких шагов.",
        reply_markup=ReplyKeyboardRemove(),
    )
    prompt = await message.answer(
        "🟢 Шаг 1 из 5 — срочность\n\n"
        "Насколько быстро нужно внести изменение?\n"
        "1 — может подождать, 3 — желательно в ближайшее время, 5 — мешает работе прямо сейчас.\n\n"
        "👇 Нажмите подходящую цифру под этим сообщением.",
        reply_markup=kb.scale_keyboard("urgency", 1),
    )
    await state.update_data(form_prompt_message_id=prompt.message_id)
    await _delete_messages(message, [keyboard_removal.message_id])


@router.callback_query(RequestForm.urgency, F.data.startswith("urgency:"))
async def urgency_selected(callback: CallbackQuery, state: FSMContext) -> None:
    value = _scale_value(callback.data)
    if value is None:
        await callback.answer("Некорректное значение", show_alert=True)
        return
    await state.update_data(urgency=value)
    await _advance_form(callback, state, 2)


@router.callback_query(RequestForm.importance, F.data.startswith("importance:"))
async def importance_selected(callback: CallbackQuery, state: FSMContext) -> None:
    value = _scale_value(callback.data)
    if value is None:
        await callback.answer("Некорректное значение", show_alert=True)
        return
    await state.update_data(importance=value)
    await _advance_form(callback, state, 3)


@router.callback_query(RequestForm.change_type, F.data.startswith("type:"))
async def type_selected(callback: CallbackQuery, state: FSMContext) -> None:
    change_type = (callback.data or "").partition(":")[2]
    if change_type not in {"fix", "feature"}:
        await callback.answer("Некорректный тип", show_alert=True)
        return
    data = await state.get_data()
    updates: dict[str, Any] = {"change_type": change_type}
    if "screenshots" not in data:
        updates["screenshots"] = []
    await state.update_data(**updates)
    await _advance_form(callback, state, 4)


@router.message(RequestForm.screenshots, F.photo)
async def screenshot_received(message: Message, state: FSMContext) -> None:
    if not message.photo:
        return
    data = await state.get_data()
    screenshots = list(data.get("screenshots", []))
    if len(screenshots) >= 20:
        await _render_form_step(
            message,
            state,
            4,
            edit=False,
            replace_prompt=True,
            notice="Можно добавить не более 20 скриншотов.",
        )
        return
    screenshots.append(message.photo[-1].file_id)
    await state.update_data(screenshots=screenshots)
    await _render_form_step(message, state, 4, edit=False, replace_prompt=True)


@router.callback_query(RequestForm.screenshots, F.data == "screens:done")
async def screenshots_done(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("screenshots"):
        await callback.answer("Сначала добавьте хотя бы один скриншот", show_alert=True)
        return
    await _advance_form(callback, state, 5)


@router.callback_query(RequestForm.screenshots, F.data == "screens:skip")
async def screenshots_skipped(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(screenshots=[])
    await _advance_form(callback, state, 5)


@router.callback_query(RequestForm.screenshots, F.data == "screens:clear")
async def screenshots_cleared(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(screenshots=[])
    if isinstance(callback.message, Message):
        await _render_form_step(callback.message, state, 4)
    await callback.answer("Скриншоты удалены")


@router.message(RequestForm.screenshots)
async def screenshot_invalid(message: Message, state: FSMContext) -> None:
    await _render_form_step(
        message,
        state,
        4,
        edit=False,
        notice="Отправьте изображение как фото или используйте кнопку ниже.",
    )


@router.message(RequestForm.description, F.text)
async def description_received(message: Message, state: FSMContext) -> None:
    description = (message.text or "").strip()
    if not 10 <= len(description) <= DESCRIPTION_MAX_LENGTH:
        await _render_form_step(
            message,
            state,
            5,
            edit=False,
            notice=f"Описание должно содержать от 10 до {DESCRIPTION_MAX_LENGTH} символов.",
        )
        return
    await state.update_data(description=description, max_step=6)
    await state.set_state(RequestForm.review)
    await _render_form_step(message, state, 6, edit=False)


@router.message(RequestForm.description)
async def description_invalid(message: Message, state: FSMContext) -> None:
    await _render_form_step(
        message,
        state,
        5,
        edit=False,
        notice="Отправьте описание обычным текстовым сообщением.",
    )


@router.callback_query(F.data.startswith("nav:"))
async def navigate_form(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        target_step = int((callback.data or "").partition(":")[2])
    except ValueError:
        target_step = 0
    current_step = STATE_STEPS.get(await state.get_state())
    data = await state.get_data()
    max_step = _safe_int(data.get("max_step"), 1)
    if (
        current_step is None
        or target_step not in FORM_STATES
        or abs(target_step - current_step) != 1
        or target_step > max_step
        or (target_step > current_step and not _step_is_complete(current_step, data))
    ):
        await callback.answer("Сначала заполните текущий шаг", show_alert=True)
        return
    if isinstance(callback.message, Message):
        await _render_form_step(callback.message, state, target_step)
    await callback.answer()


@router.callback_query(RequestForm.review, F.data == "form:submit")
async def submit_request(
    callback: CallbackQuery,
    state: FSMContext,
    repository: Repository,
    publisher: RequestPublisher,
) -> None:
    if callback.from_user is None or not isinstance(callback.message, Message):
        await callback.answer("Некорректная заявка", show_alert=True)
        return
    user = await repository.get_user(callback.from_user.id)
    if user is None:
        await callback.answer("Сначала зарегистрируйтесь заново", show_alert=True)
        return
    data = await state.get_data()
    if not all(_step_is_complete(step, data) for step in range(1, 6)):
        await callback.answer("Заполните все шаги заявки", show_alert=True)
        return
    item = await repository.create_request(
        user_id=user.id,
        urgency=_safe_int(data.get("urgency"), 1),
        importance=_safe_int(data.get("importance"), 1),
        change_type=str(data["change_type"]),
        description=str(data["description"]),
        screenshot_file_ids=[str(value) for value in data["screenshots"]],
    )
    try:
        message_ids = await publisher.publish_pending(item, user)
    except TelegramAPIError:
        logger.exception("Не удалось опубликовать заявку %s", item.id)
        await repository.delete_request(item.id)
        await callback.message.answer(
            "Не удалось отправить заявку. Проверьте настройки группы и попробуйте ещё раз."
        )
        await callback.answer()
        return
    await repository.set_pending_message_ids(item.id, message_ids)
    await callback.message.answer(
        f"✅ Заявка {request_hashtag(item.id)} отправлена!",
        reply_markup=kb.main_menu,
    )
    await callback.answer("Заявка отправлена")
    await _delete_messages(callback.message, [callback.message.message_id])
    await state.clear()


@router.callback_query(F.data.regexp(r"^answer:[1-9]\d*$"))
async def answer_request_started(
    callback: CallbackQuery,
    state: FSMContext,
    repository: Repository,
    publisher: RequestPublisher,
) -> None:
    request_id = _request_id(callback.data)
    if (
        request_id is None
        or not isinstance(callback.message, Message)
        or not publisher.is_pending_message(callback.message)
    ):
        await callback.answer("Некорректная заявка", show_alert=True)
        return
    item = await repository.get_request_for_answer(request_id)
    if item is None or item.status in {"closing", "completed"}:
        await callback.answer("Заявка уже обработана", show_alert=True)
        return
    if item.status == "answered" and item.answer is not None:
        await callback.answer("Ответ уже сохранён; используйте кнопку под ответом", show_alert=True)
        try:
            await publisher.delete_message(callback.message.message_id)
        except TelegramAPIError:
            logger.debug("Не удалось удалить устаревшую кнопку заявки %s", request_id)
        return
    if item.status != "pending":
        await callback.answer("Другой пользователь уже добавляет ответ", show_alert=True)
        return
    message_ids = _decode_message_ids(item.pending_message_ids)
    if not message_ids:
        await callback.answer("Не найдено исходное сообщение", show_alert=True)
        return
    previous_data = await state.get_data()
    previous_prompt_id = previous_data.get("answer_prompt_message_id")
    if isinstance(previous_prompt_id, int):
        await _delete_messages(callback.message, [previous_prompt_id])
    await state.clear()
    await state.update_data(
        answer_request_id=request_id,
        answer_control_message_id=callback.message.message_id,
        answer_reply_to_message_id=message_ids[0],
    )
    await state.set_state(AnswerForm.text)
    prompt = await callback.message.answer(
        f"Введите текст ответа на {request_hashtag(request_id)} (до {ANSWER_MAX_LENGTH} символов).",
        reply_markup=kb.answer_text_keyboard(),
    )
    await state.update_data(answer_prompt_message_id=prompt.message_id)
    await callback.answer()


@router.message(AnswerForm.text, F.text)
async def answer_text_received(message: Message, state: FSMContext) -> None:
    answer_text = (message.text or "").strip()
    if not 1 <= len(answer_text) <= ANSWER_MAX_LENGTH:
        await _edit_tracked_prompt(
            message,
            state,
            "answer_prompt_message_id",
            f"⚠️ Ответ должен содержать от 1 до {ANSWER_MAX_LENGTH} символов.\n\n"
            "Введите текст ответа ещё раз.",
        )
        return
    await state.update_data(answer_text=answer_text, answer_text_message_id=message.message_id)
    await state.set_state(AnswerForm.image)
    await _edit_tracked_prompt(
        message,
        state,
        "answer_prompt_message_id",
        "Прикрепите одно изображение к ответу или продолжите без изображения.",
        kb.answer_image_keyboard(),
    )


@router.message(AnswerForm.text)
async def answer_text_invalid(message: Message, state: FSMContext) -> None:
    await _edit_tracked_prompt(
        message,
        state,
        "answer_prompt_message_id",
        "⚠️ Отправьте ответ обычным текстовым сообщением.\n\nВведите текст ответа.",
    )


@router.message(AnswerForm.image, F.photo)
async def answer_image_received(
    message: Message,
    state: FSMContext,
    repository: Repository,
    publisher: RequestPublisher,
) -> None:
    if message.from_user is None or not message.photo:
        return
    await _finalize_answer(
        message,
        message.from_user,
        state,
        repository,
        publisher,
        image_file_id=message.photo[-1].file_id,
        admin_image_message_id=message.message_id,
    )


@router.callback_query(AnswerForm.image, F.data == "answer-nav:text")
async def answer_navigate_to_text(callback: CallbackQuery, state: FSMContext) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer("Некорректный ответ", show_alert=True)
        return
    data = await state.get_data()
    answer_text = data.get("answer_text")
    await state.set_state(AnswerForm.text)
    await _edit_tracked_prompt(
        callback.message,
        state,
        "answer_prompt_message_id",
        "Текущий текст ответа сохранён:\n\n"
        f"{answer_text}\n\n"
        "Отправьте новый текст, чтобы заменить его, или вернитесь к изображению.",
        kb.answer_text_keyboard(can_next=isinstance(answer_text, str) and bool(answer_text)),
    )
    await callback.answer()


@router.callback_query(AnswerForm.text, F.data == "answer-nav:image")
async def answer_navigate_to_image(callback: CallbackQuery, state: FSMContext) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer("Некорректный ответ", show_alert=True)
        return
    data = await state.get_data()
    if not isinstance(data.get("answer_text"), str) or not data["answer_text"]:
        await callback.answer("Сначала введите текст ответа", show_alert=True)
        return
    await state.set_state(AnswerForm.image)
    await _edit_tracked_prompt(
        callback.message,
        state,
        "answer_prompt_message_id",
        "Прикрепите одно изображение к ответу или продолжите без изображения.",
        kb.answer_image_keyboard(),
    )
    await callback.answer()


@router.callback_query(AnswerForm.image, F.data == "answer-image:skip")
async def answer_image_skipped(
    callback: CallbackQuery,
    state: FSMContext,
    repository: Repository,
    publisher: RequestPublisher,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer("Некорректный ответ", show_alert=True)
        return
    await _finalize_answer(
        callback.message,
        callback.from_user,
        state,
        repository,
        publisher,
        image_file_id=None,
        admin_image_message_id=None,
        callback=callback,
    )


@router.callback_query(AnswerForm.text, F.data == "answer:cancel")
@router.callback_query(AnswerForm.image, F.data == "answer:cancel")
async def answer_cancelled(callback: CallbackQuery, state: FSMContext) -> None:
    if isinstance(callback.message, Message):
        data = await state.get_data()
        prompt_id = data.get("answer_prompt_message_id")
        if isinstance(prompt_id, int):
            await _delete_messages(callback.message, [prompt_id])
    await state.clear()
    await callback.answer("Ответ отменён")


@router.message(AnswerForm.image)
async def answer_image_invalid(message: Message, state: FSMContext) -> None:
    await _edit_tracked_prompt(
        message,
        state,
        "answer_prompt_message_id",
        "⚠️ Отправьте одно изображение как фото или нажмите «Без изображения».",
        kb.answer_image_keyboard(),
    )


@router.callback_query(F.data.startswith("complete:"))
async def complete_request(
    callback: CallbackQuery,
    repository: Repository,
    publisher: RequestPublisher,
) -> None:
    request_id = _request_id(callback.data)
    if (
        request_id is None
        or not isinstance(callback.message, Message)
        or not publisher.is_pending_message(callback.message)
    ):
        await callback.answer("Некорректная заявка", show_alert=True)
        return
    item = await repository.claim_answered_request(request_id)
    if item is None or item.answer is None:
        await callback.answer("Сначала добавьте ответ или заявка уже обработана", show_alert=True)
        return
    completed_by = callback.from_user.full_name
    try:
        await publisher.publish_closed(item, item.user, completed_by)
        await repository.complete_request(request_id, callback.from_user.id, completed_by)
    except (TelegramAPIError, SQLAlchemyError):
        logger.exception("Не удалось закрыть заявку %s", request_id)
        await repository.release_request(request_id)
        await callback.answer("Не удалось закрыть заявку. Попробуйте ещё раз.", show_alert=True)
        return

    try:
        message_ids = _decode_message_ids(item.pending_message_ids)
        message_ids.extend(
            [
                item.answer.reply_message_id,
                *_decode_message_ids(item.answer.admin_message_ids),
            ]
        )
        await publisher.delete_pending(message_ids)
    except (TelegramAPIError, TypeError, ValueError):
        logger.exception("Заявка %s закрыта, но исходные сообщения не удалены", request_id)
        await publisher.notify_completed(
            item.user.tg_id,
            item.id,
            item.answer.text,
            item.answer.image_file_id,
        )
        await callback.answer(
            "Заявка закрыта, но исходные сообщения не удалось удалить.",
            show_alert=True,
        )
        return

    await publisher.notify_completed(
        item.user.tg_id,
        item.id,
        item.answer.text,
        item.answer.image_file_id,
    )
    await callback.answer("Заявка перенесена в выполненные")


async def _delete_messages(message: Message, message_ids: list[int]) -> None:
    bot = message.bot
    if bot is None:
        return
    for message_id in dict.fromkeys(message_ids):
        try:
            await bot.delete_message(chat_id=message.chat.id, message_id=message_id)
        except TelegramAPIError:
            logger.debug("Не удалось удалить устаревшее сообщение %s", message_id)


async def _edit_tracked_prompt(
    message: Message,
    state: FSMContext,
    key: str,
    text: str,
    reply_markup: Any | None = None,
) -> int:
    data = await state.get_data()
    prompt_id = data.get(key)
    bot = message.bot
    if isinstance(prompt_id, int) and bot is not None:
        try:
            await bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=prompt_id,
                text=text,
                reply_markup=reply_markup,
            )
            return prompt_id
        except TelegramAPIError:
            logger.debug("Не удалось обновить сообщение %s; создаю новое", prompt_id)
    prompt = await message.answer(text, reply_markup=reply_markup)
    await state.update_data({key: prompt.message_id})
    return prompt.message_id


async def _replace_tracked_prompt(
    message: Message,
    state: FSMContext,
    key: str,
    text: str,
    reply_markup: Any | None = None,
) -> int:
    data = await state.get_data()
    prompt_id = data.get(key)
    if isinstance(prompt_id, int):
        await _delete_messages(message, [prompt_id])
    prompt = await message.answer(text, reply_markup=reply_markup)
    await state.update_data({key: prompt.message_id})
    return prompt.message_id


async def _advance_form(callback: CallbackQuery, state: FSMContext, target_step: int) -> None:
    data = await state.get_data()
    await state.update_data(max_step=max(_safe_int(data.get("max_step"), 1), target_step))
    if isinstance(callback.message, Message):
        await _render_form_step(callback.message, state, target_step)
    await callback.answer()


async def _render_form_step(
    message: Message,
    state: FSMContext,
    step: int,
    *,
    edit: bool = True,
    replace_prompt: bool = False,
    notice: str | None = None,
) -> None:
    data = await state.get_data()
    max_step = _safe_int(data.get("max_step"), step)
    await state.set_state(FORM_STATES[step])
    if step == 1:
        value = data.get("urgency")
        prefix = f"Текущее значение: {value}/5\n\n" if isinstance(value, int) else ""
        text = (
            prefix + "🟢 Шаг 1 из 5 — срочность\n\n"
            "Насколько быстро нужно внести изменение?\n"
            "1 — может подождать, 3 — желательно в ближайшее время, "
            "5 — мешает работе прямо сейчас.\n\n"
            "👇 Нажмите подходящую цифру под этим сообщением."
        )
        markup = kb.scale_keyboard("urgency", 1, can_next=max_step > 1 and value is not None)
    elif step == 2:
        value = data.get("importance")
        prefix = f"Текущее значение: {value}/5\n\n" if isinstance(value, int) else ""
        text = (
            prefix + "🟡 Шаг 2 из 5 — важность\n\n"
            "Насколько сильно изменение повлияет на работу?\n"
            "1 — небольшое улучшение, 3 — заметно для команды, 5 — критично для процесса.\n\n"
            "👇 Нажмите подходящую цифру под этим сообщением."
        )
        markup = kb.scale_keyboard("importance", 2, can_next=max_step > 2 and value is not None)
    elif step == 3:
        current = TYPE_LABELS_FOR_FORM.get(str(data.get("change_type")), "не выбран")
        text = (
            f"Текущий выбор: {current}\n\n"
            "🔵 Шаг 3 из 5 — тип заявки\n\n"
            "🐞 «Исправление» — что-то работает неправильно.\n"
            "✨ «Новая функция» — нужно добавить или изменить возможность.\n\n"
            "👇 Нажмите один из вариантов под этим сообщением."
        )
        markup = kb.change_type_form_keyboard(
            can_next=max_step > 3 and data.get("change_type") in {"fix", "feature"}
        )
    elif step == 4:
        screenshots = data.get("screenshots", [])
        count = len(screenshots) if isinstance(screenshots, list) else 0
        action = (
            "Нажмите «✅ Все скриншоты добавлены», когда закончите, "
            "или «🗑 Очистить скриншоты», чтобы начать заново."
            if count
            else "Если изображения не нужны, нажмите «⏭ Пропустить»."
        )
        text = (
            f"🖼 Шаг 4 из 5 — скриншоты (необязательно)\n\n"
            f"Добавлено: {count}/20.\n"
            "📎 Отправляйте изображения сюда как фото — по одному или несколько. "
            "Скриншоты помогают быстрее понять задачу.\n\n"
            f"👇 {action}"
        )
        markup = kb.screenshots_keyboard(
            has_screenshots=count > 0,
            can_next=max_step > 4 and isinstance(screenshots, list),
        )
    elif step == 5:
        description = data.get("description")
        current = f"\n\nТекущее описание:\n{description}" if isinstance(description, str) else ""
        text = (
            f"📝 Шаг 5 из 5 — описание задачи\n\n"
            "Напишите одним сообщением: что нужно изменить, где это находится "
            "и каким должен быть результат. Чем конкретнее описание, тем быстрее будет ответ.\n\n"
            f"Длина: от 10 до {DESCRIPTION_MAX_LENGTH} символов."
            f"{current}\n\n👇 Отправьте описание обычным текстовым сообщением."
        )
        markup = kb.description_keyboard(can_next=max_step > 5 and _step_is_complete(5, data))
    else:
        text = _format_review(data)
        markup = kb.review_keyboard
    if notice:
        text = f"⚠️ {notice}\n\n{text}"
    if edit:
        await message.edit_text(text, reply_markup=markup)
    elif replace_prompt:
        await _replace_tracked_prompt(
            message,
            state,
            "form_prompt_message_id",
            text,
            markup,
        )
    else:
        await _edit_tracked_prompt(
            message,
            state,
            "form_prompt_message_id",
            text,
            markup,
        )


async def _finalize_answer(
    message: Message,
    responder: User,
    state: FSMContext,
    repository: Repository,
    publisher: RequestPublisher,
    *,
    image_file_id: str | None,
    admin_image_message_id: int | None = None,
    callback: CallbackQuery | None = None,
) -> None:
    data = await state.get_data()
    request_id = data.get("answer_request_id")
    control_message_id = data.get("answer_control_message_id")
    reply_to_message_id = data.get("answer_reply_to_message_id")
    answer_text = data.get("answer_text")
    if not (
        isinstance(request_id, int)
        and isinstance(control_message_id, int)
        and isinstance(reply_to_message_id, int)
        and isinstance(answer_text, str)
    ):
        await state.clear()
        await message.answer("Данные ответа устарели. Нажмите «Ответить» ещё раз.")
        if callback:
            await callback.answer()
        return
    item = await repository.claim_request_for_answer(request_id)
    if item is None:
        await state.clear()
        await message.answer("Ответ уже добавляет другой пользователь или заявка обработана.")
        if callback:
            await callback.answer("Ответ недоступен", show_alert=True)
        return
    reply: Message | None = None
    try:
        reply = await publisher.publish_answer(
            item,
            answer_text,
            image_file_id,
            responder.full_name,
            reply_to_message_id,
        )
        await repository.save_answer(
            request_id=request_id,
            text=answer_text,
            image_file_id=image_file_id,
            answered_by_tg_id=responder.id,
            answered_by_name=responder.full_name,
            reply_message_id=reply.message_id,
            admin_message_ids=_answer_admin_message_ids(
                data,
                image_message_id=admin_image_message_id,
            ),
        )
    except (TelegramAPIError, SQLAlchemyError, RuntimeError):
        logger.exception("Не удалось сохранить ответ на заявку %s", request_id)
        if reply is not None:
            try:
                await publisher.delete_message(reply.message_id)
            except TelegramAPIError:
                logger.exception("Не удалось удалить несохранённый ответ %s", reply.message_id)
        await repository.release_answer(request_id)
        await message.answer("Не удалось сохранить ответ. Попробуйте ещё раз.")
        if callback:
            await callback.answer("Не удалось сохранить ответ", show_alert=True)
        return
    try:
        await publisher.delete_message(control_message_id)
    except TelegramAPIError:
        logger.debug("Не удалось удалить устаревшую кнопку заявки %s", request_id)
    if callback:
        await callback.answer("Ответ сохранён")
    prompt_id = data.get("answer_prompt_message_id")
    if isinstance(prompt_id, int):
        await _delete_messages(message, [prompt_id])
    await state.clear()


def _step_is_complete(step: int, data: dict[str, Any]) -> bool:
    if step == 1:
        return isinstance(data.get("urgency"), int)
    if step == 2:
        return isinstance(data.get("importance"), int)
    if step == 3:
        return data.get("change_type") in {"fix", "feature"}
    if step == 4:
        return isinstance(data.get("screenshots"), list)
    if step == 5:
        description = data.get("description")
        return isinstance(description, str) and 10 <= len(description) <= DESCRIPTION_MAX_LENGTH
    return all(_step_is_complete(value, data) for value in range(1, 6))


def _format_review(data: dict[str, Any]) -> str:
    change_type = TYPE_LABELS_FOR_FORM.get(str(data.get("change_type")), "не выбран")
    screenshots = data.get("screenshots", [])
    screenshot_count = len(screenshots) if isinstance(screenshots, list) else 0
    return (
        "🔎 Проверьте заявку перед отправкой\n\n"
        f"Срочность: {data.get('urgency')}/5\n"
        f"Важность: {data.get('importance')}/5\n"
        f"Тип: {change_type}\n"
        f"Скриншотов: {screenshot_count}\n"
        f"Описание: {data.get('description', '')}\n\n"
        "👇 Всё верно? Нажмите «✅ Отправить заявку». "
        "Нужно исправить текст — нажмите «⬅️ Изменить описание»."
    )


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _answer_admin_message_ids(data: dict[str, Any], *, image_message_id: int | None) -> list[int]:
    message_ids: list[int] = []
    text_message_id = data.get("answer_text_message_id")
    if isinstance(text_message_id, int):
        message_ids.append(text_message_id)
    if isinstance(image_message_id, int) and image_message_id not in message_ids:
        message_ids.append(image_message_id)
    return message_ids


def _decode_message_ids(value: str | None) -> list[int]:
    message_ids: list[int] = []
    for item in decode_json_list(value):
        try:
            message_ids.append(int(item))
        except (TypeError, ValueError):
            continue
    return message_ids


def _scale_value(data: str | None) -> int | None:
    try:
        value = int((data or "").partition(":")[2])
    except ValueError:
        return None
    return value if 1 <= value <= 5 else None


def _request_id(data: str | None) -> int | None:
    try:
        value = int((data or "").partition(":")[2])
    except ValueError:
        return None
    return value if value > 0 else None


TYPE_LABELS_FOR_FORM = {"fix": "🐞 Исправление", "feature": "✨ Новая функция"}
