"""Local encrypted storage using Windows DPAPI."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time
import uuid
from pathlib import Path

APP_NAME = "2FAAuthority"
VAULT_VERSION = 2
_ENTROPY = b"2FAAuthority.vault.v1"

DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
VAULT_PATH = DATA_DIR / "vault.bin"

FIELDS = (
    "id", "issuer", "account", "secret", "period", "digits", "algorithm",
    "created_at", "updated_at", "note", "recovery_codes",
)

DEFAULT_SYNC = {"username": "", "password": "", "enabled": False, "device_id": ""}


# --- DPAPI ---
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


if sys.platform == "win32":
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_Blob), wt.LPCWSTR, ctypes.POINTER(_Blob),
        ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_Blob),
    ]
    _crypt32.CryptProtectData.restype = wt.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_Blob), ctypes.POINTER(wt.LPWSTR), ctypes.POINTER(_Blob),
        ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_Blob),
    ]
    _crypt32.CryptUnprotectData.restype = wt.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


def _to_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def _from_blob(blob: _Blob) -> bytes:
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        if blob.pbData:
            _kernel32.LocalFree(ctypes.cast(blob.pbData, ctypes.c_void_p))


def _dpapi_available() -> bool:
    return sys.platform == "win32"


def protect(data: bytes) -> bytes:
    if not _dpapi_available():
        return b"PLAIN\n" + data
    in_blob, _keep1 = _to_blob(data)
    ent_blob, _keep2 = _to_blob(_ENTROPY)
    out = _Blob()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob), "2FA Authority vault", ctypes.byref(ent_blob),
        None, None, 0x1, ctypes.byref(out),  # CRYPTPROTECT_UI_FORBIDDEN
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptProtectData 失败")
    return _from_blob(out)


def unprotect(payload: bytes) -> bytes:
    if payload.startswith(b"PLAIN\n"):
        return payload[6:]
    if not _dpapi_available():
        raise OSError("该保险库由 Windows DPAPI 加密，当前系统无法解密")
    in_blob, _keep1 = _to_blob(payload)
    ent_blob, _keep2 = _to_blob(_ENTROPY)
    out = _Blob()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, ctypes.byref(ent_blob),
        None, None, 0x1, ctypes.byref(out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptUnprotectData 失败（文件损坏或换了用户/机器）")
    return _from_blob(out)


# --- data model ---
def new_entry(issuer: str, account: str, secret: str, period: int = 30,
              digits: int = 6, algorithm: str = "SHA1") -> dict:
    from totp import normalize_secret

    now = time.time()
    return {
        "id": uuid.uuid4().hex,
        "issuer": issuer or account or "未命名",
        "account": account or issuer or "",
        "secret": normalize_secret(secret),
        "period": int(period),
        "digits": int(digits),
        "algorithm": algorithm,
        "created_at": now,
        "updated_at": now,
        "note": "",
        "recovery_codes": "",
    }


def sanitize(raw: dict) -> dict | None:
    """Validate an imported or synced entry; return None if invalid."""
    from totp import normalize_secret

    try:
        created = float(raw.get("created_at") or time.time())
        updated = float(raw.get("updated_at") or created)
        entry = {
            "id": str(raw.get("id") or uuid.uuid4().hex),
            "issuer": str(raw.get("issuer") or "未命名"),
            "account": str(raw.get("account") or ""),
            "secret": normalize_secret(str(raw["secret"])),
            "period": int(raw.get("period") or 30),
            "digits": int(raw.get("digits") or 6),
            "algorithm": str(raw.get("algorithm") or "SHA1").upper(),
            "created_at": created,
            "updated_at": max(created, updated),
            "note": str(raw.get("note") or ""),
            "recovery_codes": str(raw.get("recovery_codes") or ""),
        }
    except (KeyError, TypeError, ValueError):
        return None
    if not entry["secret"]:
        return None
    entry["period"] = max(1, min(300, entry["period"]))
    entry["digits"] = max(6, min(10, entry["digits"]))
    if entry["algorithm"] not in ("SHA1", "SHA256", "SHA512"):
        entry["algorithm"] = "SHA1"
    return entry


_sanitize = sanitize


def touch(entry: dict) -> dict:
    entry["updated_at"] = max(float(entry.get("updated_at") or 0), time.time())
    return entry


# --- read / write ---
def _empty_doc() -> dict:
    return {"version": VAULT_VERSION, "accounts": [], "tombstones": [], "sync": dict(DEFAULT_SYNC)}


def load_doc() -> dict:
    """Load the encrypted vault document."""
    doc = _empty_doc()
    if not VAULT_PATH.exists():
        return doc
    try:
        payload = unprotect(VAULT_PATH.read_bytes())
        parsed = json.loads(payload.decode("utf-8"))
    except Exception:
        try:
            VAULT_PATH.replace(VAULT_PATH.with_suffix(f".corrupt-{int(time.time())}.bin"))
        except OSError:
            pass
        return doc
    if isinstance(parsed, dict):
        entries = parsed.get("accounts")
        if isinstance(parsed.get("tombstones"), list):
            doc["tombstones"] = [
                {"id": str(t.get("id")), "updated_at": float(t.get("updated_at") or 0)}
                for t in parsed["tombstones"] if isinstance(t, dict) and t.get("id")
            ]
        if isinstance(parsed.get("sync"), dict):
            doc["sync"] = {**DEFAULT_SYNC, **{k: v for k, v in parsed["sync"].items() if k in DEFAULT_SYNC}}
    else:
        entries = parsed  # legacy plain-array documents
    if isinstance(entries, list):
        doc["accounts"] = [e for e in (sanitize(x) for x in entries if isinstance(x, dict)) if e]
    return doc


def save_doc(doc: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    clean = {
        "version": VAULT_VERSION,
        "accounts": [{k: a[k] for k in FIELDS if k in a} for a in doc.get("accounts", [])],
        "tombstones": doc.get("tombstones", []),
        "sync": {**DEFAULT_SYNC, **{k: v for k, v in doc.get("sync", {}).items() if k in DEFAULT_SYNC}},
    }
    blob = protect(json.dumps(clean, ensure_ascii=False, indent=2).encode("utf-8"))
    tmp = VAULT_PATH.with_suffix(".tmp")
    tmp.write_bytes(blob)
    tmp.replace(VAULT_PATH)
    if sys.platform != "win32":
        try:
            os.chmod(VAULT_PATH, 0o600)
        except OSError:
            pass


def load() -> list[dict]:
    doc = load_doc()
    deleted = {t["id"]: t["updated_at"] for t in doc["tombstones"]}
    return [
        a for a in doc["accounts"]
        if a["id"] not in deleted or float(a.get("updated_at") or 0) > deleted[a["id"]]
    ]


def save(accounts: list[dict]) -> None:
    doc = load_doc()
    doc["accounts"] = accounts
    save_doc(doc)


def sync_settings() -> dict:
    return load_doc()["sync"]


def save_sync_settings(**kwargs) -> dict:
    doc = load_doc()
    doc["sync"].update({k: v for k, v in kwargs.items() if k in DEFAULT_SYNC})
    save_doc(doc)
    return doc["sync"]


def tombstones() -> list[dict]:
    return load_doc()["tombstones"]


def mark_deleted(entry_id: str) -> None:
    doc = load_doc()
    now = time.time()
    doc["accounts"] = [a for a in doc["accounts"] if a.get("id") != entry_id]
    ts = {t["id"]: t["updated_at"] for t in doc["tombstones"]}
    ts[entry_id] = max(ts.get(entry_id, 0), now)
    doc["tombstones"] = [{"id": k, "updated_at": v} for k, v in ts.items()]
    # Drop tombstones older than 180 days
    cutoff = now - 180 * 86400
    doc["tombstones"] = [t for t in doc["tombstones"] if t["updated_at"] > cutoff]
    save_doc(doc)


def merge(remote_accounts: list[dict], remote_tombstones: list[dict]) -> list[dict]:
    """Merge two vaults by updated_at, applying deletion tombstones."""
    doc = load_doc()
    local_tombstones = {t["id"]: float(t["updated_at"]) for t in doc["tombstones"]}
    for t in remote_tombstones:
        rid = str(t.get("id") or "")
        if rid:
            local_tombstones[rid] = max(local_tombstones.get(rid, 0), float(t.get("updated_at") or 0))

    by_id: dict[str, dict] = {}
    for a in doc["accounts"]:
        aid = a["id"]
        if aid in local_tombstones and float(a.get("updated_at") or 0) <= local_tombstones[aid]:
            continue
        by_id[aid] = a
    for raw in remote_accounts:
        a = sanitize(raw)
        if a is None:
            continue
        aid = a["id"]
        if aid in local_tombstones and float(a.get("updated_at") or 0) <= local_tombstones[aid]:
            continue
        cur = by_id.get(aid)
        if cur is None or float(a.get("updated_at") or 0) > float(cur.get("updated_at") or 0):
            by_id[aid] = a

    doc["accounts"] = list(by_id.values())
    doc["tombstones"] = [{"id": k, "updated_at": v} for k, v in local_tombstones.items()]
    save_doc(doc)
    return doc["accounts"]


def merge_backup(accounts: list[dict], tombstones: list[dict] | None = None) -> list[dict]:
    """Import a backup by id and updated_at without overwriting newer local entries."""
    return merge(accounts, tombstones or [])


def encryption_label() -> str:
    return "Windows DPAPI" if _dpapi_available() else "明文（仅非 Windows 回退）"
