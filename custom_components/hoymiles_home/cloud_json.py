"""Bounded cloud JSON decoding and validation of decimal integer fields."""

import json
import re
from typing import Any

from .cloud_logging import CloudDiagnosticError
from .errors import HoymilesConnectionError

MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 32


def setting_integer(value, maximum):
    """Accept the app's short decimal integer strings without accepting floats/bools."""
    if (
        isinstance(value, str)
        and len(value) <= len(str(maximum))
        and re.fullmatch(r"[0-9]+", value)
    ):
        value = int(value)
    return value if type(value) is int and 0 <= value <= maximum else None


async def async_read_json(response) -> dict[str, Any]:
    """Limit decoded HTTP bytes before recursive payload consumers."""
    chunks, size = [], 0
    async for chunk in response.content.iter_chunked(65536):
        size += len(chunk)
        if size > MAX_JSON_BYTES:
            raise HoymilesConnectionError("JSON response exceeds size limit")
        chunks.append(chunk)
    return decode_json(b"".join(chunks))


def decode_json(raw: bytes | str, *, allow_array: bool = False) -> Any:
    """Apply the same limits to HTTP bodies and JSON embedded in text fields."""
    try:
        size = len(raw.encode("utf-8")) if isinstance(raw, str) else len(raw)
        if size > MAX_JSON_BYTES:
            raise HoymilesConnectionError("JSON response exceeds size limit")
        data = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise CloudDiagnosticError("invalid_json", "Invalid JSON response") from None
    if not isinstance(data, (dict, list) if allow_array else dict):
        raise CloudDiagnosticError("unexpected_response", "Unexpected API response")
    pending = [(data, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise HoymilesConnectionError("JSON response exceeds nesting limit")
        if isinstance(value, dict):
            pending.extend(
                (item, depth + 1)
                for item in value.values()
                if isinstance(item, (dict, list))
            )
        elif isinstance(value, list):
            pending.extend(
                (item, depth + 1) for item in value if isinstance(item, (dict, list))
            )
    return data
