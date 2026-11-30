"""Accounts, sign-in sessions, each user's library and quiz attempts, in one SQLite file on the
data volume. Lectures themselves stay shared files (see ingest.py); the library says who may open which."""

import json
import secrets
import hashlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from . import config
from .schemas import Attempt, AttemptCreate, User

SESSION_DAYS = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id          INTEGER PRIMARY KEY,
  google_sub  TEXT NOT NULL UNIQUE,
  email       TEXT NOT NULL,
  name        TEXT NOT NULL,
  picture     TEXT NOT NULL,
  created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash  TEXT PRIMARY KEY,  -- sha256 of the cookie value; the raw token is never stored
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS library (
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lecture_id  TEXT NOT NULL,
  filename    TEXT NOT NULL,     -- the name this user uploaded it under
  num_pages   INTEGER NOT NULL,
  added_at    INTEGER NOT NULL,
  PRIMARY KEY (user_id, lecture_id)
);
CREATE TABLE IF NOT EXISTS uploads (  -- append-only, for the daily limit: removing a lecture must not free a slot
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lecture_id  TEXT NOT NULL,
  uploaded_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS uploads_by_user ON uploads (user_id, uploaded_at);
CREATE TABLE IF NOT EXISTS summaries (  -- which lectures' summaries each user has used a slot on
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lecture_id  TEXT NOT NULL,
  granted_at  INTEGER NOT NULL,
  PRIMARY KEY (user_id, lecture_id)
);
CREATE TABLE IF NOT EXISTS generated (  -- one quiz, practice set and deck per lecture, language and user
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lecture_id  TEXT NOT NULL,
  kind        TEXT NOT NULL,  -- quiz | practice | cards
  lang        TEXT NOT NULL,
  body        TEXT,           -- the response JSON; NULL while the model is still writing it
  created_at  INTEGER NOT NULL,
  PRIMARY KEY (user_id, lecture_id, kind, lang)
);
CREATE TABLE IF NOT EXISTS attempts (
  id          INTEGER PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lecture_id  TEXT NOT NULL,
  lang        TEXT NOT NULL,
  correct     INTEGER NOT NULL,
  total       INTEGER NOT NULL,
  wrong_pages TEXT NOT NULL,     -- JSON list of page numbers
  created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_by_lecture ON attempts (user_id, lecture_id, created_at);
"""


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:  # one transaction: commit on success, roll back on error
            yield con
    finally:
        con.close()


def init() -> None:
    with _db() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user(row: sqlite3.Row) -> User:
    return User(id=row["id"], email=row["email"], name=row["name"], picture=row["picture"])


# ---------- users and sessions ----------


def upsert_user(google_sub: str, email: str, name: str, picture: str) -> int:
    with _db() as con:
        row = con.execute(
            """INSERT INTO users (google_sub, email, name, picture, created_at) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (google_sub) DO UPDATE SET email = excluded.email, name = excluded.name,
                                                     picture = excluded.picture
               RETURNING id""",
            (google_sub, email, name, picture, int(time.time())),
        ).fetchone()
        return row["id"]


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with _db() as con:
        con.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        con.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_hash(token), user_id, now + SESSION_DAYS * 86400))
    return token


def session_user(token: str) -> User | None:
    if not token:
        return None
    with _db() as con:
        row = con.execute(
            """SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id
               WHERE token_hash = ? AND expires_at > ?""",
            (_hash(token), int(time.time())),
        ).fetchone()
    return _user(row) if row else None


def delete_session(token: str) -> None:
    with _db() as con:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))


# ---------- library ----------


def library_entry(user_id: int, lecture_id: str) -> sqlite3.Row | None:
    with _db() as con:
        return con.execute(
            "SELECT * FROM library WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id)
        ).fetchone()


def library_add(user_id: int, lecture_id: str, filename: str, num_pages: int) -> None:
    """Adding a lecture that is already there only renames it: it keeps its date and doesn't count
    against the daily upload limit."""
    now = int(time.time())
    with _db() as con:
        if not con.execute("SELECT 1 FROM library WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id)).fetchone():
            con.execute("INSERT INTO uploads VALUES (?, ?, ?)", (user_id, lecture_id, now))
        con.execute(
            """INSERT INTO library VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (user_id, lecture_id) DO UPDATE SET filename = excluded.filename""",
            (user_id, lecture_id, filename, num_pages, now),
        )


def library_list(user_id: int) -> list[sqlite3.Row]:
    with _db() as con:
        return con.execute(
            "SELECT * FROM library WHERE user_id = ? ORDER BY added_at DESC, lecture_id", (user_id,)
        ).fetchall()


def library_remove(user_id: int, lecture_id: str) -> None:
    with _db() as con:
        con.execute("DELETE FROM library WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id))
        con.execute("DELETE FROM attempts WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id))


def uploads_since(user_id: int, since: int) -> int:
    with _db() as con:
        return con.execute(
            "SELECT count(*) FROM uploads WHERE user_id = ? AND uploaded_at >= ?", (user_id, since)
        ).fetchone()[0]


# ---------- summaries ----------


def claim_summary(user_id: int, lecture_id: str, limit: int) -> Literal["had", "new", "denied"]:
    """Use one of the user's summary slots on this lecture. One INSERT does the count and the claim,
    so two requests at once can't both take the last slot."""
    with _db() as con:
        claimed = con.execute(
            """INSERT INTO summaries (user_id, lecture_id, granted_at)
               SELECT ?, ?, ? WHERE (SELECT count(*) FROM summaries WHERE user_id = ?) < ?
               ON CONFLICT (user_id, lecture_id) DO NOTHING""",
            (user_id, lecture_id, int(time.time()), user_id, limit),
        ).rowcount
        if claimed:
            return "new"
        had = con.execute(
            "SELECT 1 FROM summaries WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id)
        ).fetchone()
        return "had" if had else "denied"


def has_summary(user_id: int, lecture_id: str) -> bool:
    with _db() as con:
        return con.execute(
            "SELECT 1 FROM summaries WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id)
        ).fetchone() is not None


def summaries_used(user_id: int) -> int:
    with _db() as con:
        return con.execute("SELECT count(*) FROM summaries WHERE user_id = ?", (user_id,)).fetchone()[0]


def release_summary(user_id: int, lecture_id: str) -> None:
    """Give back a slot claimed for a summary that then failed."""
    with _db() as con:
        con.execute("DELETE FROM summaries WHERE user_id = ? AND lecture_id = ?", (user_id, lecture_id))


# ---------- quiz, practice set, flashcards: one each per lecture and language ----------

Kind = Literal["quiz", "practice", "cards"]


def claim_generated(user_id: int, lecture_id: str, kind: Kind, lang: str) -> bool:
    """Reserve the one slot before calling the model, so a double click can't make two."""
    with _db() as con:
        return con.execute(
            "INSERT INTO generated (user_id, lecture_id, kind, lang, created_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT DO NOTHING",
            (user_id, lecture_id, kind, lang, int(time.time())),
        ).rowcount == 1


def save_generated(user_id: int, lecture_id: str, kind: Kind, lang: str, body: str) -> None:
    with _db() as con:
        con.execute("UPDATE generated SET body = ? WHERE user_id = ? AND lecture_id = ? AND kind = ? AND lang = ?",
                    (body, user_id, lecture_id, kind, lang))


def release_generated(user_id: int, lecture_id: str, kind: Kind, lang: str) -> None:
    with _db() as con:
        con.execute("DELETE FROM generated WHERE user_id = ? AND lecture_id = ? AND kind = ? AND lang = ?",
                    (user_id, lecture_id, kind, lang))


def generated(user_id: int, lecture_id: str, lang: str) -> dict[str, str]:
    """kind -> response JSON, for the ones that are finished."""
    with _db() as con:
        rows = con.execute(
            "SELECT kind, body FROM generated WHERE user_id = ? AND lecture_id = ? AND lang = ? AND body IS NOT NULL",
            (user_id, lecture_id, lang),
        ).fetchall()
    return {r["kind"]: r["body"] for r in rows}


# ---------- quiz attempts ----------


def attempt_add(user_id: int, lecture_id: str, a: AttemptCreate) -> Attempt:
    now = int(time.time())
    with _db() as con:
        con.execute(
            "INSERT INTO attempts (user_id, lecture_id, lang, correct, total, wrong_pages, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, lecture_id, a.lang, a.correct, a.total, json.dumps(a.wrong_pages), now),
        )
    return Attempt(**a.model_dump(), created_at=now)


def attempts_list(user_id: int, lecture_id: str) -> list[Attempt]:
    with _db() as con:
        rows = con.execute(
            "SELECT * FROM attempts WHERE user_id = ? AND lecture_id = ? ORDER BY created_at DESC, id DESC",
            (user_id, lecture_id),
        ).fetchall()
    return [
        Attempt(lang=r["lang"], correct=r["correct"], total=r["total"],
                wrong_pages=json.loads(r["wrong_pages"]), created_at=r["created_at"])
        for r in rows
    ]
