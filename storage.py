import asyncio
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Optional


class LocalStorage:
    """Локальное файловое хранилище лицензий, публичных прокси, ключей доступа и аккаунтов в папке ./data/."""

    DEFAULT_PASSKEY_LIMIT = 1

    def __init__(self, data_dir: Path, owner_id: int) -> None:
        self.data_dir = data_dir
        self.owner_id = owner_id
        self.licenses_file = self.data_dir / "licenses.json"
        self.tickets_file = self.data_dir / "tickets.json"
        self.public_proxies_file = self.data_dir / "public_proxies.json"
        self.troll_jobs_file = self.data_dir / "troll_jobs.json"
        self.users_dir = self.data_dir / "users"
        self._lock = asyncio.Lock()
        self._licenses: dict[str, list[dict[str, Any]]] = {"users": []}
        self._tickets: dict[str, Any] = {"next_id": 1, "tickets": []}
        self._public_proxies: dict[str, Any] = {"proxies": [], "geo": {}}
        self.ensure_dirs()
        self._load_licenses_sync()
        self._load_tickets_sync()
        self._load_public_proxies_sync()

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.users_dir.mkdir(parents=True, exist_ok=True)
        if not self.licenses_file.exists():
            self._write_json_sync(self.licenses_file, {"users": []})
        if not self.tickets_file.exists():
            self._write_json_sync(self.tickets_file, {"next_id": 1, "tickets": []})
        if not self.public_proxies_file.exists():
            self._write_json_sync(self.public_proxies_file, {"proxies": [], "geo": {}})
        if not self.troll_jobs_file.exists():
            self._write_json_sync(self.troll_jobs_file, {"jobs": []})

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
                    raw_pk_lim = item.get("passkey_limit")
                    pk_lim = (
                        int(raw_pk_lim)
                        if raw_pk_lim is not None
                        else self.DEFAULT_PASSKEY_LIMIT
                    )
                    normalized.append(
                        {
                            "user_id": int(uid) if uid is not None else None,
                            "username": str(uname).lstrip("@").lower() if uname else None,
                            "limit": max(0, limit),
                            "passkey_limit": max(0, pk_lim),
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

    def _load_tickets_sync(self) -> None:
        self.ensure_dirs()
        try:
            with open(self.tickets_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("tickets"), list):
                next_id = int(data.get("next_id", 1))
                tickets: list[dict[str, Any]] = []
                max_seen = 0
                for item in data["tickets"]:
                    if not isinstance(item, dict) or item.get("id") is None:
                        continue
                    tid = int(item["id"])
                    max_seen = max(max_seen, tid)
                    tickets.append(
                        {
                            "id": tid,
                            "user_id": int(item["user_id"]),
                            "username": item.get("username"),
                            "full_name": str(item.get("full_name") or "Пользователь"),
                            "status": "closed"
                            if item.get("status") == "closed"
                            else "open",
                            "created_at": int(item.get("created_at") or time.time()),
                            "updated_at": int(item.get("updated_at") or time.time()),
                            "messages": list(item.get("messages") or []),
                            "admin_msg_ids": [
                                int(mid) for mid in (item.get("admin_msg_ids") or [])
                            ],
                        }
                    )
                self._tickets = {
                    "next_id": max(next_id, max_seen + 1),
                    "tickets": tickets,
                }
            else:
                self._tickets = {"next_id": 1, "tickets": []}
                self._write_json_sync(self.tickets_file, self._tickets)
        except (OSError, ValueError, TypeError):
            self._tickets = {"next_id": 1, "tickets": []}
            self._write_json_sync(self.tickets_file, self._tickets)

    def _save_tickets_sync(self) -> None:
        self._write_json_sync(self.tickets_file, self._tickets)

    def _load_public_proxies_sync(self) -> None:
        self.ensure_dirs()
        try:
            with open(self.public_proxies_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw_proxies = data.get("proxies") or []
                seen: set[str] = set()
                proxies: list[str] = []
                if isinstance(raw_proxies, list):
                    for item in raw_proxies:
                        uri = str(item).strip()
                        if uri and uri not in seen:
                            seen.add(uri)
                            proxies.append(uri)
                geo_raw = data.get("geo") or {}
                geo: dict[str, str] = {}
                if isinstance(geo_raw, dict):
                    for k, v in geo_raw.items():
                        ks = str(k).strip()
                        vs = str(v).strip()
                        if ks and vs:
                            geo[ks] = vs
                self._public_proxies = {"proxies": proxies, "geo": geo}
            else:
                self._public_proxies = {"proxies": [], "geo": {}}
                self._write_json_sync(self.public_proxies_file, self._public_proxies)
        except (OSError, ValueError, TypeError):
            self._public_proxies = {"proxies": [], "geo": {}}
            self._write_json_sync(self.public_proxies_file, self._public_proxies)

    def _save_public_proxies_sync(self) -> None:
        self._write_json_sync(self.public_proxies_file, self._public_proxies)

    async def reload(self) -> None:
        async with self._lock:
            self._load_licenses_sync()
            self._load_tickets_sync()
            self._load_public_proxies_sync()

    # --- Публичные прокси (управляются OWNER_ID, доступны всем с лицензией) ---

    def get_public_proxies(self) -> list[str]:
        return list(self._public_proxies.get("proxies") or [])

    def get_public_proxy_geo(self) -> dict[str, str]:
        return dict(self._public_proxies.get("geo") or {})

    def get_public_proxies_data(self) -> dict[str, Any]:
        return {
            "proxies": self.get_public_proxies(),
            "geo": self.get_public_proxy_geo(),
        }

    def set_public_proxies_data(
        self, proxies: list[str], geo: Optional[dict[str, str]] = None
    ) -> dict[str, Any]:
        seen: set[str] = set()
        clean_proxies: list[str] = []
        for p in proxies:
            s = str(p).strip()
            if s and s not in seen:
                seen.add(s)
                clean_proxies.append(s)
        clean_geo = (
            {
                str(k).strip(): str(v).strip()
                for k, v in geo.items()
                if str(k).strip() and str(v).strip()
            }
            if geo is not None
            else self.get_public_proxy_geo()
        )
        self._public_proxies = {"proxies": clean_proxies, "geo": clean_geo}
        self._save_public_proxies_sync()
        return self.get_public_proxies_data()

    def add_public_proxies(self, uris: list[str]) -> tuple[int, int, list[str]]:
        pool = self.get_public_proxies()
        existing = set(pool)
        added = 0
        duplicates = 0
        for uri in uris:
            clean = str(uri).strip()
            if not clean:
                continue
            if clean not in existing:
                pool.append(clean)
                existing.add(clean)
                added += 1
            else:
                duplicates += 1
        if added > 0:
            self._public_proxies["proxies"] = pool
            self._save_public_proxies_sync()
        return added, duplicates, pool

    def clear_public_proxies(self) -> int:
        count = len(self._public_proxies.get("proxies") or [])
        self._public_proxies = {"proxies": [], "geo": {}}
        self._save_public_proxies_sync()
        return count

    def get_effective_proxy_pool(
        self, user_id: int
    ) -> tuple[list[str], dict[str, str]]:
        """Возвращает объединённый пул (сначала личные прокси пользователя, затем публичные) и карту GeoIP."""
        settings = self.get_user_settings(user_id)
        personal = list(settings.get("proxy_pool") or [])
        public = self.get_public_proxies()
        combined: list[str] = []
        seen: set[str] = set()
        for uri in personal + public:
            if uri and uri not in seen:
                seen.add(uri)
                combined.append(uri)
        geo = self.get_public_proxy_geo()
        geo.update(dict(settings.get("proxy_geo") or {}))
        return combined, geo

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
            return {
                "user_id": self.owner_id,
                "username": username,
                "limit": None,
                "passkey_limit": None,
            }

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
                if entry.get("passkey_limit") is None:
                    entry["passkey_limit"] = self.DEFAULT_PASSKEY_LIMIT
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
                    if entry.get("passkey_limit") is None:
                        entry["passkey_limit"] = self.DEFAULT_PASSKEY_LIMIT
                        changed = True
                    if changed:
                        self._save_licenses_sync()
                    return dict(entry)

            return None

    async def add_or_update_license(
        self,
        target: str,
        limit: int,
        passkey_limit: Optional[int] = None,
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
                if passkey_limit is not None:
                    entry["passkey_limit"] = max(0, int(passkey_limit))
                elif entry.get("passkey_limit") is None:
                    entry["passkey_limit"] = self.DEFAULT_PASSKEY_LIMIT
                self._save_licenses_sync()
                return False, dict(entry)

            pk_val = (
                max(0, int(passkey_limit))
                if passkey_limit is not None
                else self.DEFAULT_PASSKEY_LIMIT
            )
            record: dict[str, Any] = {
                "user_id": uid,
                "username": uname,
                "limit": limit,
                "passkey_limit": pk_val,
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
            if entry.get("passkey_limit") is None:
                entry["passkey_limit"] = self.DEFAULT_PASSKEY_LIMIT
            self._save_licenses_sync()
            return dict(entry)

    async def update_license_passkey_limit(
        self, target: str, new_passkey_limit: int
    ) -> Optional[dict[str, Any]]:
        """Изменяет лимит сохраняемых Ключей доступа (Passkey) для пользователя."""
        uid, uname = self.parse_target(target)
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is None:
                return None
            entry = self._licenses["users"][idx]
            entry["passkey_limit"] = max(0, int(new_passkey_limit))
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
                pk_used = self.count_user_passkeys(uid) if uid is not None else 0
                raw_pk = entry.get("passkey_limit")
                pk_limit = (
                    int(raw_pk) if raw_pk is not None else self.DEFAULT_PASSKEY_LIMIT
                )
                result.append(
                    {
                        "user_id": uid,
                        "username": entry.get("username"),
                        "limit": entry.get("limit", 0),
                        "used": used,
                        "passkey_limit": max(0, pk_limit),
                        "passkeys_used": pk_used,
                    }
                )
            return result

    async def get_license(self, target: str) -> Optional[dict[str, Any]]:
        uid, uname = self.parse_target(target)
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is None:
                return None
            entry = dict(self._licenses["users"][idx])
            e_uid = entry.get("user_id")
            entry["used"] = self.count_user_accounts(e_uid) if e_uid is not None else 0
            entry["passkeys_used"] = (
                self.count_user_passkeys(e_uid) if e_uid is not None else 0
            )
            if entry.get("passkey_limit") is None:
                entry["passkey_limit"] = self.DEFAULT_PASSKEY_LIMIT
            return entry

    async def clear_all_licenses(self) -> int:
        async with self._lock:
            count = len(self._licenses["users"])
            self._licenses["users"] = []
            self._save_licenses_sync()
            return count

    @staticmethod
    def license_key(entry: dict[str, Any]) -> str:
        if entry.get("user_id") is not None:
            return f"u:{entry['user_id']}"
        return f"n:{entry.get('username') or ''}"

    @staticmethod
    def parse_license_key(key: str) -> str:
        if key.startswith("u:"):
            return key[2:]
        if key.startswith("n:"):
            return f"@{key[2:]}"
        return key

    async def get_open_ticket_for_user(
        self, user_id: int
    ) -> Optional[dict[str, Any]]:
        async with self._lock:
            for t in reversed(self._tickets["tickets"]):
                if t.get("user_id") == user_id and t.get("status") == "open":
                    return json.loads(json.dumps(t))
            return None

    async def get_or_create_open_ticket(
        self, user_id: int, username: Optional[str], full_name: str
    ) -> tuple[bool, dict[str, Any]]:
        clean_uname = username.lstrip("@").lower() if username else None
        async with self._lock:
            for t in reversed(self._tickets["tickets"]):
                if t.get("user_id") == user_id and t.get("status") == "open":
                    changed = False
                    if clean_uname and t.get("username") != clean_uname:
                        t["username"] = clean_uname
                        changed = True
                    if full_name and t.get("full_name") != full_name:
                        t["full_name"] = full_name
                        changed = True
                    if changed:
                        self._save_tickets_sync()
                    return False, json.loads(json.dumps(t))

            now_ts = int(time.time())
            tid = int(self._tickets.get("next_id", 1))
            self._tickets["next_id"] = tid + 1
            ticket: dict[str, Any] = {
                "id": tid,
                "user_id": int(user_id),
                "username": clean_uname,
                "full_name": full_name or "Пользователь",
                "status": "open",
                "created_at": now_ts,
                "updated_at": now_ts,
                "messages": [],
                "admin_msg_ids": [],
            }
            self._tickets["tickets"].append(ticket)
            self._save_tickets_sync()
            return True, json.loads(json.dumps(ticket))

    async def get_ticket(self, ticket_id: int) -> Optional[dict[str, Any]]:
        async with self._lock:
            for t in self._tickets["tickets"]:
                if int(t.get("id", 0)) == int(ticket_id):
                    return json.loads(json.dumps(t))
            return None

    async def list_tickets(
        self, status: Optional[str] = None
    ) -> list[dict[str, Any]]:
        async with self._lock:
            items = [
                json.loads(json.dumps(t))
                for t in self._tickets["tickets"]
                if status is None or t.get("status") == status
            ]
            items.sort(
                key=lambda x: (int(x.get("updated_at", 0)), int(x.get("id", 0))),
                reverse=True,
            )
            return items

    async def count_tickets(self) -> tuple[int, int]:
        async with self._lock:
            open_cnt = sum(
                1 for t in self._tickets["tickets"] if t.get("status") == "open"
            )
            closed_cnt = sum(
                1 for t in self._tickets["tickets"] if t.get("status") == "closed"
            )
            return open_cnt, closed_cnt

    async def add_ticket_message(
        self,
        ticket_id: int,
        sender: str,
        text: str,
        media_type: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        async with self._lock:
            for t in self._tickets["tickets"]:
                if int(t.get("id", 0)) == int(ticket_id):
                    now_ts = int(time.time())
                    t.setdefault("messages", []).append(
                        {
                            "sender": sender,
                            "text": text,
                            "media_type": media_type,
                            "created_at": now_ts,
                        }
                    )
                    t["updated_at"] = now_ts
                    self._save_tickets_sync()
                    return json.loads(json.dumps(t))
            return None

    async def bind_admin_message(self, ticket_id: int, admin_msg_id: int) -> None:
        async with self._lock:
            for t in self._tickets["tickets"]:
                if int(t.get("id", 0)) == int(ticket_id):
                    ids = t.setdefault("admin_msg_ids", [])
                    if int(admin_msg_id) not in ids:
                        ids.append(int(admin_msg_id))
                        if len(ids) > 100:
                            del ids[:-100]
                        self._save_tickets_sync()
                    return

    async def find_ticket_by_admin_msg_id(
        self, admin_msg_id: int
    ) -> Optional[dict[str, Any]]:
        target_id = int(admin_msg_id)
        async with self._lock:
            for t in self._tickets["tickets"]:
                if target_id in (t.get("admin_msg_ids") or []):
                    return json.loads(json.dumps(t))
            return None

    async def set_ticket_status(
        self, ticket_id: int, status: str
    ) -> Optional[dict[str, Any]]:
        norm = "closed" if status == "closed" else "open"
        async with self._lock:
            for t in self._tickets["tickets"]:
                if int(t.get("id", 0)) == int(ticket_id):
                    t["status"] = norm
                    t["updated_at"] = int(time.time())
                    self._save_tickets_sync()
                    return json.loads(json.dumps(t))
            return None

    async def delete_ticket(self, ticket_id: int) -> Optional[dict[str, Any]]:
        async with self._lock:
            tickets = self._tickets.get("tickets") or []
            for idx, t in enumerate(tickets):
                if int(t.get("id", 0)) == int(ticket_id):
                    removed = tickets.pop(idx)
                    self._save_tickets_sync()
                    return json.loads(json.dumps(removed))
            return None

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
            meta.setdefault("spamblock_status", None)
            meta.setdefault("spamblock_has", None)
            meta.setdefault("added_at", int(session_file.stat().st_mtime))
            accounts.append(meta)

        accounts.sort(
            key=lambda x: (int(x.get("added_at", 0)), str(x.get("account_id", ""))),
            reverse=True,
        )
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
        meta.setdefault("spamblock_status", None)
        meta.setdefault("spamblock_has", None)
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

    def append_account_event(
        self, user_id: int, account_id: str, action: str, details: str = ""
    ) -> None:
        existing = self.get_account(user_id, account_id)
        if existing is None:
            return
        history = list(existing.get("history") or [])
        history.append(
            {
                "ts": int(time.time()),
                "action": str(action)[:60],
                "details": str(details)[:160],
            }
        )
        if len(history) > 30:
            history = history[-30:]
        existing["history"] = history
        _, json_path = self.get_account_paths(user_id, account_id)
        self._write_json_sync(json_path, existing)

    @staticmethod
    def _normalize_tag(tag: str) -> str:
        t = (tag or "").strip().lstrip("#").strip()
        return t[:24]

    def add_account_tag(
        self, user_id: int, account_id: str, tag: str
    ) -> Optional[dict[str, Any]]:
        norm = self._normalize_tag(tag)
        if not norm:
            return self.get_account(user_id, account_id)
        existing = self.get_account(user_id, account_id)
        if existing is None:
            return None
        tags = [str(x).strip() for x in (existing.get("tags") or []) if str(x).strip()]
        if not any(x.lower() == norm.lower() for x in tags):
            tags.append(norm)
        existing["tags"] = tags[:12]
        _, json_path = self.get_account_paths(user_id, account_id)
        self._write_json_sync(json_path, existing)
        return existing

    def remove_account_tag(
        self, user_id: int, account_id: str, tag: str
    ) -> Optional[dict[str, Any]]:
        norm = self._normalize_tag(tag).lower()
        existing = self.get_account(user_id, account_id)
        if existing is None:
            return None
        tags = [
            str(x).strip()
            for x in (existing.get("tags") or [])
            if str(x).strip() and str(x).strip().lower() != norm
        ]
        existing["tags"] = tags
        _, json_path = self.get_account_paths(user_id, account_id)
        self._write_json_sync(json_path, existing)
        return existing

    def set_account_note(
        self, user_id: int, account_id: str, note: str
    ) -> Optional[dict[str, Any]]:
        clean = (note or "").strip()[:400]
        return self.update_account_metadata(user_id, account_id, {"note": clean})

    def list_user_tags(self, user_id: int) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        display: dict[str, str] = {}
        for acc in self.list_user_accounts(user_id):
            for raw_tag in acc.get("tags") or []:
                t = self._normalize_tag(str(raw_tag))
                if not t:
                    continue
                low = t.lower()
                display.setdefault(low, t)
                counts[low] = counts.get(low, 0) + 1
        items = [(display[k], cnt) for k, cnt in counts.items()]
        items.sort(key=lambda x: (-x[1], x[0].lower()))
        return items

    def search_user_accounts(
        self, user_id: int, query: str
    ) -> list[dict[str, Any]]:
        q = (query or "").strip().lower()
        if not q:
            return self.list_user_accounts(user_id)
        q_clean = q.lstrip("@#")
        results: list[dict[str, Any]] = []
        for acc in self.list_user_accounts(user_id):
            haystack_parts = [
                str(acc.get("account_id") or ""),
                str(acc.get("user_id") or ""),
                str(acc.get("phone") or ""),
                str(acc.get("username") or ""),
                str(acc.get("first_name") or ""),
                str(acc.get("last_name") or ""),
                str(acc.get("note") or ""),
                " ".join(str(t) for t in (acc.get("tags") or [])),
            ]
            haystack = " ".join(haystack_parts).lower()
            if q in haystack or (q_clean and q_clean in haystack):
                results.append(acc)
        return results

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

    # --- Ключи доступа (Passkeys) в локальной БД по каждому пользователю ---

    def get_user_passkeys_path(self, user_id: int) -> Path:
        user_dir = self.users_dir / str(int(user_id))
        user_dir.mkdir(parents=True, exist_ok=True)
        return user_dir / "passkeys.json"

    def _load_user_passkeys_sync(self, user_id: int) -> list[dict[str, Any]]:
        path = self.get_user_passkeys_path(user_id)
        if not path.exists():
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("passkeys"), list):
                out: list[dict[str, Any]] = []
                for item in data["passkeys"]:
                    if isinstance(item, dict) and str(item.get("passkey_id") or "").strip():
                        rec = dict(item)
                        rec["owner_user_id"] = int(rec.get("owner_user_id") or user_id)
                        out.append(rec)
                return out
        except (OSError, ValueError, TypeError):
            pass
        return []

    def _save_user_passkeys_sync(
        self, user_id: int, passkeys: list[dict[str, Any]]
    ) -> None:
        path = self.get_user_passkeys_path(user_id)
        self._write_json_sync(path, {"passkeys": passkeys})

    def count_user_passkeys(self, user_id: int) -> int:
        if user_id is None:
            return 0
        path = self.users_dir / str(int(user_id)) / "passkeys.json"
        if not path.exists():
            return 0
        return len(self._load_user_passkeys_sync(int(user_id)))

    async def can_add_passkey(
        self, user_id: int, username: Optional[str] = None
    ) -> tuple[bool, int, Optional[int]]:
        """Возвращает (можно_ли_создать, текущее_колво_ключей, макс_лимит_или_None)."""
        current = self.count_user_passkeys(user_id)
        if user_id == self.owner_id:
            return True, current, None

        lic = await self.resolve_and_bind_user(user_id, username)
        if not lic:
            return False, current, 0
        raw_lim = lic.get("passkey_limit")
        limit = (
            max(0, int(raw_lim))
            if raw_lim is not None
            else self.DEFAULT_PASSKEY_LIMIT
        )
        return current < limit, current, limit

    def list_user_passkeys(self, user_id: int) -> list[dict[str, Any]]:
        items = self._load_user_passkeys_sync(user_id)
        items.sort(key=lambda x: int(x.get("created_at") or 0), reverse=True)
        return items

    def get_user_passkey(
        self, user_id: int, passkey_id: str
    ) -> Optional[dict[str, Any]]:
        pid = str(passkey_id or "").strip()
        if not pid:
            return None
        for item in self._load_user_passkeys_sync(user_id):
            if str(item.get("passkey_id") or "") == pid:
                return dict(item)
        return None

    def find_user_passkey_by_credential(
        self, user_id: int, credential_id: str
    ) -> Optional[dict[str, Any]]:
        cid = str(credential_id or "").strip()
        if not cid:
            return None
        for item in self._load_user_passkeys_sync(user_id):
            if str(item.get("credential_id") or "") == cid or str(item.get("passkey_id") or "") == cid:
                return dict(item)
        return None

    def get_account_passkey(
        self,
        user_id: int,
        account_id: str,
        tg_user_id: Any = None,
    ) -> Optional[dict[str, Any]]:
        acc_id = str(account_id or "").strip()
        tg_uid = str(tg_user_id or "").strip()
        for item in self.list_user_passkeys(user_id):
            it_acc = str(item.get("account_id") or "").strip()
            it_tg = str(item.get("account_user_id") or item.get("account_tg_id") or "").strip()
            if acc_id and (it_acc == acc_id or (it_tg and it_tg == acc_id)):
                return dict(item)
            if tg_uid and (it_tg == tg_uid or it_acc == tg_uid):
                return dict(item)
        return None

    def has_account_passkey(
        self,
        user_id: int,
        account_id: str,
        tg_user_id: Any = None,
    ) -> bool:
        return self.get_account_passkey(user_id, account_id, tg_user_id=tg_user_id) is not None

    async def add_user_passkey(
        self, user_id: int, record: dict[str, Any]
    ) -> dict[str, Any]:
        async with self._lock:
            items = self._load_user_passkeys_sync(user_id)
            clean = dict(record)
            clean["owner_user_id"] = int(user_id)
            clean.setdefault("created_at", int(time.time()))
            pid = str(clean.get("passkey_id") or "").strip()
            new_acc_id = str(clean.get("account_id") or "").strip()
            new_tg_uid = str(clean.get("account_user_id") or clean.get("account_tg_id") or "").strip()
            for existing in items:
                ex_pid = str(existing.get("passkey_id") or "").strip()
                if pid and ex_pid == pid:
                    continue
                ex_acc = str(existing.get("account_id") or "").strip()
                ex_tg = str(existing.get("account_user_id") or existing.get("account_tg_id") or "").strip()
                same_acc = bool(new_acc_id and (ex_acc == new_acc_id or (ex_tg and ex_tg == new_acc_id)))
                same_tg = bool(new_tg_uid and (ex_tg == new_tg_uid or ex_acc == new_tg_uid))
                if same_acc or same_tg:
                    raise ValueError(
                        "Для этого аккаунта уже создан Ключ доступа (максимум 1 ключ на аккаунт)."
                    )
            items = [x for x in items if str(x.get("passkey_id") or "") != pid]
            items.append(clean)
            self._save_user_passkeys_sync(user_id, items)
            return dict(clean)

    async def update_user_passkey(
        self, user_id: int, passkey_id: str, updates: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        pid = str(passkey_id or "").strip()
        if not pid:
            return None
        async with self._lock:
            items = self._load_user_passkeys_sync(user_id)
            for item in items:
                if str(item.get("passkey_id") or "") == pid:
                    item.update(updates)
                    self._save_user_passkeys_sync(user_id, items)
                    return dict(item)
            return None

    async def delete_user_passkey(
        self, user_id: int, passkey_id: str
    ) -> Optional[dict[str, Any]]:
        pid = str(passkey_id or "").strip()
        if not pid:
            return None
        async with self._lock:
            items = self._load_user_passkeys_sync(user_id)
            removed: Optional[dict[str, Any]] = None
            kept: list[dict[str, Any]] = []
            for item in items:
                if str(item.get("passkey_id") or "") == pid and removed is None:
                    removed = dict(item)
                else:
                    kept.append(item)
            if removed is not None:
                self._save_user_passkeys_sync(user_id, kept)
            return removed

    async def delete_invalid_user_passkeys(
        self, user_id: int, target_ids: Optional[set[str]] = None
    ) -> list[dict[str, Any]]:
        """Атомарно удаляет невалидные ключи доступа (по списку ID или по last_check_status == 'invalid')."""
        async with self._lock:
            items = self._load_user_passkeys_sync(user_id)
            removed: list[dict[str, Any]] = []
            kept: list[dict[str, Any]] = []
            for item in items:
                pid = str(item.get("passkey_id") or "")
                st = str(item.get("last_check_status") or "").lower()
                should_drop = (pid in target_ids) if target_ids is not None else (st == "invalid")
                if should_drop:
                    removed.append(dict(item))
                else:
                    kept.append(item)
            if removed:
                self._save_user_passkeys_sync(user_id, kept)
            return removed

    @staticmethod
    def default_user_settings() -> dict[str, Any]:
        return {
            "proxy_pool": [],
            "proxy_mode": "off",
            "proxy_rr_idx": 0,
            "proxy_geo": {},
            "active_tag_filter": "",
            "monitor_enabled": False,
            "monitor_interval_min": 30,
            "monitor_check_sessions": True,
            "monitor_check_spamblock": False,
            "last_monitor_ts": 0,
            "quick_templates": [],
            "auto_setup": {
                "reset_sessions": False,
                "clean_bots_web": False,
                "clear_chats_mode": "none",
                "clear_contacts": False,
                "hide_privacy": False,
                "set_2fa_password": "",
                "auto_passkey": False,
                "reauthorize": False,
                "kill_seller_script": False,
                "bind_login_email": False,
                "bind_recovery_email": False,
            },
            "reauth_prefs": {
                "platform": "ios",
                "bind_login_email": False,
                "bind_recovery_email": False,
            },
            "add_proxy_prefs": {
                "mode": "none",
                "proxy_ref": "",
                "custom_proxy": "",
                "save_proxy": True,
            },
            "batch_tag_tdata_prefs": {
                "account_ids": [],
                "apply_tag": True,
                "tag_label": "",
                "tag_color": "#38bdf8",
                "create_tdata": True,
                "create_session": False,
            },
            "troll_config": {
                "templates_raw": "",
                "active_template_id": "tpl_1",
                "template_sets": [
                    {"id": "tpl_1", "name": "Шаблон 1", "templates_raw": ""}
                ],
                "delay_sec": 5.0,
                "mode": "sequential",
                "mention_user": False,
                "reply_on_reply": False,
                "reply_on_any": False,
                "simulate_typing": True,
                "duration_sec": 0,
                "enabled": True,
                "last_action": "",
                "last_target_user_id": "",
                "last_target_name": "",
                "peer_targets": {},
            },
        }

    @staticmethod
    def normalize_troll_template_sets(
        raw_sets: Any,
        active_id: Any = None,
        fallback_raw: str = "",
    ) -> tuple[list[dict[str, str]], str, str]:
        out: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        if isinstance(raw_sets, list):
            for idx, item in enumerate(raw_sets):
                if not isinstance(item, dict):
                    continue
                sid = str(item.get("id") or f"tpl_{idx + 1}").strip()[:40]
                if not sid:
                    sid = f"tpl_{idx + 1}"
                if sid in seen_ids:
                    sid = f"{sid}_{idx + 1}"
                seen_ids.add(sid)
                name = str(item.get("name") or f"Шаблон {len(out) + 1}").strip()[:60]
                if not name:
                    name = f"Шаблон {len(out) + 1}"
                t_raw = str(item.get("templates_raw") or "")[:30000]
                out.append({"id": sid, "name": name, "templates_raw": t_raw})
                if len(out) >= 50:
                    break
        if not out:
            out.append(
                {
                    "id": "tpl_1",
                    "name": "Шаблон 1",
                    "templates_raw": str(fallback_raw or "")[:30000],
                }
            )
        aid = str(active_id or "").strip()[:40]
        active_item = next((x for x in out if x["id"] == aid), None)
        if active_item is None:
            active_item = out[0]
            aid = active_item["id"]
        return out, aid, active_item["templates_raw"]

    def get_user_settings_path(self, user_id: int) -> Path:
        user_dir = self.users_dir / str(user_id)
        user_dir.mkdir(parents=True, exist_ok=True)
        return user_dir / "settings.json"

    def get_user_settings(self, user_id: int) -> dict[str, Any]:
        defaults = self.default_user_settings()
        path = self.get_user_settings_path(user_id)
        if not path.exists():
            return defaults
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict):
                return defaults
        except (OSError, ValueError, TypeError):
            return defaults

        merged = dict(defaults)
        for k in (
            "proxy_mode",
            "proxy_rr_idx",
            "active_tag_filter",
            "monitor_enabled",
            "monitor_interval_min",
            "monitor_check_sessions",
            "monitor_check_spamblock",
            "last_monitor_ts",
        ):
            if k in loaded:
                merged[k] = loaded[k]
        if isinstance(loaded.get("proxy_geo"), dict):
            merged["proxy_geo"] = {
                str(k): str(v) for k, v in loaded["proxy_geo"].items() if str(k).strip()
            }
        if isinstance(loaded.get("proxy_pool"), list):
            merged["proxy_pool"] = [
                str(x).strip() for x in loaded["proxy_pool"] if str(x).strip()
            ]
        if isinstance(loaded.get("quick_templates"), list):
            tpls: list[dict[str, str]] = []
            for item in loaded["quick_templates"]:
                if isinstance(item, dict) and str(item.get("text") or "").strip():
                    tpls.append(
                        {
                            "id": str(item.get("id") or ""),
                            "title": str(item.get("title") or "").strip()[:60],
                            "text": str(item.get("text") or "").strip()[:2000],
                        }
                    )
            merged["quick_templates"] = tpls[:50]
        if isinstance(loaded.get("auto_setup"), dict):
            auto = dict(defaults["auto_setup"])
            auto.update(loaded["auto_setup"])
            if "clean_bots_web" not in loaded["auto_setup"] and auto.get("reset_sessions"):
                auto["clean_bots_web"] = True
            merged["auto_setup"] = auto
        if isinstance(loaded.get("reauth_prefs"), dict):
            rp = dict(defaults["reauth_prefs"])
            rp.update(loaded["reauth_prefs"])
            merged["reauth_prefs"] = rp
        elif isinstance(loaded.get("auto_setup"), dict):
            merged["reauth_prefs"] = {
                "platform": "ios",
                "bind_login_email": bool(merged["auto_setup"].get("bind_login_email", False)),
                "bind_recovery_email": bool(merged["auto_setup"].get("bind_recovery_email", False)),
            }
        if isinstance(loaded.get("add_proxy_prefs"), dict):
            ap = dict(defaults["add_proxy_prefs"])
            raw_ap = loaded["add_proxy_prefs"]
            ap_mode = str(raw_ap.get("mode") or "none").strip().lower()
            if ap_mode in ("auto_country", "auto_rr", "pool_pick", "custom", "none"):
                ap["mode"] = ap_mode
            if "proxy_ref" in raw_ap:
                ap["proxy_ref"] = str(raw_ap.get("proxy_ref") or "").strip()[:120]
            if "custom_proxy" in raw_ap:
                ap["custom_proxy"] = str(raw_ap.get("custom_proxy") or "").strip()[:500]
            if "save_proxy" in raw_ap:
                ap["save_proxy"] = bool(raw_ap.get("save_proxy"))
            merged["add_proxy_prefs"] = ap
        if isinstance(loaded.get("batch_tag_tdata_prefs"), dict):
            bt = dict(defaults["batch_tag_tdata_prefs"])
            raw_bt = loaded["batch_tag_tdata_prefs"]
            if isinstance(raw_bt.get("account_ids"), list):
                bt["account_ids"] = [
                    str(x).strip()[:80] for x in raw_bt["account_ids"] if str(x).strip()
                ][:500]
            if "apply_tag" in raw_bt:
                bt["apply_tag"] = bool(raw_bt.get("apply_tag"))
            if "tag_label" in raw_bt:
                bt["tag_label"] = str(raw_bt.get("tag_label") or "").strip().lstrip("#").strip()[:8]
            if "tag_color" in raw_bt:
                bt["tag_color"] = str(raw_bt.get("tag_color") or "").strip()[:80]
            if "create_tdata" in raw_bt:
                bt["create_tdata"] = bool(raw_bt.get("create_tdata"))
            if "create_session" in raw_bt:
                bt["create_session"] = bool(raw_bt.get("create_session"))
            merged["batch_tag_tdata_prefs"] = bt
        if isinstance(loaded.get("troll_config"), dict):
            tc = dict(defaults["troll_config"])
            tc.update(loaded["troll_config"])
            raw_pt = tc.get("peer_targets")
            tc["peer_targets"] = dict(raw_pt) if isinstance(raw_pt, dict) else {}
            norm_sets, norm_aid, norm_raw = self.normalize_troll_template_sets(
                tc.get("template_sets"),
                tc.get("active_template_id"),
                str(tc.get("templates_raw") or ""),
            )
            tc["template_sets"] = norm_sets
            tc["active_template_id"] = norm_aid
            if "templates_raw" not in loaded["troll_config"] or not str(tc.get("templates_raw") or "").strip():
                tc["templates_raw"] = norm_raw
            merged["troll_config"] = tc
        return merged

    def update_user_settings(
        self, user_id: int, updates: dict[str, Any]
    ) -> dict[str, Any]:
        current = self.get_user_settings(user_id)
        for k, v in updates.items():
            if k == "auto_setup" and isinstance(v, dict):
                auto = dict(current.get("auto_setup") or {})
                auto.update(v)
                current["auto_setup"] = auto
            elif k == "reauth_prefs" and isinstance(v, dict):
                rp = dict(current.get("reauth_prefs") or {})
                rp.update(v)
                current["reauth_prefs"] = rp
            elif k == "add_proxy_prefs" and isinstance(v, dict):
                ap = dict(current.get("add_proxy_prefs") or {})
                ap.update(v)
                current["add_proxy_prefs"] = ap
            elif k == "batch_tag_tdata_prefs" and isinstance(v, dict):
                bt = dict(current.get("batch_tag_tdata_prefs") or {})
                bt.update(v)
                current["batch_tag_tdata_prefs"] = bt
            elif k == "troll_config" and isinstance(v, dict):
                tc = dict(current.get("troll_config") or {})
                merged_pt = dict(tc.get("peer_targets") or {}) if isinstance(tc.get("peer_targets"), dict) else {}
                new_pt = v.get("peer_targets")
                if isinstance(new_pt, dict):
                    for pk, pv in new_pt.items():
                        if str(pk).strip() and isinstance(pv, dict):
                            merged_pt[str(pk).strip()] = pv
                    if len(merged_pt) > 200:
                        for old_k in list(merged_pt.keys())[:-200]:
                            merged_pt.pop(old_k, None)
                existing_sets = tc.get("template_sets")
                existing_aid = tc.get("active_template_id")
                tc.update(v)
                tc["peer_targets"] = merged_pt
                raw_sets = v.get("template_sets") if isinstance(v.get("template_sets"), list) else existing_sets
                raw_aid = v.get("active_template_id") if v.get("active_template_id") is not None else existing_aid
                norm_sets, norm_aid, norm_raw = self.normalize_troll_template_sets(
                    raw_sets,
                    raw_aid,
                    str(tc.get("templates_raw") or ""),
                )
                if "templates_raw" in v and "template_sets" not in v:
                    for item in norm_sets:
                        if item["id"] == norm_aid:
                            item["templates_raw"] = str(v.get("templates_raw") or "")[:30000]
                            norm_raw = item["templates_raw"]
                            break
                elif "active_template_id" in v and "templates_raw" not in v:
                    tc["templates_raw"] = norm_raw
                tc["template_sets"] = norm_sets
                tc["active_template_id"] = norm_aid
                if not str(tc.get("templates_raw") or "") and norm_raw:
                    tc["templates_raw"] = norm_raw
                current["troll_config"] = tc
            else:
                current[k] = v
        path = self.get_user_settings_path(user_id)
        self._write_json_sync(path, current)
        return current

    def load_troll_jobs(self) -> list[dict[str, Any]]:
        self.ensure_dirs()
        try:
            with open(self.troll_jobs_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("jobs"), list):
                return [dict(item) for item in data["jobs"] if isinstance(item, dict)]
        except (OSError, ValueError, TypeError):
            pass
        return []

    def save_troll_jobs(self, jobs: list[dict[str, Any]]) -> None:
        self.ensure_dirs()
        clean_jobs = [dict(item) for item in (jobs or []) if isinstance(item, dict)]
        self._write_json_sync(self.troll_jobs_file, {"jobs": clean_jobs})

    def pop_next_proxy_from_pool(
        self, user_id: int, force: bool = False, include_public: bool = True
    ) -> Optional[str]:
        settings = self.get_user_settings(user_id)
        if include_public:
            pool, _ = self.get_effective_proxy_pool(user_id)
        else:
            pool = list(settings.get("proxy_pool") or [])
        if not pool:
            return None
        if not force and settings.get("proxy_mode") != "round_robin":
            return None
        idx = int(settings.get("proxy_rr_idx") or 0) % len(pool)
        proxy_str = pool[idx]
        self.update_user_settings(user_id, {"proxy_rr_idx": (idx + 1) % len(pool)})
        return proxy_str

    def pop_next_public_proxy(self, user_id: int) -> Optional[str]:
        pool = self.get_public_proxies()
        if not pool:
            return None
        settings = self.get_user_settings(user_id)
        idx = int(settings.get("proxy_rr_idx") or 0) % len(pool)
        proxy_str = pool[idx]
        self.update_user_settings(user_id, {"proxy_rr_idx": (idx + 1) % len(pool)})
        return proxy_str

    def list_all_user_ids_with_accounts(self) -> list[int]:
        if not self.users_dir.exists():
            return []
        result: list[int] = []
        for item in self.users_dir.iterdir():
            if item.is_dir() and item.name.isdigit():
                uid = int(item.name)
                if self.count_user_accounts(uid) > 0:
                    result.append(uid)
        return result

    def _create_backup_zip_sync(self, dest_zip_path: Path) -> Path:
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

    async def create_backup_zip(self, dest_zip_path: Path) -> Path:
        async with self._lock:
            return await asyncio.to_thread(self._create_backup_zip_sync, dest_zip_path)

    def _restore_backup_zip_sync(self, src_zip_path: Path, staging_dir: Path) -> None:
        if not zipfile.is_zipfile(src_zip_path):
            raise ValueError("Файл не является корректным ZIP-архивом.")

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

        source_root = staging_dir
        if not (staging_dir / "licenses.json").exists():
            nested_data = staging_dir / "data"
            if (nested_data / "licenses.json").exists():
                source_root = nested_data
            else:
                raise ValueError(
                    "Некорректная структура архива: отсутствует файл licenses.json."
                )

        try:
            with open(source_root / "licenses.json", "r", encoding="utf-8") as f:
                parsed = json.load(f)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("users"), list):
                raise ValueError("Поврежденный формат licenses.json в архиве.")
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError(f"Ошибка чтения licenses.json: {exc}") from exc

        self.data_dir.mkdir(parents=True, exist_ok=True)
        for item in list(self.data_dir.iterdir()):
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()

        for item in source_root.iterdir():
            dest = self.data_dir / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dest)

        self._load_licenses_sync()
        self._load_tickets_sync()
        self._load_public_proxies_sync()

    async def restore_backup_zip(self, src_zip_path: Path, staging_dir: Path) -> None:
        async with self._lock:
            await asyncio.to_thread(self._restore_backup_zip_sync, src_zip_path, staging_dir)
