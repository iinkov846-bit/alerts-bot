import asyncio
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Optional


class LocalStorage:
    """Локальное файловое хранилище лицензий, публичных прокси и аккаунтов в папке ./data/."""

    def __init__(self, data_dir: Path, owner_id: int) -> None:
        self.data_dir = data_dir
        self.owner_id = owner_id
        self.licenses_file = self.data_dir / "licenses.json"
        self.tickets_file = self.data_dir / "tickets.json"
        self.public_proxies_file = self.data_dir / "public_proxies.json"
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
                    exp_raw = item.get("expires_at")
                    expires_at: Optional[int] = None
                    if exp_raw is not None and exp_raw != "":
                        try:
                            exp_int = int(exp_raw)
                            if exp_int > 0:
                                expires_at = exp_int
                        except (ValueError, TypeError):
                            expires_at = None
                    note_raw = item.get("note")
                    note_str = str(note_raw).strip()[:120] if note_raw else None
                    rec_item: dict[str, Any] = {
                        "user_id": int(uid) if uid is not None else None,
                        "username": str(uname).lstrip("@").lower() if uname else None,
                        "limit": max(0, limit),
                    }
                    if expires_at is not None:
                        rec_item["expires_at"] = expires_at
                    if note_str:
                        rec_item["note"] = note_str
                    normalized.append(rec_item)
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

    @staticmethod
    def is_license_expired(entry: dict[str, Any], now_ts: Optional[int] = None) -> bool:
        exp = entry.get("expires_at")
        if exp is None:
            return False
        try:
            exp_int = int(exp)
        except (ValueError, TypeError):
            return False
        cur = int(time.time()) if now_ts is None else int(now_ts)
        return exp_int > 0 and cur > exp_int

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
                if self.is_license_expired(entry):
                    return None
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
                    if self.is_license_expired(entry):
                        return None
                    return dict(entry)

            return None

    async def add_or_update_license(
        self,
        target: str,
        limit: int,
        *,
        expires_at: Optional[int] = None,
        update_expires: bool = False,
        note: Optional[str] = None,
        update_note: bool = False,
    ) -> tuple[bool, dict[str, Any]]:
        """Выдает доступ или обновляет существующую лицензию. Возвращает (created, record)."""
        uid, uname = self.parse_target(target)
        clean_limit = max(0, min(10000, int(limit)))
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is not None:
                entry = self._licenses["users"][idx]
                if uid is not None and entry.get("user_id") is None:
                    entry["user_id"] = uid
                if uname is not None:
                    entry["username"] = uname
                entry["limit"] = clean_limit
                if update_expires:
                    if expires_at is not None and int(expires_at) > 0:
                        entry["expires_at"] = int(expires_at)
                    else:
                        entry.pop("expires_at", None)
                if update_note:
                    clean_note = str(note or "").strip()[:120]
                    if clean_note:
                        entry["note"] = clean_note
                    else:
                        entry.pop("note", None)
                self._save_licenses_sync()
                return False, dict(entry)

            record: dict[str, Any] = {
                "user_id": uid,
                "username": uname,
                "limit": clean_limit,
            }
            if expires_at is not None and int(expires_at) > 0:
                record["expires_at"] = int(expires_at)
            clean_note = str(note or "").strip()[:120]
            if clean_note:
                record["note"] = clean_note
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
            entry["limit"] = max(0, min(10000, int(new_limit)))
            self._save_licenses_sync()
            return dict(entry)

    async def update_license_details(
        self,
        target: str,
        *,
        limit: Optional[int] = None,
        limit_delta: Optional[int] = None,
        expires_mode: str = "keep",
        expires_days: Optional[int] = None,
        expires_days_delta: Optional[int] = None,
        note: Optional[str] = None,
        update_note: bool = False,
        new_username: Optional[str] = None,
        update_username: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Точечное редактирование лицензии (лимит, дельта, срок действия, заметка, username)."""
        uid, uname = self.parse_target(target)
        now_ts = int(time.time())
        async with self._lock:
            idx = self._find_entry_index(uid, uname)
            if idx is None:
                return None
            entry = self._licenses["users"][idx]
            if limit is not None:
                entry["limit"] = max(0, min(10000, int(limit)))
            elif limit_delta is not None:
                cur_lim = int(entry.get("limit", 0))
                entry["limit"] = max(0, min(10000, cur_lim + int(limit_delta)))

            mode = (expires_mode or "keep").strip().lower()
            if mode == "unlimited":
                entry.pop("expires_at", None)
            elif mode == "set_days" and expires_days is not None:
                days = max(1, min(3650, int(expires_days)))
                entry["expires_at"] = now_ts + days * 86400
            elif mode == "add_days" and expires_days_delta is not None:
                delta_d = max(-3650, min(3650, int(expires_days_delta)))
                cur_exp = entry.get("expires_at")
                if cur_exp is not None:
                    base_ts = int(cur_exp)
                    if delta_d > 0 and base_ts < now_ts:
                        base_ts = now_ts
                    new_exp = base_ts + delta_d * 86400
                    entry["expires_at"] = max(now_ts, new_exp) if delta_d > 0 else max(1, new_exp)
                elif delta_d > 0:
                    entry["expires_at"] = now_ts + delta_d * 86400

            if update_note:
                clean_note = str(note or "").strip()[:120]
                if clean_note:
                    entry["note"] = clean_note
                else:
                    entry.pop("note", None)

            if update_username:
                clean_un = str(new_username or "").strip().lstrip("@").lower()
                if clean_un:
                    entry["username"] = clean_un
                elif entry.get("user_id") is not None:
                    entry["username"] = None

            self._save_licenses_sync()
            res = dict(entry)
            e_uid = res.get("user_id")
            res["used"] = self.count_user_accounts(e_uid) if e_uid is not None else 0
            res["expired"] = self.is_license_expired(res, now_ts)
            return res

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
        now_ts = int(time.time())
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
                        "expires_at": entry.get("expires_at"),
                        "note": entry.get("note") or "",
                        "expired": self.is_license_expired(entry, now_ts),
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
            entry["expired"] = self.is_license_expired(entry)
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
            "monitor_enabled": False,
            "monitor_interval_min": 30,
            "monitor_check_sessions": True,
            "monitor_check_spamblock": False,
            "last_monitor_ts": 0,
            "quick_templates": [],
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

    def list_all_known_user_ids(self, include_owner: bool = False) -> list[int]:
        """Собирает все известные Telegram user_id пользователей бота (лицензии, тикеты, data/users/)."""
        uids: set[int] = set()
        for entry in self._licenses.get("users") or []:
            uid = entry.get("user_id")
            if uid is not None:
                try:
                    val = int(uid)
                    if val > 0:
                        uids.add(val)
                except (ValueError, TypeError):
                    pass
        for t in self._tickets.get("tickets") or []:
            uid = t.get("user_id")
            if uid is not None:
                try:
                    val = int(uid)
                    if val > 0:
                        uids.add(val)
                except (ValueError, TypeError):
                    pass
        if self.users_dir.exists():
            for item in self.users_dir.iterdir():
                if item.is_dir() and item.name.isdigit():
                    val = int(item.name)
                    if val > 0:
                        uids.add(val)
        if include_owner and self.owner_id > 0:
            uids.add(int(self.owner_id))
        elif not include_owner:
            uids.discard(int(self.owner_id))
        return sorted(uids)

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
