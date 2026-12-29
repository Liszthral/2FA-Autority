"""PBKDF2-HMAC-SHA256 and AES-256-GCM, byte-compatible with Android javax.crypto."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

MAGIC = "2FA Authority Backup"
FORMAT_VERSION = 1
AAD = b"2FA Authority Backup v1"
KDF_NAME = "PBKDF2-HMAC-SHA256"
CIPHER_NAME = "AES-256-GCM"
ITERATIONS = 210_000
SYNC_ITERATIONS = 60_000
SALT_LEN = 16
IV_LEN = 12
TAG_LEN = 16

# --- AES-256 ---
_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(x: int) -> int:
    return ((x << 1) ^ 0x1B) & 0xFF if x & 0x80 else (x << 1) & 0xFF


def _expand_key(key: bytes) -> list[list[int]]:
    """Expand a 256-bit key into 15 round keys."""
    if len(key) != 32:
        raise ValueError("AES-256 需要 32 字节密钥")
    words = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    for i in range(8, 60):
        temp = words[i - 1][:]
        if i % 8 == 0:
            temp = [_SBOX[temp[1]] ^ _RCON[i // 8 - 1], _SBOX[temp[2]], _SBOX[temp[3]], _SBOX[temp[0]]]
        elif i % 8 == 4:
            temp = [_SBOX[b] for b in temp]
        words.append([words[i - 8][j] ^ temp[j] for j in range(4)])
    return [sum(words[r * 4:r * 4 + 4], []) for r in range(15)]


def _encrypt_block(block: bytes, rkeys: list[list[int]]) -> bytes:
    s = [block[i] ^ rkeys[0][i] for i in range(16)]
    for rnd in range(1, 14):
        # SubBytes + ShiftRows
        t = [
            _SBOX[s[0]], _SBOX[s[5]], _SBOX[s[10]], _SBOX[s[15]],
            _SBOX[s[4]], _SBOX[s[9]], _SBOX[s[14]], _SBOX[s[3]],
            _SBOX[s[8]], _SBOX[s[13]], _SBOX[s[2]], _SBOX[s[7]],
            _SBOX[s[12]], _SBOX[s[1]], _SBOX[s[6]], _SBOX[s[11]],
        ]
        # MixColumns
        s = []
        for c in range(4):
            a0, a1, a2, a3 = t[4 * c:4 * c + 4]
            s.extend((
                _xtime(a0) ^ (_xtime(a1) ^ a1) ^ a2 ^ a3,
                a0 ^ _xtime(a1) ^ (_xtime(a2) ^ a2) ^ a3,
                a0 ^ a1 ^ _xtime(a2) ^ (_xtime(a3) ^ a3),
                (_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _xtime(a3),
            ))
        rk = rkeys[rnd]
        s = [s[i] ^ rk[i] for i in range(16)]
    # Final round: SubBytes + ShiftRows + AddRoundKey
    rk = rkeys[14]
    out = [
        _SBOX[s[0]] ^ rk[0], _SBOX[s[5]] ^ rk[1], _SBOX[s[10]] ^ rk[2], _SBOX[s[15]] ^ rk[3],
        _SBOX[s[4]] ^ rk[4], _SBOX[s[9]] ^ rk[5], _SBOX[s[14]] ^ rk[6], _SBOX[s[3]] ^ rk[7],
        _SBOX[s[8]] ^ rk[8], _SBOX[s[13]] ^ rk[9], _SBOX[s[2]] ^ rk[10], _SBOX[s[7]] ^ rk[11],
        _SBOX[s[12]] ^ rk[12], _SBOX[s[1]] ^ rk[13], _SBOX[s[6]] ^ rk[14], _SBOX[s[11]] ^ rk[15],
    ]
    return bytes(out)


# --- GHASH ---
def _ghash_mul(x: int, y: int) -> int:
    """Multiply two elements in GF(2^128)."""
    result = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            result ^= v
        if v & 1:
            v = (v >> 1) ^ (0xE1 << 120)
        else:
            v >>= 1
    return result


def _ghash(h: int, data: bytes) -> int:
    y = 0
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16].ljust(16, b"\x00")
        y = _ghash_mul(y ^ int.from_bytes(chunk, "big"), h)
    return y


def _inc32(counter: bytes) -> bytes:
    n = int.from_bytes(counter[12:], "big")
    return counter[:12] + ((n + 1) & 0xFFFFFFFF).to_bytes(4, "big")


def aes_gcm_encrypt(key: bytes, iv: bytes, plaintext: bytes, aad: bytes = AAD) -> tuple[bytes, bytes]:
    """Return (ciphertext, 16-byte tag)."""
    if len(iv) != IV_LEN:
        raise ValueError("GCM IV 必须为 12 字节")
    rkeys = _expand_key(key)
    h = int.from_bytes(_encrypt_block(b"\x00" * 16, rkeys), "big")
    j0 = iv + b"\x00\x00\x00\x01"
    ctr = j0
    out = bytearray(len(plaintext))
    for i in range(0, len(plaintext), 16):
        ctr = _inc32(ctr)
        ks = _encrypt_block(ctr, rkeys)
        block = plaintext[i:i + 16]
        out[i:i + len(block)] = bytes(a ^ b for a, b in zip(block, ks))
    ciphertext = bytes(out)
    auth = aad + b"\x00" * ((-len(aad)) % 16) + ciphertext + b"\x00" * ((-len(ciphertext)) % 16)
    auth += (len(aad) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    tag = int.to_bytes(_ghash(h, auth) ^ int.from_bytes(_encrypt_block(j0, rkeys), "big"), 16, "big")
    return ciphertext, tag


def aes_gcm_decrypt(key: bytes, iv: bytes, ciphertext: bytes, tag: bytes, aad: bytes = AAD) -> bytes:
    if len(tag) != TAG_LEN:
        raise ValueError("GCM 认证标签长度不正确")
    rkeys = _expand_key(key)
    h = int.from_bytes(_encrypt_block(b"\x00" * 16, rkeys), "big")
    j0 = iv + b"\x00\x00\x00\x01"
    auth = aad + b"\x00" * ((-len(aad)) % 16) + ciphertext + b"\x00" * ((-len(ciphertext)) % 16)
    auth += (len(aad) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    expected = int.to_bytes(_ghash(h, auth) ^ int.from_bytes(_encrypt_block(j0, rkeys), "big"), 16, "big")
    if not hmac.compare_digest(expected, tag):
        raise ValueError("密码错误或文件已被篡改")
    ctr = j0
    out = bytearray(len(ciphertext))
    for i in range(0, len(ciphertext), 16):
        ctr = _inc32(ctr)
        ks = _encrypt_block(ctr, rkeys)
        block = ciphertext[i:i + 16]
        out[i:i + len(block)] = bytes(a ^ b for a, b in zip(block, ks))
    return bytes(out)


# --- KDF / container ---
def derive_key(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str, name: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except Exception as exc:
        raise ValueError(f"{name} 编码无效") from exc


def seal(plaintext: bytes, password: str, *, aad: bytes = AAD, iterations: int = ITERATIONS) -> dict:
    """Encrypt plaintext into a password-protected JSON container."""
    if not password:
        raise ValueError("密码不能为空")
    salt = os.urandom(SALT_LEN)
    iv = os.urandom(IV_LEN)
    key = derive_key(password, salt, iterations)
    ciphertext, tag = aes_gcm_encrypt(key, iv, plaintext, aad)
    return {
        "format": MAGIC,
        "version": FORMAT_VERSION,
        "kdf": KDF_NAME,
        "iterations": iterations,
        "salt": _b64(salt),
        "cipher": CIPHER_NAME,
        "iv": _b64(iv),
        "tag": _b64(tag),
        "data": _b64(ciphertext),
    }


def unseal(container: dict, password: str, *, aad: bytes = AAD) -> bytes:
    if not isinstance(container, dict) or container.get("format") != MAGIC:
        raise ValueError("不是有效的 2FA Authority 备份文件")
    if container.get("cipher") != CIPHER_NAME or container.get("kdf") != KDF_NAME:
        raise ValueError("不支持的加密算法")
    iterations = int(container.get("iterations") or 0)
    if not (10_000 <= iterations <= 2_000_000):
        raise ValueError("密钥派生参数无效")
    salt = _unb64(str(container.get("salt", "")), "salt")
    iv = _unb64(str(container.get("iv", "")), "iv")
    tag = _unb64(str(container.get("tag", "")), "tag")
    ciphertext = _unb64(str(container.get("data", "")), "data")
    if len(salt) != SALT_LEN or len(iv) != IV_LEN:
        raise ValueError("加密参数长度无效")
    key = derive_key(password, salt, iterations)
    return aes_gcm_decrypt(key, iv, ciphertext, tag, aad)


def export_backup(accounts: list[dict], password: str, *, tombstones: list[dict] | None = None) -> bytes:
    import vault

    payload = {
        "version": vault.VAULT_VERSION,
        "exported_at": time.time(),
        "accounts": [{k: a[k] for k in vault.FIELDS if k in a} for a in accounts],
        "tombstones": tombstones or [],
    }
    container = seal(json.dumps(payload, ensure_ascii=False).encode("utf-8"), password)
    container["kind"] = "backup"
    return (json.dumps(container, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def self_test(accounts: list[dict], password: str = "2fa-authority-self-test") -> tuple[bool, str]:
    """Round-trip a backup through seal/open to check the export path."""
    blob = export_backup(accounts, password, tombstones=[])
    restored, _ = import_backup(blob, password)
    if len(restored) != len(accounts):
        return False, f"条目数量不一致：导出 {len(accounts)} 个，读回 {len(restored)} 个"
    source = {a.get("id"): a for a in accounts}
    for item in restored:
        origin = source.get(item.get("id"))
        if origin is None:
            return False, "读回了未知条目"
        for key in ("issuer", "account", "secret", "period", "digits",
                    "algorithm", "note", "recovery_codes", "created_at", "updated_at"):
            if origin.get(key) != item.get(key):
                return False, f"「{origin.get('issuer')}」的 {key} 字段在往返后不一致"
    try:
        import_backup(blob, password + "-wrong")
    except ValueError:
        pass
    else:
        return False, "错误密码竟然能解开备份"
    return True, f"{len(restored)} 个账号往返一致，错误密码已被正确拒绝"


def import_backup(blob: bytes, password: str) -> tuple[list[dict], list[dict]]:
    try:
        container = json.loads(blob.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("备份文件不是有效的文本格式") from exc
    plain = unseal(container, password)
    try:
        doc = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("备份内容损坏") from exc
    import vault

    entries = doc.get("accounts") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        raise ValueError("备份内容缺少账号列表")
    accounts = [e for e in (vault.sanitize(x) for x in entries if isinstance(x, dict)) if e]
    tombstones = doc.get("tombstones") if isinstance(doc, dict) else []
    if not isinstance(tombstones, list):
        tombstones = []
    clean_tombstones = [
        {"id": str(t.get("id")), "updated_at": float(t.get("updated_at") or 0)}
        for t in tombstones if isinstance(t, dict) and t.get("id")
    ]
    return accounts, clean_tombstones
