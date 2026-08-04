from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

MENU_BUTTON = "📝 Заполнить заявку"
CANCEL_BUTTON = "❌ Отменить"

main_menu = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=MENU_BUTTON)]],
    resize_keyboard=True,
    input_field_placeholder="Выберите действие",
)

cancel_menu = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=CANCEL_BUTTON)]],
    resize_keyboard=True,
)

phone_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="📱 Поделиться номером", request_contact=True)],
        [KeyboardButton(text=CANCEL_BUTTON)],
    ],
    resize_keyboard=True,
    one_time_keyboard=True,
)


def _navigation_row(step: int, *, can_next: bool) -> list[InlineKeyboardButton]:
    row: list[InlineKeyboardButton] = []
    if step > 1:
        row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"nav:{step - 1}"))
    if can_next:
        row.append(InlineKeyboardButton(text="Вперёд ➡️", callback_data=f"nav:{step + 1}"))
    return row


def scale_keyboard(prefix: str, step: int = 1, *, can_next: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text=str(value), callback_data=f"{prefix}:{value}")
            for value in range(1, 6)
        ]
    ]
    navigation = _navigation_row(step, can_next=can_next)
    if navigation:
        rows.append(navigation)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def change_type_form_keyboard(*, can_next: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🐞 Исправление", callback_data="type:fix"),
            InlineKeyboardButton(text="✨ Новая функция", callback_data="type:feature"),
        ],
        _navigation_row(3, can_next=can_next),
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


change_type_keyboard = change_type_form_keyboard()


def screenshots_keyboard(*, has_screenshots: bool, can_next: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if has_screenshots:
        rows.append(
            [
                InlineKeyboardButton(
                    text="✅ Все скриншоты добавлены",
                    callback_data="screens:done",
                )
            ]
        )
        rows.append(
            [InlineKeyboardButton(text="🗑 Очистить скриншоты", callback_data="screens:clear")]
        )
    else:
        rows.append([InlineKeyboardButton(text="⏭ Пропустить", callback_data="screens:skip")])
    rows.append(_navigation_row(4, can_next=can_next))
    return InlineKeyboardMarkup(inline_keyboard=rows)


screenshots_skip_keyboard = screenshots_keyboard(has_screenshots=False)
screenshots_done_keyboard = screenshots_keyboard(has_screenshots=True)


def description_keyboard(*, can_next: bool = False) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[_navigation_row(5, can_next=can_next)])


review_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить заявку", callback_data="form:submit")],
        [InlineKeyboardButton(text="⬅️ Изменить описание", callback_data="nav:5")],
    ]
)


def answer_keyboard(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💬 Ответить",
                    callback_data=f"answer:{request_id}",
                )
            ]
        ]
    )


def answer_text_keyboard(*, can_next: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if can_next:
        rows.append(
            [InlineKeyboardButton(text="Вперёд к изображению ➡️", callback_data="answer-nav:image")]
        )
    rows.append([InlineKeyboardButton(text="❌ Отменить ответ", callback_data="answer:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def answer_image_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Без изображения", callback_data="answer-image:skip")],
            [InlineKeyboardButton(text="⬅️ Изменить текст", callback_data="answer-nav:text")],
            [InlineKeyboardButton(text="❌ Отменить ответ", callback_data="answer:cancel")],
        ]
    )


def complete_keyboard(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Выполнено",
                    callback_data=f"complete:{request_id}",
                )
            ]
        ]
    )
