"""
Where Guruji keeps things: people, their messages, alerts, and cached places.

Two interchangeable versions with the same methods:
  PgStore     — the real one, in Supabase Postgres (used on Render)
  MemoryStore — keeps everything in memory; used by tests, and as a fallback
                if DATABASE_URL is missing (data is then lost on restart!)

Everything the rest of the app needs goes through these methods, so the chat
logic never writes SQL itself.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger("guruji.store")

SCHEMA_SQL = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

USER_COLUMNS = ("name", "dob", "birth_time", "time_unknown", "place", "is_minor", "state",
                "free_used", "member_until", "paused", "paused_reason", "last_seen")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def now() -> datetime:
    return datetime.now(timezone.utc)


class _UserLocks:
    """One lock per person, so two quick messages from the same phone are handled in order."""

    def __init__(self):
        self._locks: dict[int, threading.Lock] = {}
        self._guard = threading.Lock()

    @contextmanager
    def hold(self, user_id: int):
        with self._guard:
            lock = self._locks.setdefault(user_id, threading.Lock())
        with lock:
            yield


# =========================================================================== memory
class MemoryStore:
    def __init__(self):
        self.users: dict[int, dict] = {}
        self.msgs: list[dict] = []
        self.alert_rows: list[dict] = []
        self.geo: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self._mids = itertools.count(1)
        self._aids = itertools.count(1)
        self._pids = itertools.count(1)
        self.pays: list[dict] = []
        self.locks = _UserLocks()
        self._lock = threading.Lock()

    def init(self) -> None:
        pass

    def ping(self) -> bool:
        return True

    # ---- users
    def create_user(self, token_hash: str) -> dict:
        with self._lock:
            uid = next(self._ids)
            t = now()
            self.users[uid] = {"id": uid, "token_hash": token_hash, "created_at": t, "last_seen": t,
                               "name": None, "dob": None, "birth_time": None, "time_unknown": False,
                               "place": None, "is_minor": False, "state": {}, "free_used": 0,
                               "member_until": None, "paused": False, "paused_reason": None}
            return dict(self.users[uid])

    def user_by_token(self, token_hash: str) -> dict | None:
        u = next((u for u in self.users.values() if u["token_hash"] == token_hash), None)
        return _copy(u)

    def user(self, user_id: int) -> dict | None:
        return _copy(self.users.get(user_id))

    def update_user(self, user_id: int, **fields) -> None:
        bad = set(fields) - set(USER_COLUMNS)
        if bad:
            raise ValueError(f"unknown user fields: {bad}")
        u = self.users.get(user_id)
        if u is None:
            return
        for k, v in fields.items():
            u[k] = json.loads(json.dumps(v)) if k == "state" else v

    def delete_user(self, user_id: int) -> None:
        self.users.pop(user_id, None)
        self.msgs = [m for m in self.msgs if m["user_id"] != user_id]
        self.alert_rows = [a for a in self.alert_rows if a["user_id"] != user_id]
        self.pays = [p for p in self.pays if p["user_id"] != user_id]

    def list_users(self, limit: int = 100) -> list[dict]:
        out = []
        for u in self.users.values():
            last = next((m for m in reversed(self.msgs) if m["user_id"] == u["id"]), None)
            open_alerts = sum(1 for a in self.alert_rows if a["user_id"] == u["id"] and not a["resolved"])
            out.append({**_copy(u), "last_text": last and last["text"], "last_at": last and last["created_at"],
                        "open_alerts": open_alerts})
        out.sort(key=lambda r: r["last_at"] or r["created_at"], reverse=True)
        return out[:limit]

    def users_with_queued(self) -> list[dict]:
        return [_copy(u) for u in self.users.values() if u["state"].get("queued_question") and not u["paused"]]

    # ---- messages
    def add_message(self, user_id: int, role: str, text: str, *, status: str = "ok", flags=None,
                    provider=None, model=None, tokens: int = 0, seconds: float = 0.0,
                    kind: str = "text", data: dict | None = None) -> dict:
        m = {"id": next(self._mids), "user_id": user_id, "role": role, "text": text, "created_at": now(),
             "status": status, "flags": list(flags or []), "provider": provider, "model": model,
             "tokens": tokens, "seconds": seconds, "kind": kind, "data": dict(data or {})}
        self.msgs.append(m)
        return dict(m)

    def messages(self, user_id: int, after_id: int = 0, limit: int = 300) -> list[dict]:
        rows = [dict(m) for m in self.msgs if m["user_id"] == user_id and m["id"] > after_id]
        return rows[-limit:]

    def set_message_status(self, message_id: int, status: str) -> None:
        for m in self.msgs:
            if m["id"] == message_id:
                m["status"] = status

    def count_user_messages_since(self, user_id: int, since: datetime) -> int:
        return sum(1 for m in self.msgs if m["user_id"] == user_id and m["role"] == "user" and m["created_at"] >= since)

    # ---- alerts
    def add_alert(self, user_id: int | None, kind: str, detail: str = "") -> None:
        self.alert_rows.append({"id": next(self._aids), "user_id": user_id, "kind": kind, "detail": detail,
                                "created_at": now(), "resolved": False})

    def alerts(self, user_id: int | None = None, open_only: bool = True) -> list[dict]:
        return [dict(a) for a in reversed(self.alert_rows)
                if (user_id is None or a["user_id"] == user_id) and (not open_only or not a["resolved"])]

    def resolve_alerts(self, user_id: int, kind: str | None = None) -> None:
        for a in self.alert_rows:
            if a["user_id"] == user_id and (kind is None or a["kind"] == kind):
                a["resolved"] = True

    # ---- payments
    def create_payment(self, user_id: int, amount_paise: int, days: int = 30) -> dict:
        p = {"id": next(self._pids), "user_id": user_id, "amount_paise": amount_paise, "days": days,
             "status": "pending", "utr": None, "created_at": now(), "claimed_at": None, "decided_at": None}
        self.pays.append(p)
        return dict(p)

    def payment(self, payment_id: int) -> dict | None:
        p = next((p for p in self.pays if p["id"] == payment_id), None)
        return dict(p) if p else None

    def open_payment(self, user_id: int) -> dict | None:
        p = next((p for p in reversed(self.pays) if p["user_id"] == user_id and p["status"] in ("pending", "claimed")), None)
        return dict(p) if p else None

    def update_payment(self, payment_id: int, **fields) -> None:
        bad = set(fields) - {"status", "utr", "claimed_at", "decided_at"}
        if bad:
            raise ValueError(f"unknown payment fields: {bad}")
        for p in self.pays:
            if p["id"] == payment_id:
                p.update(fields)

    def payments(self, statuses: tuple[str, ...] | None = None, user_id: int | None = None, limit: int = 200) -> list[dict]:
        rows = [p for p in reversed(self.pays)
                if (statuses is None or p["status"] in statuses) and (user_id is None or p["user_id"] == user_id)]
        out = []
        for p in rows[:limit]:
            u = self.users.get(p["user_id"], {})
            out.append({**p, "name": u.get("name")})
        return out

    def open_amounts_since(self, since: datetime) -> set[int]:
        return {p["amount_paise"] for p in self.pays if p["status"] in ("pending", "claimed") and p["created_at"] >= since}

    # ---- places
    def geocode_get(self, query: str) -> dict | None:
        return self.geo.get(query)

    def geocode_put(self, query: str, display_name: str, lat: float, lon: float, tz: str) -> None:
        self.geo.setdefault(query, {"display_name": display_name, "lat": lat, "lon": lon, "tz": tz})


def _copy(u: dict | None) -> dict | None:
    if u is None:
        return None
    c = dict(u)
    c["state"] = json.loads(json.dumps(u.get("state") or {}))
    return c


# =========================================================================== postgres
class PgStore:
    def __init__(self, dsn: str, max_size: int = 4):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(
            dsn, min_size=1, max_size=max_size, open=False,
            kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
            check=ConnectionPool.check_connection,   # replace connections the pooler dropped
        )
        self.locks = _UserLocks()

    def init(self) -> None:
        self.pool.open(wait=True, timeout=20)
        with self.pool.connection() as c:
            c.execute(SCHEMA_SQL)
        log.info("Database ready")

    def close(self) -> None:
        self.pool.close()

    def ping(self) -> bool:
        with self.pool.connection() as c:
            return c.execute("select 1 as ok").fetchone()["ok"] == 1

    def _one(self, sql: str, params=()) -> dict | None:
        with self.pool.connection() as c:
            return c.execute(sql, params).fetchone()

    def _all(self, sql: str, params=()) -> list[dict]:
        with self.pool.connection() as c:
            return c.execute(sql, params).fetchall()

    def _run(self, sql: str, params=()) -> None:
        with self.pool.connection() as c:
            c.execute(sql, params)

    # ---- users
    def create_user(self, token_hash: str) -> dict:
        return self._one("insert into users (token_hash) values (%s) returning *", (token_hash,))

    def user_by_token(self, token_hash: str) -> dict | None:
        return self._one("select * from users where token_hash = %s", (token_hash,))

    def user(self, user_id: int) -> dict | None:
        return self._one("select * from users where id = %s", (user_id,))

    def update_user(self, user_id: int, **fields) -> None:
        bad = set(fields) - set(USER_COLUMNS)
        if bad or not fields:
            raise ValueError(f"unknown user fields: {bad}")
        from psycopg.types.json import Jsonb
        cols = ", ".join(f"{k} = %s" for k in fields)
        vals = [Jsonb(v) if k == "state" else v for k, v in fields.items()]
        self._run(f"update users set {cols} where id = %s", (*vals, user_id))

    def delete_user(self, user_id: int) -> None:
        self._run("delete from users where id = %s", (user_id,))   # messages + alerts cascade

    def list_users(self, limit: int = 100) -> list[dict]:
        return self._all("""
            select u.*, m.text as last_text, m.created_at as last_at,
                   (select count(*) from alerts a where a.user_id = u.id and not a.resolved) as open_alerts
            from users u
            left join lateral (select text, created_at from messages
                               where user_id = u.id order by id desc limit 1) m on true
            order by coalesce(m.created_at, u.created_at) desc
            limit %s""", (limit,))

    def users_with_queued(self) -> list[dict]:
        return self._all("select * from users where state ? 'queued_question' and not paused")

    # ---- messages
    def add_message(self, user_id: int, role: str, text: str, *, status: str = "ok", flags=None,
                    provider=None, model=None, tokens: int = 0, seconds: float = 0.0,
                    kind: str = "text", data: dict | None = None) -> dict:
        from psycopg.types.json import Jsonb
        return self._one("""
            insert into messages (user_id, role, text, status, flags, provider, model, tokens, seconds, kind, data)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *""",
            (user_id, role, text, status, Jsonb(list(flags or [])), provider, model, tokens, seconds,
             kind, Jsonb(dict(data or {}))))

    def messages(self, user_id: int, after_id: int = 0, limit: int = 300) -> list[dict]:
        rows = self._all("""select * from (select * from messages where user_id = %s and id > %s
                                            order by id desc limit %s) t order by id""",
                         (user_id, after_id, limit))
        return rows

    def set_message_status(self, message_id: int, status: str) -> None:
        self._run("update messages set status = %s where id = %s", (status, message_id))

    def count_user_messages_since(self, user_id: int, since: datetime) -> int:
        row = self._one("select count(*) as n from messages where user_id = %s and role = 'user' and created_at >= %s",
                        (user_id, since))
        return int(row["n"])

    # ---- alerts
    def add_alert(self, user_id: int | None, kind: str, detail: str = "") -> None:
        self._run("insert into alerts (user_id, kind, detail) values (%s, %s, %s)", (user_id, kind, detail))

    def alerts(self, user_id: int | None = None, open_only: bool = True) -> list[dict]:
        where, params = [], []
        if user_id is not None:
            where.append("user_id = %s")
            params.append(user_id)
        if open_only:
            where.append("not resolved")
        sql = "select * from alerts" + (" where " + " and ".join(where) if where else "") + " order by id desc limit 200"
        return self._all(sql, tuple(params))

    def resolve_alerts(self, user_id: int, kind: str | None = None) -> None:
        if kind is None:
            self._run("update alerts set resolved = true where user_id = %s", (user_id,))
        else:
            self._run("update alerts set resolved = true where user_id = %s and kind = %s", (user_id, kind))

    # ---- payments
    def create_payment(self, user_id: int, amount_paise: int, days: int = 30) -> dict:
        return self._one("insert into payments (user_id, amount_paise, days) values (%s, %s, %s) returning *",
                         (user_id, amount_paise, days))

    def payment(self, payment_id: int) -> dict | None:
        return self._one("select * from payments where id = %s", (payment_id,))

    def open_payment(self, user_id: int) -> dict | None:
        return self._one("""select * from payments where user_id = %s and status in ('pending', 'claimed')
                            order by id desc limit 1""", (user_id,))

    def update_payment(self, payment_id: int, **fields) -> None:
        bad = set(fields) - {"status", "utr", "claimed_at", "decided_at"}
        if bad or not fields:
            raise ValueError(f"unknown payment fields: {bad}")
        cols = ", ".join(f"{k} = %s" for k in fields)
        self._run(f"update payments set {cols} where id = %s", (*fields.values(), payment_id))

    def payments(self, statuses: tuple[str, ...] | None = None, user_id: int | None = None, limit: int = 200) -> list[dict]:
        where, params = [], []
        if statuses:
            where.append("p.status = any(%s)")
            params.append(list(statuses))
        if user_id is not None:
            where.append("p.user_id = %s")
            params.append(user_id)
        sql = ("select p.*, u.name from payments p join users u on u.id = p.user_id"
               + (" where " + " and ".join(where) if where else "") + " order by p.id desc limit %s")
        return self._all(sql, (*params, limit))

    def open_amounts_since(self, since: datetime) -> set[int]:
        rows = self._all("""select amount_paise from payments
                            where status in ('pending', 'claimed') and created_at >= %s""", (since,))
        return {r["amount_paise"] for r in rows}

    # ---- places
    def geocode_get(self, query: str) -> dict | None:
        return self._one("select display_name, lat, lon, tz from geocode_cache where query = %s", (query,))

    def geocode_put(self, query: str, display_name: str, lat: float, lon: float, tz: str) -> None:
        self._run("""insert into geocode_cache (query, display_name, lat, lon, tz) values (%s, %s, %s, %s, %s)
                     on conflict (query) do nothing""", (query, display_name, lat, lon, tz))


def make_store(dsn: str | None):
    if dsn:
        return PgStore(dsn)
    log.warning("DATABASE_URL not set — using in-memory store; everything is lost on restart!")
    return MemoryStore()


def member_active(user: dict) -> bool:
    mu = user.get("member_until")
    return bool(mu and mu > now())


def hour_ago() -> datetime:
    return now() - timedelta(hours=1)
