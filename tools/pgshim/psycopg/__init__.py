"""Test-only stand-in for psycopg 3 (simple-query wire protocol, trust auth).

Lets the test suite run the real CoreBase SQL against a local PostgreSQL when the psycopg
package cannot be installed. Never used in production (requirements.txt installs psycopg).
Supports: connect(url, row_factory), cursor().execute(sql, params with %s), fetchone/fetchall,
rowcount, commit/rollback/close, implicit transactions like psycopg's default.
"""
from __future__ import annotations

import socket
import struct
from urllib.parse import unquote, urlparse

from . import rows  # noqa: F401  (psycopg.rows.dict_row)


class Error(Exception):
    pass


class DatabaseError(Error):
    pass


class IntegrityError(DatabaseError):
    pass


class _Errors:  # mirrors psycopg.errors for the classes the app uses
    IntegrityError = IntegrityError
    DatabaseError = DatabaseError


errors = _Errors()


def _lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "'\\x" + bytes(v).hex() + "'::bytea"
    s = str(v)
    if "\x00" in s:
        raise DatabaseError("NUL in string literal")
    return "'" + s.replace("'", "''") + "'"


def _interpolate(sql: str, params) -> str:
    params = list(params or ())
    parts = sql.split("%s")
    if len(parts) - 1 != len(params):
        raise DatabaseError(f"expected {len(parts) - 1} parameters, got {len(params)}: {sql[:120]}")
    out = [parts[0]]
    for p, rest in zip(params, parts[1:]):
        out.append(_lit(p))
        out.append(rest)
    return "".join(out)


def _conv(oid: int, raw: bytes | None):
    if raw is None:
        return None
    s = raw.decode()
    if oid in (20, 21, 23):
        return int(s)
    if oid == 16:
        return s == "t"
    if oid == 17:
        return bytes.fromhex(s[2:]) if s.startswith("\\x") else raw
    if oid in (700, 701):
        return float(s)
    return s


class Connection:
    def __init__(self, url: str, row_factory=None):
        u = urlparse(url)
        self.user = unquote(u.username or "postgres")
        self.dbname = (u.path or "/postgres").lstrip("/") or "postgres"
        self.sock = socket.create_connection((u.hostname or "127.0.0.1", u.port or 5432))
        self.buf = b""
        self.in_tx = False
        self.failed = False
        self.row_factory = row_factory
        body = struct.pack("!I", 196608) + b"user\0" + self.user.encode() + b"\0database\0" + self.dbname.encode() + b"\0\0"
        self.sock.sendall(struct.pack("!I", len(body) + 4) + body)
        while True:
            t, payload = self._read()
            if t == b"R" and struct.unpack("!I", payload[:4])[0] != 0:
                raise DatabaseError("only trust authentication is supported by the test shim")
            if t == b"E":
                raise DatabaseError(self._err(payload))
            if t == b"Z":
                break

    # ---- protocol
    def _recv(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise DatabaseError("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _read(self):
        t = self._recv(1)
        (ln,) = struct.unpack("!I", self._recv(4))
        return t, self._recv(ln - 4)

    @staticmethod
    def _err(payload: bytes) -> str:
        fields = {}
        for part in payload.split(b"\0"):
            if part:
                fields[chr(part[0])] = part[1:].decode(errors="replace")
        return f"{fields.get('C', '')} {fields.get('M', '')}".strip()

    def _query(self, sql: str):
        data = sql.encode() + b"\0"
        self.sock.sendall(b"Q" + struct.pack("!I", len(data) + 4) + data)
        cols, rows_out, tag, error = None, [], "", None
        while True:
            t, p = self._read()
            if t == b"T":
                (n,) = struct.unpack("!H", p[:2])
                i, cols = 2, []
                for _ in range(n):
                    j = p.index(b"\0", i)
                    name = p[i:j].decode()
                    oid = struct.unpack("!I", p[j + 7: j + 11])[0]
                    cols.append((name, oid))
                    i = j + 19
            elif t == b"D":
                (n,) = struct.unpack("!H", p[:2])
                i, vals = 2, []
                for k in range(n):
                    (ln,) = struct.unpack("!i", p[i: i + 4])
                    i += 4
                    raw = None if ln < 0 else p[i: i + ln]
                    i += max(ln, 0)
                    vals.append(_conv(cols[k][1], raw))
                rows_out.append(vals)
            elif t == b"C":
                tag = p.rstrip(b"\0").decode()
            elif t == b"E":
                error = self._err(p)
            elif t == b"Z":
                break
        if error:
            raise (IntegrityError if error[:2] == "23" else DatabaseError)(error)
        return cols, rows_out, tag

    # ---- DB-API surface used by CoreBase
    def cursor(self):
        return Cursor(self)

    def commit(self):
        if self.in_tx:
            self._query("COMMIT")
        self.in_tx = self.failed = False

    def rollback(self):
        if self.in_tx:
            self._query("ROLLBACK")
        self.in_tx = self.failed = False

    def close(self):
        try:
            self.sock.sendall(b"X" + struct.pack("!I", 4))
        finally:
            self.sock.close()


class Cursor:
    def __init__(self, conn: Connection):
        self.conn, self.rows, self.description, self.rowcount = conn, [], None, -1

    def execute(self, sql, params=()):
        c = self.conn
        if not c.in_tx:
            c._query("BEGIN")
            c.in_tx = True
        try:
            cols, rows, tag = c._query(_interpolate(sql, params) if params else sql.replace("%%", "%"))
        except DatabaseError:
            c.failed = True
            raise
        self.description = cols
        last = tag.split(" ")[-1] if tag else ""
        self.rowcount = int(last) if last.isdigit() else -1
        names = [n for n, _ in cols or []]
        self.rows = [dict(zip(names, r)) for r in rows] if c.row_factory else [tuple(r) for r in rows]
        return self

    def fetchall(self):
        out, self.rows = self.rows, []
        return out

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None


def connect(url: str, row_factory=None, **_):
    return Connection(url, row_factory)
