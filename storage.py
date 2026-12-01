import asyncio
import json
import os
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


class LocalStorage:
    """Локальное файловое хранилище лицензий и аккаунтов в папке ./data/."""

    def __init__(self, data_dir: Path, owner_id: int) -> None:
        self.data_dir = data_dir
        self.owner_id = owner_id
        self.licenses_file = self.data_dir / "licenses.json"
        self.tickets_file = self.data_dir / "tickets.json"
        self.users_dir = self.data_dir / "users"
        self._lock = asyncio.Lock()
        self._licenses: dict[str, list[dict[str, Any]]] = {"users": []}
        self._tickets: dict[str, Any] = {"next_id": 1, "tickets": []}
        self.ensure_dirs()
        self._load_licenses_sync()
        self._load_tickets_sync()

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.users_dir.mkdir(parents=True, exist_ok=True)
        if not self.licenses_file.exists():
            self._write_json_sync(self.licenses_file, {"users": []})
        if not self.tickets_file.exists():
            self._write_json_sync(self.tickets_file, {"next_id": 1, "tickets": []})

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

    async def reload(self) -> None:
        async with self._lock:
            self._load_licenses_sync()
            self._load_tickets_sync()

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

    async def get_license(self, target: str) -> Optional[dict[str, Any]]:
        uid, uname = self.parse_target(target)
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is None:
                return None
            entry = dict(self._licenses["users"][idx])
            e_uid = entry.get("user_id")
            entry["used"] = self.count_user_accounts(e_uid) if e_uid is not None else 0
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

    @staticmethod
    def default_user_settings() -> dict[str, Any]:
        return {
            "proxy_pool": [],
            "proxy_mode": "off",
            "proxy_rr_idx": 0,
            "proxy_geo": {},
            "active_tag_filter": "",
            "ovpn_profiles": [],
            "active_ovpn_id": None,
            "monitor_enabled": False,
            "monitor_interval_min": 30,
            "monitor_check_sessions": True,
            "monitor_check_spamblock": False,
            "last_monitor_ts": 0,
            "auto_setup": {
                "reset_sessions": False,
                "clear_chats_mode": "none",
                "clear_contacts": False,
                "hide_privacy": False,
                "set_2fa_password": "",
            },
        }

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
            "active_ovpn_id",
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
        if isinstance(loaded.get("ovpn_profiles"), list):
            merged["ovpn_profiles"] = [
                dict(x) for x in loaded["ovpn_profiles"] if isinstance(x, dict) and x.get("id")
            ]
        if isinstance(loaded.get("auto_setup"), dict):
            auto = dict(defaults["auto_setup"])
            auto.update(loaded["auto_setup"])
            merged["auto_setup"] = auto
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
            else:
                current[k] = v
        path = self.get_user_settings_path(user_id)
        self._write_json_sync(path, current)
        return current

    def pop_next_proxy_from_pool(
        self, user_id: int, force: bool = False
    ) -> Optional[str]:
        settings = self.get_user_settings(user_id)
        pool = list(settings.get("proxy_pool") or [])
        if not pool:
            return None
        if not force and settings.get("proxy_mode") != "round_robin":
            return None
        idx = int(settings.get("proxy_rr_idx") or 0) % len(pool)
        proxy_str = pool[idx]
        self.update_user_settings(user_id, {"proxy_rr_idx": (idx + 1) % len(pool)})
        return proxy_str

    def get_user_ovpn_dir(self, user_id: int) -> Path:
        ovpn_dir = self.users_dir / str(user_id) / "ovpn"
        ovpn_dir.mkdir(parents=True, exist_ok=True)
        return ovpn_dir

    def get_ovpn_paths(self, user_id: int, ovpn_id: str) -> tuple[Path, Path]:
        safe_id = "".join(c for c in str(ovpn_id) if c.isalnum() or c in ("_", "-"))
        ovpn_dir = self.get_user_ovpn_dir(user_id)
        return ovpn_dir / f"{safe_id}.ovpn", ovpn_dir / f"{safe_id}.auth"

    def list_ovpn_profiles(self, user_id: int) -> list[dict[str, Any]]:
        s = self.get_user_settings(user_id)
        return list(s.get("ovpn_profiles") or [])

    def get_ovpn_profile(self, user_id: int, ovpn_id: str) -> Optional[dict[str, Any]]:
        for prof in self.list_ovpn_profiles(user_id):
            if str(prof.get("id")) == str(ovpn_id):
                return prof
        return None

    def save_ovpn_profile(
        self,
        user_id: int,
        name: str,
        raw_ovpn: str,
        parsed_meta: dict[str, Any],
        username: str = "",
        password: str = "",
    ) -> dict[str, Any]:
        ovpn_id = f"ovpn_{uuid.uuid4().hex[:8]}"
        ovpn_path, auth_path = self.get_ovpn_paths(user_id, ovpn_id)
        ovpn_path.write_text(raw_ovpn, encoding="utf-8")
        has_creds = False
        if username or password:
            auth_path.write_text(f"{username}\n{password}\n", encoding="utf-8")
            try:
                os.chmod(auth_path, 0o600)
            except OSError:
                pass
            has_creds = True

        profile: dict[str, Any] = {
            "id": ovpn_id,
            "name": str(name or f"{ovpn_id}.ovpn").strip()[:80],
            "remotes": list(parsed_meta.get("remotes") or []),
            "proto": str(parsed_meta.get("proto") or "udp"),
            "dev": str(parsed_meta.get("dev") or "tun"),
            "cipher": str(parsed_meta.get("cipher") or ""),
            "requires_auth": bool(parsed_meta.get("requires_auth")),
            "has_inline_auth": bool(parsed_meta.get("has_inline_auth")),
            "has_creds": has_creds,
            "auth_username": str(username or ""),
            "embedded_proxy": parsed_meta.get("embedded_proxy"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        profiles = self.list_ovpn_profiles(user_id)
        profiles.append(profile)
        self.update_user_settings(user_id, {"ovpn_profiles": profiles})
        return profile

    def set_ovpn_credentials(
        self, user_id: int, ovpn_id: str, username: str, password: str
    ) -> Optional[dict[str, Any]]:
        profiles = self.list_ovpn_profiles(user_id)
        target: Optional[dict[str, Any]] = None
        for prof in profiles:
            if str(prof.get("id")) == str(ovpn_id):
                target = prof
                break
        if target is None:
            return None
        _, auth_path = self.get_ovpn_paths(user_id, ovpn_id)
        auth_path.write_text(f"{username}\n{password}\n", encoding="utf-8")
        try:
            os.chmod(auth_path, 0o600)
        except OSError:
            pass
        target["has_creds"] = True
        target["auth_username"] = str(username)
        self.update_user_settings(user_id, {"ovpn_profiles": profiles})
        return target

    def delete_ovpn_profile(self, user_id: int, ovpn_id: str) -> bool:
        s = self.get_user_settings(user_id)
        profiles = list(s.get("ovpn_profiles") or [])
        new_profiles = [p for p in profiles if str(p.get("id")) != str(ovpn_id)]
        if len(new_profiles) == len(profiles):
            return False
        ovpn_path, auth_path = self.get_ovpn_paths(user_id, ovpn_id)
        for p in (ovpn_path, auth_path):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
        updates: dict[str, Any] = {"ovpn_profiles": new_profiles}
        if str(s.get("active_ovpn_id") or "") == str(ovpn_id):
            updates["active_ovpn_id"] = None
        self.update_user_settings(user_id, updates)
        return True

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
            self._load_tickets_sync()
