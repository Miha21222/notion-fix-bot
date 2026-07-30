import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove
from sqlalchemy.exc import SQLAlchemyError

from . import keyboards as kb
from .publisher import RequestPublisher
from .requests import Repository, decode_json_list
from .states import Registration, RequestForm

router = Router()
logger = logging.getLogger(__name__)
DESCRIPTION_MAX_LENGTH = 500


async def _show_start(message: Message, state: FSMContext, repository: Repository) -> None:
    if message.from_user is None:
        return
    await state.clear()
    user = await repository.get_user(message.from_user.id)
    if user is None:
        await state.set_state(Registration.phone)
        await message.answer(
            "👋 Добро пожаловать! Для быстрой регистрации нажмите кнопку ниже и "
            "поделитесь своим номером телефона. Имя и данные Telegram заполнятся автоматически.",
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
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=ReplyKeyboardRemove())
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
        "✅ Регистрация завершена! Теперь можно создать заявку.",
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
    await state.set_state(RequestForm.urgency)
    await message.answer(
        "Заполнение заявки начато.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(
        "1/5. Оцените срочность изменения от 1 до 5, где 5 — максимально срочно:",
        reply_markup=kb.scale_keyboard("urgency"),
    )


@router.callback_query(RequestForm.urgency, F.data.startswith("urgency:"))
async def urgency_selected(callback: CallbackQuery, state: FSMContext) -> None:
    value = _scale_value(callback.data)
    if value is None:
        await callback.answer("Некорректное значение", show_alert=True)
        return
    await state.update_data(urgency=value)
    await state.set_state(RequestForm.importance)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            f"Срочность: {value}/5\n\n"
            "2/5. Оцените важность изменения от 1 до 5, где 5 — максимально важно:",
            reply_markup=kb.scale_keyboard("importance"),
        )
    await callback.answer()


@router.callback_query(RequestForm.importance, F.data.startswith("importance:"))
async def importance_selected(callback: CallbackQuery, state: FSMContext) -> None:
    value = _scale_value(callback.data)
    if value is None:
        await callback.answer("Некорректное значение", show_alert=True)
        return
    await state.update_data(importance=value)
    await state.set_state(RequestForm.change_type)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            f"Важность: {value}/5\n\n3/5. Выберите тип изменения:",
            reply_markup=kb.change_type_keyboard,
        )
    await callback.answer()


@router.callback_query(RequestForm.change_type, F.data.startswith("type:"))
async def type_selected(callback: CallbackQuery, state: FSMContext) -> None:
    change_type = (callback.data or "").partition(":")[2]
    if change_type not in {"fix", "feature"}:
        await callback.answer("Некорректный тип", show_alert=True)
        return
    await state.update_data(change_type=change_type, screenshots=[])
    await state.set_state(RequestForm.screenshots)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            "4/5. Отправьте один или несколько скриншотов или пропустите этот шаг. "
            "После загрузки нажмите «Все скриншоты добавлены».",
            reply_markup=kb.screenshots_skip_keyboard,
        )
    await callback.answer()


@router.message(RequestForm.screenshots, F.photo)
async def screenshot_received(message: Message, state: FSMContext) -> None:
    if not message.photo:
        return
    data = await state.get_data()
    screenshots = list(data.get("screenshots", []))
    if len(screenshots) >= 20:
        await message.answer(
            "Можно добавить не более 20 скриншотов. Нажмите кнопку завершения.",
            reply_markup=kb.screenshots_done_keyboard,
        )
        return
    screenshots.append(message.photo[-1].file_id)
    await state.update_data(screenshots=screenshots)
    await message.answer(
        f"Скриншот добавлен ({len(screenshots)}/20). Можно отправить ещё.",
        reply_markup=kb.screenshots_done_keyboard,
    )


@router.callback_query(RequestForm.screenshots, F.data == "screens:done")
async def screenshots_done(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("screenshots"):
        await callback.answer("Сначала добавьте хотя бы один скриншот", show_alert=True)
        return
    await state.set_state(RequestForm.description)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            f"5/5. Подробно опишите, что нужно изменить "
            f"(от 10 до {DESCRIPTION_MAX_LENGTH} символов):"
        )
    await callback.answer()


@router.callback_query(RequestForm.screenshots, F.data == "screens:skip")
async def screenshots_skipped(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(screenshots=[])
    await state.set_state(RequestForm.description)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            f"5/5. Подробно опишите, что нужно изменить "
            f"(от 10 до {DESCRIPTION_MAX_LENGTH} символов):"
        )
    await callback.answer()


@router.message(RequestForm.screenshots)
async def screenshot_invalid(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    has_screenshots = bool(data.get("screenshots"))
    await message.answer(
        "Отправьте изображение как фото или используйте кнопку ниже.",
        reply_markup=(
            kb.screenshots_done_keyboard if has_screenshots else kb.screenshots_skip_keyboard
        ),
    )


@router.message(RequestForm.description, F.text)
async def description_received(
    message: Message,
    state: FSMContext,
    repository: Repository,
    publisher: RequestPublisher,
) -> None:
    if message.from_user is None:
        return
    description = (message.text or "").strip()
    if not 10 <= len(description) <= DESCRIPTION_MAX_LENGTH:
        await message.answer(
            f"Описание должно содержать от 10 до {DESCRIPTION_MAX_LENGTH} символов."
        )
        return
    user = await repository.get_user(message.from_user.id)
    if user is None:
        await _show_start(message, state, repository)
        return
    data = await state.get_data()
    urgency = data.get("urgency")
    importance = data.get("importance")
    change_type = data.get("change_type")
    screenshots = data.get("screenshots")
    if (
        not isinstance(urgency, int)
        or not isinstance(importance, int)
        or change_type not in {"fix", "feature"}
        or not isinstance(screenshots, list)
    ):
        await state.clear()
        await message.answer("Данные формы устарели. Пожалуйста, заполните заявку заново.")
        await _show_start(message, state, repository)
        return
    item = await repository.create_request(
        user_id=user.id,
        urgency=urgency,
        importance=importance,
        change_type=change_type,
        description=description,
        screenshot_file_ids=[str(value) for value in screenshots],
    )
    try:
        message_ids = await publisher.publish_pending(item, user)
    except TelegramAPIError:
        logger.exception("Не удалось опубликовать заявку %s", item.id)
        await repository.delete_request(item.id)
        await message.answer(
            "Не удалось отправить заявку. Проверьте настройки группы и попробуйте ещё раз."
        )
        return
    await repository.set_pending_message_ids(item.id, message_ids)
    await state.clear()
    await message.answer(
        f"✅ Заявка #{item.id} отправлена!",
        reply_markup=kb.main_menu,
    )


@router.message(RequestForm.description)
async def description_invalid(message: Message) -> None:
    await message.answer("Отправьте описание обычным текстовым сообщением.")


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
    item = await repository.claim_pending_request(request_id)
    if item is None:
        await callback.answer("Заявка уже обработана", show_alert=True)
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
        message_ids = [int(value) for value in decode_json_list(item.pending_message_ids)]
        await publisher.delete_pending(message_ids)
    except (TelegramAPIError, TypeError, ValueError):
        logger.exception("Заявка %s закрыта, но исходные сообщения не удалены", request_id)
        await publisher.notify_completed(item.user.tg_id, item.id)
        await callback.answer(
            "Заявка закрыта, но исходные сообщения не удалось удалить.",
            show_alert=True,
        )
        return

    await publisher.notify_completed(item.user.tg_id, item.id)
    await callback.answer("Заявка перенесена в выполненные")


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
