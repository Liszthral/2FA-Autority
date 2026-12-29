"""HOTP and TOTP (RFC 4226 / RFC 6238), no third-party deps."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import struct
import time
import urllib.parse

DEFAULT_PERIOD = 30
DEFAULT_DIGITS = 6
DEFAULT_ALGORITHM = "SHA1"

_ALGOS = {
    "SHA1": hashlib.sha1,
    "SHA256": hashlib.sha256,
    "SHA512": hashlib.sha512,
}


class TotpError(ValueError):
    """Invalid secret or otpauth URI."""


def normalize_algo(name: str | None) -> str:
    algo = (name or DEFAULT_ALGORITHM).upper().replace("-", "")
    if algo not in _ALGOS:
        raise TotpError(f"不支持的算法：{name}")
    return algo


def normalize_secret(secret: str) -> str:
    """Strip spaces, dashes and padding; uppercase."""
    if not secret:
        raise TotpError("密钥不能为空")
    cleaned = "".join(secret.split()).replace("-", "").replace("=", "").upper()
    if not cleaned:
        raise TotpError("密钥不能为空")
    return cleaned


def decode_secret(secret: str) -> bytes:
    normalized = normalize_secret(secret)
    padded = normalized + "=" * ((-len(normalized)) % 8)
    try:
        raw = base64.b32decode(padded, casefold=True)
    except (binascii.Error, ValueError) as exc:
        raise TotpError("密钥不是合法的 Base32 字符串") from exc
    if not raw:
        raise TotpError("密钥解码后为空")
    return raw


def hotp(key: bytes, counter: int, digits: int = DEFAULT_DIGITS, algorithm: str = DEFAULT_ALGORITHM) -> str:
    digest = hmac.new(key, struct.pack(">Q", counter), _ALGOS[normalize_algo(algorithm)]).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10 ** digits)).zfill(digits)


def totp(
    secret: str,
    when: float | None = None,
    period: int = DEFAULT_PERIOD,
    digits: int = DEFAULT_DIGITS,
    algorithm: str = DEFAULT_ALGORITHM,
) -> str:
    period = max(1, int(period or DEFAULT_PERIOD))
    digits = max(6, min(10, int(digits or DEFAULT_DIGITS)))
    ts = time.time() if when is None else when
    return hotp(decode_secret(secret), int(ts // period), digits, algorithm)


def seconds_left(period: int = DEFAULT_PERIOD, when: float | None = None) -> float:
    period = max(1, int(period or DEFAULT_PERIOD))
    ts = time.time() if when is None else when
    return period - (ts % period)


def format_code(code: str) -> str:
    half = len(code) // 2
    return f"{code[:half]} {code[half:]}"


def parse_uri(uri: str) -> dict:
    """Parse an otpauth://totp/... URI into an account dict."""
    text = (uri or "").strip()
    if text.lower().startswith("otpauth-migration://"):
        raise TotpError("暂不支持 Google 迁移格式的批量二维码")
    if not text.lower().startswith("otpauth://"):
        raise TotpError("这不是 otpauth 链接")

    parsed = urllib.parse.urlparse(text)
    kind = parsed.netloc.lower()
    if kind != "totp":
        raise TotpError(f"只支持基于时间的 TOTP，当前为：{kind or '未知'}")

    params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    def first(name: str, default: str = "") -> str:
        values = params.get(name)
        return values[0].strip() if values and values[0].strip() else default

    label = urllib.parse.unquote(parsed.path.lstrip("/"))
    issuer = first("issuer")
    account = label
    if ":" in label:
        head, _, tail = label.partition(":")
        if head.strip() and tail.strip():
            issuer = issuer or head.strip()
            account = tail.strip()
    if not issuer:
        issuer = account or "未命名"

    secret = first("secret")
    decode_secret(secret)  # validate up front

    try:
        period = int(first("period", str(DEFAULT_PERIOD)))
    except ValueError:
        period = DEFAULT_PERIOD
    try:
        digits = int(first("digits", str(DEFAULT_DIGITS)))
    except ValueError:
        digits = DEFAULT_DIGITS

    return {
        "issuer": issuer,
        "account": account or issuer,
        "secret": normalize_secret(secret),
        "period": period if 1 <= period <= 300 else DEFAULT_PERIOD,
        "digits": digits if 6 <= digits <= 10 else DEFAULT_DIGITS,
        "algorithm": normalize_algo(first("algorithm")),
    }


def build_uri(entry: dict) -> str:
    label = urllib.parse.quote(f"{entry.get('issuer', '')}:{entry.get('account', '')}", safe="")
    query = urllib.parse.urlencode(
        {
            "secret": normalize_secret(entry.get("secret", "")),
            "issuer": entry.get("issuer", ""),
            "algorithm": normalize_algo(entry.get("algorithm")),
            "digits": int(entry.get("digits", DEFAULT_DIGITS)),
            "period": int(entry.get("period", DEFAULT_PERIOD)),
        }
    )
    return f"otpauth://totp/{label}?{query}"
