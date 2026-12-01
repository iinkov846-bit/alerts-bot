from aiogram.fsm.state import State, StatesGroup


class AddAccountPhoneState(StatesGroup):
    waiting_phone = State()
    waiting_code = State()
    waiting_2fa = State()


class AddAccountFilesState(StatesGroup):
    waiting_files = State()


class AddAccountTdataState(StatesGroup):
    waiting_zip = State()


class AddAccountQrState(StatesGroup):
    waiting_scan = State()
    waiting_2fa = State()


class AutoRegState(StatesGroup):
    waiting_contact = State()
    waiting_country = State()
    waiting_vpn_decision = State()
    waiting_proxy_input = State()
    waiting_name = State()
    waiting_email_setup = State()
    waiting_email_code = State()
    waiting_code = State()
    waiting_2fa = State()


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


class AdminLicenseState(StatesGroup):
    waiting_target = State()
    waiting_limit = State()


class AdminSupportState(StatesGroup):
    waiting_reply = State()


class SupportUserState(StatesGroup):
    chatting = State()


class SettingsProxyState(StatesGroup):
    waiting_pool_proxies = State()
    waiting_account_proxy = State()
    waiting_ovpn_upload = State()
    waiting_ovpn_auth = State()


class SettingsAutoSetupState(StatesGroup):
    waiting_2fa_password = State()


class AccountProfileState(StatesGroup):
    waiting_name = State()
    waiting_username = State()
    waiting_bio = State()
    waiting_photo = State()


class AccountSearchState(StatesGroup):
    waiting_query = State()


class AccountMetaState(StatesGroup):
    waiting_tag = State()
    waiting_note = State()


class BulkActionState(StatesGroup):
    waiting_2fa_password = State()
