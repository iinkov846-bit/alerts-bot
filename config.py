import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    bot_token: str
    owner_id: int
    admin_contact: str
    data_dir: Path
    tmp_dir: Path


def load_config() -> Config:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError("Environment variable BOT_TOKEN is required.")

    owner_raw = os.getenv("OWNER_ID", "").strip()
    if not owner_raw:
        raise RuntimeError("Environment variable OWNER_ID is required.")
    try:
        owner_id = int(owner_raw)
    except ValueError as exc:
        raise RuntimeError("Environment variable OWNER_ID must be an integer.") from exc

    admin_contact = os.getenv("ADMIN_CONTACT", "@admin").strip() or "@admin"
    data_dir = Path(os.getenv("DATA_DIR", "./data")).resolve()
    tmp_dir = Path(os.getenv("TMP_DIR", "./tmp")).resolve()

    return Config(
        bot_token=bot_token,
        owner_id=owner_id,
        admin_contact=admin_contact,
        data_dir=data_dir,
        tmp_dir=tmp_dir,
    )
