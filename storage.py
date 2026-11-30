import asyncio
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Optional


class LocalStorage:
    """Локальное файловое хранилище лицензий и аккаунтов в папке ./data/."""

    def __init__(self, data_dir: Path, owner_id: int) -> None:
        self.data_dir = data_dir
        self.owner_id = owner_id
        self.licenses_file = self.data_dir / "licenses.json"
        self.users_dir = self.data_dir / "users"
        self._lock = asyncio.Lock()
        self._licenses: dict[str, list[dict[str, Any]]] = {"users": []}
        self.ensure_dirs()
        self._load_licenses_sync()

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.users_dir.mkdir(parents=True, exist_ok=True)
        if not self.licenses_file.exists():
            self._write_json_sync(self.licenses_file, {"users": []})

    def _write_json_sync(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)

    def _load_licenses_sync(self) -> None:
        self.ensure_dirs()
        try:
            with open(self.licenses_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("users"), list):
                normalized: list[dict[str, Any]] = []
                for item in data["users"]:
                    if not isinstance(item, dict):
                        continue
                    uid = item.get("user_id")
                    uname = item.get("username")
                    limit = int(item.get("limit", 0))
                    normalized.append(
                        {
                            "user_id": int(uid) if uid is not None else None,
                            "username": str(uname).lstrip("@").lower() if uname else None,
                            "limit": max(0, limit),
                        }
                    )
                self._licenses = {"users": normalized}
            else:
                self._licenses = {"users": []}
                self._write_json_sync(self.licenses_file, self._licenses)
        except (OSError, ValueError, TypeError):
            self._licenses = {"users": []}
            self._write_json_sync(self.licenses_file, self._licenses)

    def _save_licenses_sync(self) -> None:
        self._write_json_sync(self.licenses_file, self._licenses)

    async def reload(self) -> None:
        async with self._lock:
            self._load_licenses_sync()

    @staticmethod
    def parse_target(target: str) -> tuple[Optional[int], Optional[str]]:
        raw = target.strip()
        if not raw:
            raise ValueError("Пустой идентификатор пользователя.")
        if raw.startswith("@"):
            uname = raw[1:].strip().lower()
            if not uname:
                raise ValueError("Некорректный username.")
            return None, uname
        if raw.isdigit():
            uid = int(raw)
            if uid <= 0:
                raise ValueError("Telegram ID должен быть положительным числом.")
            return uid, None
        uname = raw.lower()
        return None, uname

    def _find_entry_index(
        self, user_id: Optional[int], username: Optional[str]
    ) -> Optional[int]:
        users = self._licenses["users"]
        if user_id is not None:
            for idx, entry in enumerate(users):
                if entry.get("user_id") == user_id:
                    return idx
        if username is not None:
            clean_uname = username.lstrip("@").lower()
            for idx, entry in enumerate(users):
                if entry.get("username") == clean_uname:
                    return idx
        return None

    async def resolve_and_bind_user(
        self, user_id: int, username: Optional[str]
    ) -> Optional[dict[str, Any]]:
        """Проверяет доступ пользователя и привязывает user_id к username при первом обращении."""
        if user_id == self.owner_id:
            return {"user_id": self.owner_id, "username": username, "limit": None}

        clean_uname = username.lstrip("@").lower() if username else None
        async with self._lock:
            users = self._licenses["users"]
            changed = False

            idx = self._find_entry_index(user_id, None)
            if idx is not None:
                entry = users[idx]
                if clean_uname and entry.get("username") != clean_uname:
                    entry["username"] = clean_uname
                    changed = True
                if changed:
                    self._save_licenses_sync()
                return dict(entry)

            if clean_uname:
                idx = self._find_entry_index(None, clean_uname)
                if idx is not None:
                    entry = users[idx]
                    if entry.get("user_id") is None:
                        entry["user_id"] = user_id
                        changed = True
                    if changed:
                        self._save_licenses_sync()
                    return dict(entry)

            return None

    async def add_or_update_license(
        self, target: str, limit: int
    ) -> tuple[bool, dict[str, Any]]:
        """Выдает доступ или обновляет существующую лицензию. Возвращает (created, record)."""
        uid, uname = self.parse_target(target)
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is not None:
                entry = self._licenses["users"][idx]
                if uid is not None and entry.get("user_id") is None:
                    entry["user_id"] = uid
                if uname is not None:
                    entry["username"] = uname
                entry["limit"] = limit
                self._save_licenses_sync()
                return False, dict(entry)

            record: dict[str, Any] = {
                "user_id": uid,
                "username": uname,
                "limit": limit,
            }
            self._licenses["users"].append(record)
            self._save_licenses_sync()
            return True, dict(record)

    async def update_license_limit(
        self, target: str, new_limit: int
    ) -> Optional[dict[str, Any]]:
        """Изменяет лимит для уже существующего пользователя."""
        uid, uname = self.parse_target(target)
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is None:
                return None
            entry = self._licenses["users"][idx]
            entry["limit"] = new_limit
            self._save_licenses_sync()
            return dict(entry)

    async def delete_license(self, target: str) -> Optional[dict[str, Any]]:
        """Полностью удаляет пользователя из списка разрешенных."""
        uid, uname = self.parse_target(target)
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is None:
                return None
            removed = self._licenses["users"].pop(idx)
            self._save_licenses_sync()
            return dict(removed)

    async def list_licenses(self) -> list[dict[str, Any]]:
        async with self._lock:
            result: list[dict[str, Any]] = []
            for entry in self._licenses["users"]:
                uid = entry.get("user_id")
                used = self.count_user_accounts(uid) if uid is not None else 0
                result.append(
                    {
                        "user_id": uid,
                        "username": entry.get("username"),
                        "limit": entry.get("limit", 0),
                        "used": used,
                    }
                )
            return result

    def get_user_accounts_dir(self, user_id: int) -> Path:
        path = self.users_dir / str(user_id) / "accounts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get_account_paths(self, user_id: int, account_id: str) -> tuple[Path, Path]:
        acc_dir = self.get_user_accounts_dir(user_id)
        safe_id = Path(account_id).name
        return acc_dir / f"{safe_id}.session", acc_dir / f"{safe_id}.json"

    def count_user_accounts(self, user_id: int) -> int:
        acc_dir = self.users_dir / str(user_id) / "accounts"
        if not acc_dir.exists():
            return 0
        return sum(1 for p in acc_dir.glob("*.session") if p.is_file())

    async def can_add_account(
        self, user_id: int, username: Optional[str] = None
    ) -> tuple[bool, int, Optional[int]]:
        """Возвращает (можно_ли_добавить, текущее_колво, макс_лимит_или_None)."""
        current = self.count_user_accounts(user_id)
        if user_id == self.owner_id:
            return True, current, None

        lic = await self.resolve_and_bind_user(user_id, username)
        if not lic:
            return False, current, 0
        limit = int(lic.get("limit", 0))
        return current < limit, current, limit

    def list_user_accounts(self, user_id: int) -> list[dict[str, Any]]:
        acc_dir = self.get_user_accounts_dir(user_id)
        accounts: list[dict[str, Any]] = []
        for session_file in acc_dir.glob("*.session"):
            if not session_file.is_file():
                continue
            account_id = session_file.stem
            json_file = acc_dir / f"{account_id}.json"
            meta: dict[str, Any] = {}
            if json_file.exists():
                try:
                    with open(json_file, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        meta = loaded
                except (OSError, ValueError, TypeError):
                    meta = {}
            meta.setdefault("user_id", int(account_id) if account_id.isdigit() else account_id)
            meta["account_id"] = account_id
            meta.setdefault("first_name", "Без имени")
            meta.setdefault("username", None)
            meta.setdefault("phone", "")
            meta.setdefault("label", None)
            meta.setdefault("added_at", int(session_file.stat().st_mtime))
            accounts.append(meta)

        accounts.sort(key=lambda x: (int(x.get("added_at", 0)), str(x.get("account_id", ""))))
        return accounts

    def get_account(self, user_id: int, account_id: str) -> Optional[dict[str, Any]]:
        session_path, json_path = self.get_account_paths(user_id, account_id)
        if not session_path.exists():
            return None
        meta: dict[str, Any] = {}
        if json_path.exists():
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    meta = loaded
            except (OSError, ValueError, TypeError):
                meta = {}
        meta["account_id"] = Path(account_id).name
        meta.setdefault("user_id", int(account_id) if str(account_id).isdigit() else account_id)
        meta.setdefault("first_name", "Без имени")
        meta.setdefault("username", None)
        meta.setdefault("phone", "")
        meta.setdefault("label", None)
        return meta

    def save_account(
        self,
        user_id: int,
        account_id: str,
        temp_session_path: Path,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        session_path, json_path = self.get_account_paths(user_id, account_id)
        if not temp_session_path.exists():
            raise FileNotFoundError(f"Session file not found: {temp_session_path}")

        shutil.copy2(temp_session_path, session_path)
        clean_meta = dict(metadata)
        clean_meta["account_id"] = str(account_id)
        clean_meta.setdefault("added_at", int(time.time()))
        self._write_json_sync(json_path, clean_meta)
        return clean_meta

    def update_account_metadata(
        self, user_id: int, account_id: str, updates: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        existing = self.get_account(user_id, account_id)
        if existing is None:
            return None
        existing.update(updates)
        _, json_path = self.get_account_paths(user_id, account_id)
        self._write_json_sync(json_path, existing)
        return existing

    def delete_account(self, user_id: int, account_id: str) -> bool:
        session_path, json_path = self.get_account_paths(user_id, account_id)
        deleted = False
        sidecars = [
            session_path,
            json_path,
            Path(f"{session_path}-journal"),
            Path(f"{session_path}-wal"),
            Path(f"{session_path}-shm"),
        ]
        for path in sidecars:
            if path.exists():
                path.unlink()
                deleted = True
        return deleted

    async def create_backup_zip(self, dest_zip_path: Path) -> Path:
        async with self._lock:
            dest_zip_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(dest_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root, _, files in os.walk(self.data_dir):
                    root_path = Path(root)
                    for fname in files:
                        if fname.endswith(".tmp"):
                            continue
                        full_path = root_path / fname
                        rel_path = full_path.relative_to(self.data_dir)
                        zf.write(full_path, arcname=str(rel_path))
            return dest_zip_path

    async def restore_backup_zip(self, src_zip_path: Path, staging_dir: Path) -> None:
        if not zipfile.is_zipfile(src_zip_path):
            raise ValueError("Файл не является корректным ZIP-архивом.")

        async with self._lock:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            staging_dir.mkdir(parents=True, exist_ok=True)

            staging_resolved = staging_dir.resolve()
            with zipfile.ZipFile(src_zip_path, "r") as zf:
                members = zf.infolist()
                if not members:
                    raise ValueError("ZIP-архив пуст.")

                total_uncompressed = 0
                for member in members:
                    total_uncompressed += member.file_size
                    if total_uncompressed > 512 * 1024 * 1024:
                        raise ValueError("Распакованный размер архива превышает 512 МБ.")
                    target_path = (staging_dir / member.filename).resolve()
                    if (
                        target_path != staging_resolved
                        and staging_resolved not in target_path.parents
                    ):
                        raise ValueError("Обнаружен небезопасный путь в архиве (ZipSlip).")
                zf.extractall(staging_dir)

            # Поддерживаем как архив с корнем ./data/ (licenses.json на верхнем уровне),
            # так и архив, внутри которого лежит папка data/
            source_root = staging_dir
            if not (staging_dir / "licenses.json").exists():
                nested_data = staging_dir / "data"
                if (nested_data / "licenses.json").exists():
                    source_root = nested_data
                else:
                    raise ValueError(
                        "Некорректная структура архива: отсутствует файл licenses.json."
                    )

            # Проверяем валидность JSON до замены текущей базы
            try:
                with open(source_root / "licenses.json", "r", encoding="utf-8") as f:
                    parsed = json.load(f)
                if not isinstance(parsed, dict) or not isinstance(parsed.get("users"), list):
                    raise ValueError("Поврежденный формат licenses.json в архиве.")
            except (OSError, ValueError, TypeError) as exc:
                raise ValueError(f"Ошибка чтения licenses.json: {exc}") from exc

            # Очищаем содержимое self.data_dir (не удаляя саму точку монтирования ./data)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            for item in list(self.data_dir.iterdir()):
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()

            # Переносим восстановленные данные в self.data_dir
            for item in source_root.iterdir():
                dest = self.data_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)

            self._load_licenses_sync()
