from aiogram.fsm.state import State, StatesGroup


class AddAccountPhoneState(StatesGroup):
    waiting_phone = State()
    waiting_code = State()
    waiting_2fa = State()


class AddAccountQrState(StatesGroup):
    waiting_scan = State()
    waiting_2fa = State()


class AddAccountFilesState(StatesGroup):
    waiting_files = State()


class AddAccountTdataState(StatesGroup):
    waiting_zip = State()


class DatabaseUploadState(StatesGroup):
    waiting_zip = State()


class AccountPasswordState(StatesGroup):
    waiting_current_password = State()
    waiting_new_password = State()
    waiting_hint = State()
    confirm_remove = State()


class AccountEmailState(StatesGroup):
    waiting_current_password = State()
    waiting_new_email = State()
    waiting_email_code = State()


class SupportUserState(StatesGroup):
    chatting = State()


class AdminLicenseState(StatesGroup):
    waiting_target = State()
    waiting_limit = State()


class AdminSupportState(StatesGroup):
    waiting_reply = State()

