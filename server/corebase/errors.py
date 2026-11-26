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
