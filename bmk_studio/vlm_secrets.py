"""VLM API 키 전용 격리 저장소 (Windows DPAPI 암호화 + *.private.json 원자적 저장).

API 키는 library.sqlite3·내보내기·진단 로그에 절대 기록하지 않고,
사용자 데이터 폴더의 `vlm-secrets.private.json`에만 별도 보관합니다.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import json
import os
import uuid
from pathlib import Path
from typing import Mapping, Optional

SECRETS_FILENAME = 'vlm-secrets.private.json'
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ('cbData', wintypes.DWORD),
        ('pbData', ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(plaintext: bytes) -> Optional[bytes]:
    if os.name != 'nt':
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        kernel32.LocalFree.restype = wintypes.HLOCAL

        buf = ctypes.create_string_buffer(plaintext, len(plaintext))
        in_blob = _DATA_BLOB(len(plaintext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            'BMK AI Studio VLM Secret',
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(ciphertext: bytes) -> Optional[bytes]:
    if os.name != 'nt':
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        kernel32.LocalFree.restype = wintypes.HLOCAL

        buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
        in_blob = _DATA_BLOB(len(ciphertext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def secrets_path(data_root: Path | str) -> Path:
    return Path(data_root).resolve() / SECRETS_FILENAME


def load_vlm_secrets(data_root: Path | str, valid_providers: Optional[set[str]] = None) -> dict[str, str]:
    path = secrets_path(data_root)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    entries = payload.get('keys')
    if not isinstance(entries, dict):
        return {}
    result: dict[str, str] = {}
    for provider, raw in entries.items():
        if not isinstance(provider, str):
            continue
        if valid_providers is not None and provider not in valid_providers:
            continue
        if isinstance(raw, dict) and raw.get('enc') == 'dpapi' and isinstance(raw.get('data'), str):
            try:
                cipher = base64.b64decode(raw['data'].encode('ascii'), validate=True)
                plain = _dpapi_unprotect(cipher)
                if plain is not None:
                    text = plain.decode('utf-8').strip()
                    if text:
                        result[provider] = text
            except Exception:
                continue
        elif isinstance(raw, dict) and raw.get('enc') == 'plain' and isinstance(raw.get('data'), str):
            text = raw['data'].strip()
            if text:
                result[provider] = text
        elif isinstance(raw, str) and raw.strip():
            result[provider] = raw.strip()
    return result


def list_undecryptable_providers(
    data_root: Path | str,
    valid_providers: Optional[set[str]] = None,
) -> set[str]:
    """비밀 파일에는 존재하지만 현재 Windows 계정에서 복호화할 수 없는 백엔드 ID 집합을 반환합니다."""
    path = secrets_path(data_root)
    if not path.is_file():
        return set()
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return set()
    entries = payload.get('keys') if isinstance(payload, dict) else None
    if not isinstance(entries, dict):
        return set()
    decrypted = load_vlm_secrets(data_root, valid_providers=valid_providers)
    undecryptable: set[str] = set()
    for provider, raw in entries.items():
        if not isinstance(provider, str):
            continue
        if valid_providers is not None and provider not in valid_providers:
            continue
        if provider not in decrypted and isinstance(raw, dict) and raw.get('enc') == 'dpapi' and isinstance(raw.get('data'), str):
            undecryptable.add(provider)
    return undecryptable


def save_vlm_secrets(
    data_root: Path | str,
    secrets: Mapping[str, str],
    valid_providers: Optional[set[str]] = None,
    *,
    merge_providers: Optional[set[str]] = None,
) -> Path:
    root = Path(data_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / SECRETS_FILENAME
    encoded_keys: dict[str, dict[str, str]] = {}
    if merge_providers is not None and target.exists():
        # 변경하지 않은 백엔드(다른 Windows 계정의 DPAPI 암호문 포함)의 원본 항목을 보존하며, 읽기/파싱 실패 시 덮어쓰지 않습니다.
        try:
            existing = json.loads(target.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f'기존 API 키 파일을 읽을 수 없어 저장을 중단했습니다(기존 파일 보존): {exc}') from exc
        raw_keys = existing.get('keys') if isinstance(existing, dict) else None
        if not isinstance(raw_keys, dict):
            raise RuntimeError('기존 API 키 파일 형식이 손상되어 저장을 중단했습니다(기존 파일 보존).')
        for prov, entry in raw_keys.items():
            if not isinstance(prov, str) or prov in merge_providers:
                continue
            if valid_providers is not None and prov not in valid_providers:
                continue
            encoded_keys[prov] = entry

    target_providers = merge_providers if merge_providers is not None else set(secrets.keys())
    for provider in target_providers:
        if not isinstance(provider, str):
            continue
        if valid_providers is not None and provider not in valid_providers:
            continue
        cleaned = str(secrets.get(provider, '') or '').strip()
        if not cleaned:
            encoded_keys.pop(provider, None)
            continue
        protected = _dpapi_protect(cleaned.encode('utf-8'))
        if protected is not None:
            encoded_keys[provider] = {
                'enc': 'dpapi',
                'data': base64.b64encode(protected).decode('ascii'),
            }
        elif os.name == 'nt':
            raise RuntimeError('Windows DPAPI 암호화에 실패해 API 키를 저장하지 않았습니다. 기존 비밀 파일은 보존됩니다.')
        else:
            encoded_keys[provider] = {
                'enc': 'plain',
                'data': cleaned,
            }
    payload = {'schema': 1, 'keys': encoded_keys}
    temp = target.with_name(f'.{target.name}.{uuid.uuid4().hex}.tmp')
    try:
        with temp.open('x', encoding='utf-8') as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def sanitize_error_snippet(raw: str, api_key: Optional[str] = None, max_len: int = 240) -> str:
    msg = ' '.join(str(raw or '').split()).strip()
    if api_key and len(api_key) >= 6:
        msg = msg.replace(api_key, '[REDACTED]')
    return msg[:max_len]
