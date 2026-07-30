from aiogram.fsm.state import State, StatesGroup


class Registration(StatesGroup):
    phone = State()


class RequestForm(StatesGroup):
    urgency = State()
    importance = State()
    change_type = State()
    screenshots = State()
    description = State()
    review = State()


class AnswerForm(StatesGroup):
    text = State()
    image = State()
