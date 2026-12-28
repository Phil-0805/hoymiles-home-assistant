"""Bounded cloud JSON decoding and validation of decimal integer fields."""

import json
import re
from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol, overload

from .cloud_logging import CloudDiagnosticError
from .errors import HoymilesConnectionError

MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 32


class _ChunkedBody(Protocol):
    def iter_chunked(self, size: int, /) -> AsyncIterator[bytes]: ...


class _JsonResponse(Protocol):
    @property
    def content(self) -> _ChunkedBody: ...


def setting_integer(value: object, maximum: int) -> int | None:
    """Accept the app's short decimal integer strings without accepting floats/bools."""
    if (
        isinstance(value, str)
        and len(value) <= len(str(maximum))
        and re.fullmatch(r"[0-9]+", value)
    ):
        value = int(value)
    return value if type(value) is int and 0 <= value <= maximum else None


async def async_read_json(response: _JsonResponse) -> dict[str, Any]:
    """Limit decoded HTTP bytes before recursive payload consumers."""
    chunks, size = [], 0
    async for chunk in response.content.iter_chunked(65536):
        size += len(chunk)
        if size > MAX_JSON_BYTES:
            raise HoymilesConnectionError("JSON response exceeds size limit")
        chunks.append(chunk)
    return decode_json(b"".join(chunks))


@overload
def decode_json(
    raw: bytes | str, *, allow_array: Literal[False] = False
) -> dict[str, Any]: ...


@overload
def decode_json(
    raw: bytes | str, *, allow_array: bool
) -> dict[str, Any] | list[Any]: ...


def decode_json(
    raw: bytes | str, *, allow_array: bool = False
) -> dict[str, Any] | list[Any]:
    """Apply the same limits to HTTP bodies and JSON embedded in text fields."""
    try:
        size = len(raw.encode("utf-8")) if isinstance(raw, str) else len(raw)
        if size > MAX_JSON_BYTES:
            raise HoymilesConnectionError("JSON response exceeds size limit")
        data = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise CloudDiagnosticError("invalid_json", "Invalid JSON response") from None
    if not (isinstance(data, dict) or (allow_array and isinstance(data, list))):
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
