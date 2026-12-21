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
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger("guruji.store")

SCHEMA_SQL = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

USER_COLUMNS = ("name", "dob", "birth_time", "time_unknown", "place", "is_minor", "state",
                "free_used", "member_until", "paused", "paused_reason", "last_seen", "source")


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
ORDER_UPDATABLE = {"token_hash", "status", "utr", "claimed_at", "decided_at", "report", "report_status", "report_at"}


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
        self.kv: dict = {}
        self.reel_rows: list[dict] = []
        self.reel_seq = 0
        self.reel_blobs: dict[int, bytes] = {}
        self.clicks: dict = {}
        self.order_rows: list[dict] = []
        self._oids = itertools.count(1)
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
        rows = self.pays + self.order_rows
        return {p["amount_paise"] for p in rows if p["status"] in ("pending", "claimed") and p["created_at"] >= since}

    # ---- reels (Stage 6)
    def reel_save(self, row: dict) -> dict:
        for r in self.reel_rows:
            if r["day"] == row["day"] and r["rashi"] == row["rashi"]:
                r.update({"status": "ready", **row}, fb_id=None, ig_id=None, error=None, posted_at=None)
                self.reel_blobs.pop(r["id"], None)
                return dict(r)
        self.reel_seq += 1
        r = {"id": self.reel_seq, "status": "ready", "fb_id": None, "ig_id": None, "error": None,
             "posted_at": None, "created_at": now(), "prompt": None, **row}
        self.reel_rows.append(r)
        return dict(r)

    def reel(self, reel_id: int) -> dict | None:
        return next((dict(r) for r in self.reel_rows if r["id"] == reel_id), None)

    def reel_video_put(self, reel_id: int, data: bytes) -> None:
        self.reel_blobs[reel_id] = bytes(data)
        self.reel_update(reel_id, status="ready", video_fb=f"db:{reel_id}", video_ig=f"db:{reel_id}", error=None)

    def reel_video_get(self, reel_id: int) -> bytes | None:
        return self.reel_blobs.get(reel_id)

    def reel_videos_delete_before(self, day) -> int:
        old = [r["id"] for r in self.reel_rows if r["day"] < day and r["id"] in self.reel_blobs]
        for rid in old:
            self.reel_blobs.pop(rid)
            self.reel_update(rid, video_fb=None, video_ig=None)
        return len(old)

    def reels_since(self, day) -> list[dict]:
        rows = [dict(r) for r in self.reel_rows if r["day"] >= day]
        return sorted(rows, key=lambda r: (r["day"], r["rashi"]), reverse=False)

    def reel_due(self, at, day) -> dict | None:
        rows = [r for r in self.reel_rows
                if r["status"] in ("ready", "partial") and r["day"] == day and r["post_at"] <= at]
        return dict(min(rows, key=lambda r: r["post_at"])) if rows else None

    def reel_update(self, reel_id: int, **fields) -> None:
        for r in self.reel_rows:
            if r["id"] == reel_id:
                r.update(fields)

    def reels_skip_before(self, day) -> int:
        n = 0
        for r in self.reel_rows:
            if r["day"] < day and r["status"] in ("ready", "partial"):
                r["status"] = "skipped"
                n += 1
        return n

    def reels_delete_before(self, day) -> int:
        before = len(self.reel_rows)
        for r in self.reel_rows:
            if r["day"] < day:
                self.reel_blobs.pop(r["id"], None)
        self.reel_rows = [r for r in self.reel_rows if r["day"] >= day]
        return before - len(self.reel_rows)

    # ---- link counter
    def count_click(self, day, source: str) -> None:
        self.clicks[(day, source)] = self.clicks.get((day, source), 0) + 1

    def link_stats(self, days: int = 14) -> list[dict]:
        today = now().astimezone(IST).date()
        out = {today - timedelta(days=i): {"clicks": {}, "chats": {}, "paid": {}} for i in range(days)}
        for (d, src), n in self.clicks.items():
            if d in out:
                out[d]["clicks"][src] = out[d]["clicks"].get(src, 0) + n
        for u in self.users.values():
            d = u["created_at"].astimezone(IST).date()
            if d in out:
                src = u.get("source") or "direct"
                out[d]["chats"][src] = out[d]["chats"].get(src, 0) + 1
        for p in self.pays:
            if p["status"] == "approved" and p.get("decided_at"):
                d = p["decided_at"].astimezone(IST).date()
                if d in out:
                    src = (self.users.get(p["user_id"]) or {}).get("source") or "direct"
                    out[d]["paid"][src] = out[d]["paid"].get(src, 0) + 1
        return [{"day": d, **v} for d, v in sorted(out.items(), reverse=True)]

    # ---- paid products (the yearly report)
    def order_create(self, row: dict) -> dict:
        with self._lock:
            o = {"id": next(self._oids), "product": "year2027", "status": "pending", "utr": None, "source": None,
                 "preview": {}, "report": None, "report_status": "none", "created_at": now(), "claimed_at": None,
                 "decided_at": None, "report_at": None, "birth_time": None, "lat": None, "lon": None, "tz": None}
            o.update(row)
            self.order_rows.append(o)
            return dict(o)

    def order(self, order_id: int) -> dict | None:
        return next((dict(o) for o in self.order_rows if o["id"] == order_id), None)

    def order_by_token(self, token_hash: str) -> dict | None:
        return next((dict(o) for o in self.order_rows if o["token_hash"] == token_hash), None)

    def order_update(self, order_id: int, **fields) -> None:
        for o in self.order_rows:
            if o["id"] == order_id:
                o.update({k: v for k, v in fields.items() if k in ORDER_UPDATABLE})

    def orders(self, statuses: tuple = (), limit: int = 100) -> list[dict]:
        rows = [dict(o) for o in self.order_rows if not statuses or o["status"] in statuses]
        return sorted(rows, key=lambda o: o["id"], reverse=True)[:limit]

    def orders_summary(self) -> dict:
        paid = [o for o in self.order_rows if o["status"] == "approved"]
        return {"sold": len(paid), "revenue_paise": sum(o["amount_paise"] for o in paid),
                "waiting": sum(1 for o in self.order_rows if o["status"] == "claimed")}

    FUNNEL_STEPS = ("opened", "typed", "rashifal", "named", "birth", "reading", "asked", "pay_card", "paid")

    def funnel(self, days: int = 7) -> dict:
        """How far the people who first opened the chat in the last `days` days got."""
        start = now().astimezone(IST).date() - timedelta(days=days - 1)
        people = [u for u in self.users.values() if u["created_at"].astimezone(IST).date() >= start]
        typed = {m["user_id"] for m in self.msgs if m["role"] == "user"}
        pays: dict[int, set] = {}
        for p in self.pays:
            pays.setdefault(p["user_id"], set()).add(p["status"])
        out = dict.fromkeys(self.FUNNEL_STEPS, 0)
        for u in people:
            st = u.get("state") or {}
            out["opened"] += 1
            out["typed"] += u["id"] in typed
            out["rashifal"] += "rashi_seen" in st
            out["named"] += bool(u.get("name") or st.get("name"))
            out["birth"] += bool(u.get("dob") or st.get("dob"))
            out["reading"] += st.get("step") == "chat"
            out["asked"] += bool(u.get("free_used") or u.get("member_until"))
            out["pay_card"] += u["id"] in pays
            out["paid"] += "approved" in pays.get(u["id"], set())
        return out

    # ---- settings
    def get_settings(self) -> dict:
        return json.loads(json.dumps(self.kv))

    def set_setting(self, key: str, value) -> None:
        self.kv[key] = json.loads(json.dumps(value))

    # ---- panel
    def alerts_with_names(self, open_only: bool = True, limit: int = 200) -> list[dict]:
        out = []
        for a in reversed(self.alert_rows):
            if open_only and a["resolved"]:
                continue
            out.append({**a, "name": (self.users.get(a["user_id"]) or {}).get("name")})
        return out[:limit]

    def resolve_alert(self, alert_id: int) -> None:
        for a in self.alert_rows:
            if a["id"] == alert_id:
                a["resolved"] = True

    def stats(self, days: int = 14) -> dict:
        from collections import defaultdict
        start = (now().astimezone(IST) - timedelta(days=days - 1)).date()
        series = {start + timedelta(days=i): {"new_users": 0, "ai_replies": 0, "tokens": 0, "revenue_paise": 0}
                  for i in range(days)}
        providers: dict = defaultdict(lambda: {"replies": 0, "tokens": 0})
        for u in self.users.values():
            d = u["created_at"].astimezone(IST).date()
            if d in series:
                series[d]["new_users"] += 1
        for m in self.msgs:
            if not m.get("provider"):
                continue
            d = m["created_at"].astimezone(IST).date()
            if d in series:
                series[d]["ai_replies"] += 1
                series[d]["tokens"] += m.get("tokens") or 0
                providers[m["provider"]]["replies"] += 1
                providers[m["provider"]]["tokens"] += m.get("tokens") or 0
        for p in self.pays:
            if p["status"] == "approved" and p.get("decided_at"):
                d = p["decided_at"].astimezone(IST).date()
                if d in series:
                    series[d]["revenue_paise"] += p["amount_paise"]
        return {
            "users_total": len(self.users),
            "members_active": sum(1 for u in self.users.values() if member_active(u)),
            "paused_chats": sum(1 for u in self.users.values() if u.get("paused")),
            "revenue_total_paise": sum(p["amount_paise"] for p in self.pays if p["status"] == "approved"),
            "days": [{"day": d, **v} for d, v in sorted(series.items())],
            "providers": [{"provider": k, **v} for k, v in sorted(providers.items())],
        }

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
        rows = self._all("""select amount_paise from payments where status in ('pending', 'claimed') and created_at >= %s
                            union select amount_paise from orders
                            where status in ('pending', 'claimed') and created_at >= %s""", (since, since))
        return {r["amount_paise"] for r in rows}

    # ---- reels (Stage 6)
    REEL_FIELDS = ("day", "rashi", "name_hi", "text", "source", "colour", "number", "caption_fb", "caption_ig",
                   "video_fb", "video_ig", "post_at", "prompt")

    def reel_save(self, row: dict) -> dict:
        cols = [c for c in self.REEL_FIELDS if c in row]
        status = row.get("status", "ready")
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c not in ("day", "rashi"))
        with self.pool.connection() as conn:
            saved = conn.execute(f"""insert into reels ({", ".join(cols)}, status)
                values ({", ".join(["%s"] * len(cols))}, %s)
                on conflict (day, rashi) do update set {updates}, status = excluded.status, fb_id = null,
                ig_id = null, error = null, posted_at = null returning *""",
                tuple(row[c] for c in cols) + (status,)).fetchone()
            conn.execute("delete from reel_videos where reel_id = %s", (saved["id"],))
        return saved

    def reel_video_put(self, reel_id: int, data: bytes) -> None:
        with self.pool.connection() as conn:
            conn.execute("""insert into reel_videos (reel_id, data, size) values (%s, %s, %s)
                            on conflict (reel_id) do update set data = excluded.data, size = excluded.size,
                            uploaded_at = now()""", (reel_id, data, len(data)))
            conn.execute("""update reels set status = 'ready', video_fb = %s, video_ig = %s, error = null
                            where id = %s""", (f"db:{reel_id}", f"db:{reel_id}", reel_id))

    def reel_video_get(self, reel_id: int) -> bytes | None:
        row = self._one("select data from reel_videos where reel_id = %s", (reel_id,))
        return bytes(row["data"]) if row else None

    def reel_videos_delete_before(self, day) -> int:
        rows = self._all("""delete from reel_videos where reel_id in (select id from reels where day < %s)
                            returning reel_id""", (day,))
        if rows:
            self._run("update reels set video_fb = null, video_ig = null where id = any(%s)",
                      ([r["reel_id"] for r in rows],))
        return len(rows)

    def reel(self, reel_id: int) -> dict | None:
        return self._one("select * from reels where id = %s", (reel_id,))

    def reels_since(self, day) -> list[dict]:
        return self._all("select * from reels where day >= %s order by day, rashi", (day,))

    def reel_due(self, at, day) -> dict | None:
        return self._one("""select * from reels where status in ('ready', 'partial') and day = %s and post_at <= %s
                            order by post_at limit 1""", (day, at))

    def reel_update(self, reel_id: int, **fields) -> None:
        allowed = {"status", "fb_id", "ig_id", "error", "posted_at", "video_fb", "video_ig"}
        cols = [c for c in fields if c in allowed]
        if cols:
            self._run(f"update reels set {', '.join(f'{c} = %s' for c in cols)} where id = %s",
                      (*[fields[c] for c in cols], reel_id))

    def reels_skip_before(self, day) -> int:
        rows = self._all("""update reels set status = 'skipped' where day < %s and status in ('ready', 'partial')
                            returning id""", (day,))
        return len(rows)

    def reels_delete_before(self, day) -> int:
        return len(self._all("delete from reels where day < %s returning id", (day,)))

    # ---- link counter
    def count_click(self, day, source: str) -> None:
        self._run("""insert into link_clicks (day, source, clicks) values (%s, %s, 1)
                     on conflict (day, source) do update set clicks = link_clicks.clicks + 1""", (day, source))

    def link_stats(self, days: int = 14) -> list[dict]:
        today = now().astimezone(IST).date()
        start = today - timedelta(days=days - 1)
        out = {start + timedelta(days=i): {"clicks": {}, "chats": {}, "paid": {}} for i in range(days)}
        ist = "at time zone 'Asia/Kolkata'"
        for r in self._all("select day, source, clicks from link_clicks where day >= %s", (start,)):
            if r["day"] in out:
                out[r["day"]]["clicks"][r["source"]] = int(r["clicks"])
        for r in self._all(f"""select (created_at {ist})::date as day, coalesce(source, 'direct') as source, count(*) as n
                               from users where (created_at {ist})::date >= %s group by 1, 2""", (start,)):
            if r["day"] in out:
                out[r["day"]]["chats"][r["source"]] = int(r["n"])
        for r in self._all(f"""select (p.decided_at {ist})::date as day, coalesce(u.source, 'direct') as source,
                                      count(*) as n
                               from payments p left join users u on u.id = p.user_id
                               where p.status = 'approved' and (p.decided_at {ist})::date >= %s group by 1, 2""",
                           (start,)):
            if r["day"] in out:
                out[r["day"]]["paid"][r["source"]] = int(r["n"])
        return [{"day": d, **v} for d, v in sorted(out.items(), reverse=True)]

    # ---- settings

    # ---- paid products (the yearly report)
    def order_create(self, row: dict) -> dict:
        from psycopg.types.json import Jsonb
        cols = ["token_hash", "product", "name", "dob", "birth_time", "place", "lat", "lon", "tz", "amount_paise",
                "source", "preview"]
        vals = [Jsonb(row[c]) if c == "preview" else row.get(c) for c in cols]
        if vals[1] is None:
            vals[1] = "year2027"
        return self._one(f"insert into orders ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))}) returning *",
                         tuple(vals))

    def order(self, order_id: int) -> dict | None:
        return self._one("select * from orders where id = %s", (order_id,))

    def order_by_token(self, token_hash: str) -> dict | None:
        return self._one("select * from orders where token_hash = %s", (token_hash,))

    def order_update(self, order_id: int, **fields) -> None:
        from psycopg.types.json import Jsonb
        cols = [c for c in fields if c in ORDER_UPDATABLE]
        if cols:
            vals = [Jsonb(fields[c]) if c == "report" and fields[c] is not None else fields[c] for c in cols]
            self._run(f"update orders set {', '.join(f'{c} = %s' for c in cols)} where id = %s", (*vals, order_id))

    def orders(self, statuses: tuple = (), limit: int = 100) -> list[dict]:
        if statuses:
            return self._all("select * from orders where status = any(%s) order by id desc limit %s",
                             (list(statuses), limit))
        return self._all("select * from orders order by id desc limit %s", (limit,))

    def orders_summary(self) -> dict:
        r = self._one("""select count(*) filter (where status = 'approved') as sold,
                                coalesce(sum(amount_paise) filter (where status = 'approved'), 0) as revenue_paise,
                                count(*) filter (where status = 'claimed') as waiting from orders""")
        return {k: int((r or {}).get(k) or 0) for k in ("sold", "revenue_paise", "waiting")}

    def funnel(self, days: int = 7) -> dict:
        start = now().astimezone(IST).date() - timedelta(days=days - 1)
        row = self._one("""
            select count(*) as opened,
              count(*) filter (where exists (select 1 from messages m where m.user_id = u.id and m.role = 'user')) as typed,
              count(*) filter (where u.state ? 'rashi_seen') as rashifal,
              count(*) filter (where coalesce(u.name, u.state->>'name') is not null) as named,
              count(*) filter (where u.dob is not null or u.state->>'dob' is not null) as birth,
              count(*) filter (where u.state->>'step' = 'chat') as reading,
              count(*) filter (where u.free_used > 0 or u.member_until is not null) as asked,
              count(*) filter (where exists (select 1 from payments p where p.user_id = u.id)) as pay_card,
              count(*) filter (where exists (select 1 from payments p where p.user_id = u.id
                                                                      and p.status = 'approved')) as paid
            from users u where (u.created_at at time zone 'Asia/Kolkata')::date >= %s""", (start,))
        return {k: int((row or {}).get(k) or 0) for k in MemoryStore.FUNNEL_STEPS}
    def get_settings(self) -> dict:
        return {r["key"]: r["value"] for r in self._all("select key, value from settings")}

    def set_setting(self, key: str, value) -> None:
        from psycopg.types.json import Jsonb
        self._run("""insert into settings (key, value) values (%s, %s)
                     on conflict (key) do update set value = excluded.value, updated_at = now()""",
                  (key, Jsonb(value)))

    # ---- panel
    def alerts_with_names(self, open_only: bool = True, limit: int = 200) -> list[dict]:
        return self._all("select a.*, u.name from alerts a left join users u on u.id = a.user_id"
                         + (" where not a.resolved" if open_only else "") + " order by a.id desc limit %s", (limit,))

    def resolve_alert(self, alert_id: int) -> None:
        self._run("update alerts set resolved = true where id = %s", (alert_id,))

    def stats(self, days: int = 14) -> dict:
        start = (now().astimezone(IST) - timedelta(days=days - 1)).date()
        ist = "at time zone 'Asia/Kolkata'"
        series = {r["day"]: dict(r) for r in self._all(f"""
            with d as (select generate_series(%s::date, (now() {ist})::date, interval '1 day')::date as day)
            select d.day,
              (select count(*) from users u where (u.created_at {ist})::date = d.day) as new_users,
              (select count(*) from messages m where m.provider is not null and (m.created_at {ist})::date = d.day) as ai_replies,
              (select coalesce(sum(m.tokens), 0) from messages m
                 where m.provider is not null and (m.created_at {ist})::date = d.day) as tokens,
              (select coalesce(sum(p.amount_paise), 0) from payments p
                 where p.status = 'approved' and (p.decided_at {ist})::date = d.day) as revenue_paise
            from d order by d.day""", (start,))}
        totals = self._one("""select
            (select count(*) from users) as users_total,
            (select count(*) from users where member_until > now()) as members_active,
            (select count(*) from users where paused) as paused_chats,
            (select coalesce(sum(amount_paise), 0) from payments where status = 'approved') as revenue_total_paise""")
        providers = self._all("""select provider, count(*) as replies, coalesce(sum(tokens), 0) as tokens
            from messages where provider is not null and (created_at at time zone 'Asia/Kolkata')::date >= %s
            group by provider order by provider""", (start,))
        days_out = [{"day": d, "new_users": int(v["new_users"]), "ai_replies": int(v["ai_replies"]),
                     "tokens": int(v["tokens"]), "revenue_paise": int(v["revenue_paise"])} for d, v in series.items()]
        return {"users_total": int(totals["users_total"]), "members_active": int(totals["members_active"]),
                "paused_chats": int(totals["paused_chats"]), "revenue_total_paise": int(totals["revenue_total_paise"]),
                "days": days_out,
                "providers": [{"provider": r["provider"], "replies": int(r["replies"]), "tokens": int(r["tokens"])}
                              for r in providers]}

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
