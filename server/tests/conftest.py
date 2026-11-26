import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from corebase import create_app  # noqa: E402

ADMIN = ("admin@test.local", "Secret123!")


class Api:
    def __init__(self, client, token=None):
        self.c, self.token = client, token

    def _h(self, extra=None):
        h = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        h.update(extra or {})
        return h

    def get(self, url, **kw):
        return self.c.get(url, headers=self._h(), **kw)

    def post(self, url, json=None, headers=None, **kw):
        return self.c.post(url, json=json, headers=self._h(headers), **kw)

    def put(self, url, json=None):
        return self.c.put(url, json=json, headers=self._h())

    def patch(self, url, json=None):
        return self.c.patch(url, json=json, headers=self._h())

    def delete(self, url):
        return self.c.delete(url, headers=self._h())


PG = os.environ.get("TEST_DATABASE_URL", "")


def _reset_pg():
    import psycopg
    c = psycopg.connect(PG)
    cur = c.cursor()
    cur.execute("DROP SCHEMA IF EXISTS public CASCADE")
    cur.execute("CREATE SCHEMA public")
    c.commit()
    c.close()


@pytest.fixture()
def app(tmp_path):
    if PG:
        _reset_pg()
    return create_app({"DATABASE_URL": PG or f"sqlite:///{tmp_path}/t.db", "SECRET_KEY": "test-secret-key-for-unit-tests-only-32b", "RUN_JOBS": False,
                       "DEMO_DATA": True, "ADMIN_EMAIL": ADMIN[0], "ADMIN_PASSWORD": ADMIN[1]})


@pytest.fixture()
def api(app):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 200, r.json
    return Api(c, r.json["token"])
