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


def scale_keyboard(prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=str(value), callback_data=f"{prefix}:{value}")
                for value in range(1, 6)
            ]
        ]
    )


change_type_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="🐞 Исправление", callback_data="type:fix"),
            InlineKeyboardButton(text="✨ Новая функция", callback_data="type:feature"),
        ]
    ]
)

screenshots_skip_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="screens:skip")],
    ]
)

screenshots_done_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="✅ Все скриншоты добавлены", callback_data="screens:done")],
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
