#!/usr/bin/env python3
"""
Standalone TON/GRAM transfer signer webhook for TgAccountManager.

Usage:
  1. pip install aiohttp tonutils   (or: pip install aiohttp tonsdk)
  2. Export env vars (never commit secrets!):
       export GRAM_TRANSFER_WEBHOOK_SECRET="change-me-long-random-secret"
       export TONCENTER_API_KEY="optional-toncenter-api-key"
       export WALLET_RELAY_MNEMONIC="word1 word2 ... word24"
       # Or per-account keys (ID normalized to UPPER_SNAKE_CASE):
       # export WALLET_MNEMONIC_<ACCOUNT_ID>="word1 word2 ... word24"
       export SIGNER_HOST="127.0.0.1"
       export SIGNER_PORT="8787"
  3. Run:
       python3 gram_signer_server.py
  4. Point webapp_server.py to this service:
       export GRAM_TRANSFER_WEBHOOK="http://127.0.0.1:8787/send"
       export GRAM_TRANSFER_WEBHOOK_ALLOW_LOCAL="1"
       export GRAM_TRANSFER_WEBHOOK_SECRET="change-me-long-random-secret"
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
from typing import Any

from aiohttp import ClientSession, ClientTimeout, web

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("gram_signer")


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _pick_mnemonic(account_id: str) -> str:
    safe_id = re.sub(r"[^A-Za-z0-9]+", "_", str(account_id or "").strip()).strip("_").upper()
    if safe_id:
        per_acc = (os.environ.get(f"WALLET_MNEMONIC_{safe_id}") or "").strip()
        if per_acc:
            return per_acc
    return (
        os.environ.get("WALLET_RELAY_MNEMONIC")
        or os.environ.get("TON_WALLET_MNEMONIC")
        or ""
    ).strip()


def _verify_signature(body_bytes: bytes, signature_header: str, secret: str) -> bool:
    if not secret:
        return True
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    provided = signature_header[7:].strip()
    return hmac.compare_digest(expected, provided)


async def _send_ton_tonutils(mnemonic: str, to_address: str, amount_ton: float) -> str:
    from tonutils.client import ToncenterV2Client
    from tonutils.wallet import WalletV4R2

    api_key = (os.environ.get("TONCENTER_API_KEY") or "").strip() or None
    client = ToncenterV2Client(api_key=api_key, is_testnet=False)
    wallet, _pub, _priv, _mnem = WalletV4R2.from_mnemonic(client, mnemonic.split())
    tx_hash = await wallet.transfer(
        destination=to_address,
        amount=float(amount_ton),
    )
    return str(tx_hash or "")


async def _send_ton_tonsdk(mnemonic: str, to_address: str, amount_ton: float) -> str:
    from tonsdk.contract.wallet import Wallets, WalletVersionEnum
    from tonsdk.utils import to_nano

    _mnem, _pub, _priv, wallet = Wallets.from_mnemonics(
        mnemonic.split(), WalletVersionEnum.v4r2, 0
    )
    api_key = (os.environ.get("TONCENTER_API_KEY") or "").strip()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    base_url = "https://toncenter.com/api/v2"
    src_addr = wallet.address.to_string(True, True, True)
    async with ClientSession(timeout=ClientTimeout(total=25)) as sess:
        async with sess.get(
            f"{base_url}/runGetMethod",
            params={"address": src_addr, "method": "seqno", "stack": "[]"},
            headers=headers,
        ) as sr:
            sdata = await sr.json()
        seqno = 0
        try:
            stack = (sdata.get("result") or {}).get("stack") or []
            if stack and len(stack[0]) >= 2:
                seqno = int(str(stack[0][1]), 16)
        except Exception:
            seqno = 0
        query = wallet.create_transfer_message(
            to_addr=to_address,
            amount=to_nano(float(amount_ton), "ton"),
            seqno=seqno,
        )
        boc_b64 = base64.b64encode(query["message"].to_boc(False)).decode("utf-8")
        async with sess.post(
            f"{base_url}/sendBocReturnHash",
            json={"boc": boc_b64},
            headers=headers,
        ) as br:
            bdata = await br.json()
        if br.status >= 400 or not bdata.get("ok"):
            raise RuntimeError(str((bdata or {}).get("error") or f"Toncenter HTTP {br.status}"))
        return str(((bdata.get("result") or {}).get("hash")) or "")


async def handle_health(_request: web.Request) -> web.Response:
    backend = "tonutils" if _has_module("tonutils") else ("tonsdk" if _has_module("tonsdk") else "none")
    return web.json_response({"ok": True, "backend": backend})


async def handle_send(request: web.Request) -> web.Response:
    secret = (os.environ.get("GRAM_TRANSFER_WEBHOOK_SECRET") or "").strip()
    body_bytes = await request.read()
    sig_header = str(request.headers.get("X-Relay-Signature") or "").strip()
    if not _verify_signature(body_bytes, sig_header, secret):
        return web.json_response({"ok": False, "error": "Invalid X-Relay-Signature"}, status=403)

    try:
        payload: dict[str, Any] = json.loads(body_bytes.decode("utf-8"))
    except Exception:
        return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)

    from_account_id = str(payload.get("from_account_id") or "").strip()
    to_address = str(payload.get("to_address") or "").strip()
    raw_amount = payload.get("amount_ton")
    if raw_amount is None:
        raw_amount = payload.get("amount_gram")
    try:
        amount_ton = float(raw_amount or 0)
    except (TypeError, ValueError):
        amount_ton = 0.0

    if not to_address:
        return web.json_response(
            {"ok": False, "error": "to_address is required for on-chain TON transfer"},
            status=400,
        )
    if amount_ton <= 0 or amount_ton > 10000:
        return web.json_response({"ok": False, "error": "Invalid transfer amount"}, status=400)

    mnemonic = _pick_mnemonic(from_account_id)
    if not mnemonic:
        return web.json_response(
            {
                "ok": False,
                "error": "No mnemonic configured on signer (set WALLET_MNEMONIC_<ID> or WALLET_RELAY_MNEMONIC).",
            },
            status=500,
        )

    try:
        if _has_module("tonutils"):
            tx_hash = await _send_ton_tonutils(mnemonic, to_address, amount_ton)
        elif _has_module("tonsdk"):
            tx_hash = await _send_ton_tonsdk(mnemonic, to_address, amount_ton)
        else:
            return web.json_response(
                {"ok": False, "error": "Install tonutils or tonsdk on the signer host."},
                status=500,
            )
        logger.info("Sent %.6f TON to %s… (tx=%s)", amount_ton, to_address[:10], tx_hash)
        return web.json_response({"ok": True, "tx_hash": tx_hash, "confirmed": False})
    except Exception as exc:
        logger.exception("TON transfer failed")
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/health", handle_health)
    app.router.add_post("/send", handle_send)
    return app


if __name__ == "__main__":
    host = (os.environ.get("SIGNER_HOST") or "127.0.0.1").strip()
    port = int(os.environ.get("SIGNER_PORT") or "8787")
    logger.info("Starting TON signer webhook on http://%s:%d/send", host, port)
    web.run_app(create_app(), host=host, port=port)
