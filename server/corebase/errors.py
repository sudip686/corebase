"""RFC 9457 problem+json errors."""
from __future__ import annotations

from flask import jsonify


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str, errors: list | None = None, extra: dict | None = None):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail
        self.errors = errors or []
        self.extra = extra or {}

    def response(self):
        body = {"type": "about:blank", "title": self.code, "status": self.status,
                "code": self.code, "detail": self.detail, "errors": self.errors, **self.extra}
        resp = jsonify(body)
        resp.status_code = self.status
        resp.mimetype = "application/problem+json"
        return resp


def content_disposition(name: str, inline: bool = False) -> str:
    """C2: RFC 6266 — ASCII fallback plus filename*=UTF-8'' so any Unicode name downloads safely."""
    import unicodedata
    from urllib.parse import quote
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode() or "download"
    ascii_ = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in ascii_)
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_}\"; filename*=UTF-8''{quote(name, safe='')}"
