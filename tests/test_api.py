"""API tests: the real app under uvicorn, a fake Google, and a temporary DATA_DIR.

Lectures are pre-seeded as cache files, so uploads never call the model.
Run from the repo root:  python -m unittest discover -s tests -v
"""

import http.cookiejar
import io
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="lecture-lens-test-"))
os.environ.update(DATA_DIR=str(TMP), GOOGLE_CLIENT_ID="cid-123", GOOGLE_CLIENT_SECRET="secret-xyz",
                  UPLOADS_PER_DAY="3", SUMMARIES_PER_USER="2", FRONTEND_DIR=str(TMP / "no-frontend"), MODEL_API_KEY="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402
from pypdf import PdfWriter  # noqa: E402

from app import auth, config, main  # noqa: E402
from app.ingest import lecture_id_of  # noqa: E402
from app.llm import LLMError  # noqa: E402
from app.schemas import (  # noqa: E402
    Flashcard, Flashcards, Lecture, Page, Quiz, QuizQuestion, Summary, SummarySection,
)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


APP_PORT, GOOGLE_PORT = free_port(), free_port()
BASE = f"http://127.0.0.1:{APP_PORT}"
CALLBACK = f"{BASE}/api/auth/google/callback"


# ---------- fake Google: a code names the account that signs in ----------

def profile(name: str, verified: bool = True) -> dict:
    return {"sub": f"g-{name}", "email": f"{name}@example.com", "email_verified": verified, "name": name.title()}


PROFILES = {f"code-{n}": profile(n) for n in ["alice", "bob", "carol", "dave", "erin"]}
PROFILES["code-unverified"] = profile("eve", verified=False)


class FakeGoogle(BaseHTTPRequestHandler):
    token_requests: list[dict] = []

    def log_message(self, *args):
        pass

    def _send(self, status: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # token endpoint
        form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        FakeGoogle.token_requests.append(form)
        valid = (form.get("client_id") == "cid-123" and form.get("client_secret") == "secret-xyz"
                 and form.get("redirect_uri") == CALLBACK and form.get("code") in PROFILES)
        if not valid:
            return self._send(400, {"error": "invalid_grant"})
        self._send(200, {"access_token": "at-" + form["code"]})

    def do_GET(self):  # userinfo endpoint
        code = self.headers.get("Authorization", "").removeprefix("Bearer at-")
        if code not in PROFILES:
            return self._send(401, {"error": "invalid_token"})
        self._send(200, PROFILES[code])


# ---------- lectures: tiny PDFs, already "transcribed" ----------

def make_pdf(pages: int) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(100, 100)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def seed_lecture(pages: int) -> tuple[str, bytes]:
    """A PDF whose transcription is already cached, so uploading it costs no model call."""
    data = make_pdf(pages)
    lecture_id = lecture_id_of(data)
    lecture = Lecture(id=lecture_id, filename="seed.pdf", num_pages=pages,
                      pages=[Page(page=i + 1, text=f"page {i + 1}") for i in range(pages)],
                      source={str(i + 1): "model" for i in range(pages)})
    (config.LECTURES / f"{lecture_id}.json").write_text(lecture.model_dump_json())
    (config.UPLOADS / f"{lecture_id}.pdf").write_bytes(data)
    summary = Summary(overview_th="ภาพรวม", overview_en="Overview", sections=[
        SummarySection(title_th="หัวข้อ", title_en="Topic", points_th=["ข้อ"], points_en=["point"], pages=[1])])
    (config.LECTURES / f"{lecture_id}.summary.json").write_text(summary.model_dump_json())
    return lecture_id, data


LECTURES = [seed_lecture(pages) for pages in (3, 4, 5, 6)]


# ---------- an HTTP client with its own cookies that doesn't follow redirects ----------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect())

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers or {})
        try:
            resp = self.opener.open(req)
        except urllib.error.HTTPError as e:
            resp = e
        raw = resp.read()
        is_json = resp.headers.get("content-type", "").startswith("application/json")
        return resp.status, resp.headers, (json.loads(raw) if raw and is_json else raw)

    def get(self, path: str):
        return self.request("GET", path)

    def post_json(self, path: str, obj: dict):
        return self.request("POST", path, json.dumps(obj).encode(), {"Content-Type": "application/json"})

    def upload(self, filename: str, data: bytes):
        b = "----boundary"
        body = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                "Content-Type: application/pdf\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
        return self.request("POST", "/api/lectures", body, {"Content-Type": f"multipart/form-data; boundary={b}"})

    def cookie(self, name: str):
        return next((c for c in self.jar if c.name == name), None)

    def start_sign_in(self, next_path: str = "/") -> str:
        """Returns the state Google would echo back."""
        _, headers, _ = self.get("/api/auth/google/login?next=" + urllib.parse.quote(next_path))
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(headers["location"]).query))["state"]

    def sign_in(self, code: str, next_path: str = "/") -> str:
        """Runs the whole flow; returns where the app sent the browser afterwards."""
        state = self.start_sign_in(next_path)
        _, headers, _ = self.get(f"/api/auth/google/callback?code={code}&state={state}")
        return headers["location"]


def signed_in(name: str) -> Browser:
    b = Browser()
    b.sign_in(f"code-{name}")
    return b


def setUpModule():
    threading.Thread(target=HTTPServer(("127.0.0.1", GOOGLE_PORT), FakeGoogle).serve_forever, daemon=True).start()
    auth.TOKEN_URL = f"http://127.0.0.1:{GOOGLE_PORT}/token"
    auth.USERINFO_URL = f"http://127.0.0.1:{GOOGLE_PORT}/userinfo"
    global SERVER
    SERVER = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=APP_PORT, log_level="warning"))
    threading.Thread(target=SERVER.run, daemon=True).start()
    while not SERVER.started:
        time.sleep(0.02)


def tearDownModule():
    SERVER.should_exit = True


class SignInRequired(unittest.TestCase):
    def test_health_is_public(self):
        self.assertEqual(Browser().get("/api/health")[0], 200)

    def test_every_user_route_needs_a_session(self):
        lecture_id, data = LECTURES[0]
        anon = Browser()
        for path in ["/api/me", "/api/library", f"/api/lectures/{lecture_id}", f"/api/lectures/{lecture_id}/pdf",
                     f"/api/lectures/{lecture_id}/summary", f"/api/lectures/{lecture_id}/attempts"]:
            with self.subTest(path=path):
                self.assertEqual(anon.get(path)[0], 401)
        self.assertEqual(anon.upload("x.pdf", data)[0], 401)


class GoogleSignIn(unittest.TestCase):
    def test_login_sends_the_user_to_google(self):
        status, headers, _ = Browser().get("/api/auth/google/login")
        url = urllib.parse.urlsplit(headers["location"])
        query = dict(urllib.parse.parse_qsl(url.query))
        self.assertEqual(status, 303)
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}", auth.AUTH_URL)
        self.assertEqual(query["client_id"], "cid-123")
        self.assertEqual(query["redirect_uri"], CALLBACK)
        self.assertEqual(query["scope"], "openid email profile")

    def test_sign_in_returns_to_the_starting_page_with_a_session(self):
        b = Browser()
        self.assertEqual(b.sign_in("code-alice", "/lecture/abc?tab=quiz"), "/lecture/abc?tab=quiz")
        status, _, me = b.get("/api/me")
        self.assertEqual((status, me["email"]), (200, "alice@example.com"))
        self.assertIsNone(b.cookie("ll_oauth"))

    def test_session_cookie_is_httponly_and_lax(self):
        b = Browser()
        state = b.start_sign_in()
        _, headers, _ = b.get(f"/api/auth/google/callback?code=code-alice&state={state}")
        cookie = next(c for c in headers.get_all("set-cookie") if c.startswith("ll_session="))
        self.assertIn("HttpOnly", cookie)
        self.assertIn("samesite=lax", cookie.lower())

    def test_database_holds_a_hash_not_the_token(self):
        token = signed_in("alice").cookie("ll_session").value
        with sqlite3.connect(config.DB_PATH) as con:
            stored = [r[0] for r in con.execute("SELECT token_hash FROM sessions")]
        self.assertNotIn(token, stored)

    def test_a_wrong_state_signs_nobody_in(self):
        b = Browser()
        state = b.start_sign_in()
        before = len(FakeGoogle.token_requests)
        _, headers, _ = b.get(f"/api/auth/google/callback?code=code-alice&state=x{state}")
        self.assertEqual(headers["location"], "/?signin=failed")
        self.assertIsNone(b.cookie("ll_session"))
        self.assertEqual(len(FakeGoogle.token_requests), before, "no code exchange without a matching state")

    def test_a_state_works_once(self):
        b = Browser()
        state = b.start_sign_in()
        b.get(f"/api/auth/google/callback?code=code-alice&state=x{state}")
        _, headers, _ = b.get(f"/api/auth/google/callback?code=code-alice&state={state}")
        self.assertEqual(headers["location"], "/?signin=failed")

    def test_refused_sign_ins(self):
        for code in ["code-unverified", "code-unknown"]:
            with self.subTest(code=code):
                b = Browser()
                self.assertEqual(b.sign_in(code), "/?signin=failed")
                self.assertIsNone(b.cookie("ll_session"))

    def test_return_path_never_leaves_the_site(self):
        for target in ["//evil.example/x", "https://evil.example/", "/\\evil.example"]:
            with self.subTest(target=target):
                self.assertEqual(Browser().sign_in("code-alice", target), "/")

    def test_logout_ends_the_session_for_good(self):
        b = signed_in("alice")
        token = b.cookie("ll_session").value
        self.assertEqual(b.request("POST", "/api/auth/logout")[0], 204)
        replay = Browser()
        replay.jar.set_cookie(http.cookiejar.Cookie(0, "ll_session", token, None, False, "127.0.0.1", False, False,
                                                    "/", True, False, None, False, None, None, {}))
        self.assertEqual(replay.get("/api/me")[0], 401)

    def test_without_a_client_id_sign_in_is_503(self):
        saved, config.GOOGLE_CLIENT_ID = config.GOOGLE_CLIENT_ID, ""
        try:
            self.assertEqual(Browser().get("/api/auth/google/login")[0], 503)
        finally:
            config.GOOGLE_CLIENT_ID = saved


class Library(unittest.TestCase):
    def test_users_only_see_their_own_lectures(self):
        lecture_id, data = LECTURES[0]
        bob, carol = signed_in("bob"), signed_in("carol")
        self.assertEqual(bob.get(f"/api/lectures/{lecture_id}")[0], 404, "cached but not in Bob's library")
        self.assertEqual(bob.upload("Bob's notes.pdf", data)[0], 200)
        self.assertEqual(bob.get(f"/api/lectures/{lecture_id}")[2]["filename"], "Bob's notes.pdf")
        self.assertEqual(bob.get(f"/api/lectures/{lecture_id}/pdf")[0], 200)
        for path in [f"/api/lectures/{lecture_id}", f"/api/lectures/{lecture_id}/pdf",
                     f"/api/lectures/{lecture_id}/attempts"]:
            with self.subTest(path=path):
                self.assertEqual(carol.get(path)[0], 404)
        self.assertEqual(carol.get("/api/library")[2], [])

    def test_remove_hides_the_lecture_and_keeps_shared_files(self):
        lecture_id, data = LECTURES[0]
        dave = signed_in("dave")
        dave.upload("a.pdf", data)
        dave.post_json(f"/api/lectures/{lecture_id}/attempts", {"lang": "th", "correct": 1, "total": 2})
        self.assertEqual(dave.request("DELETE", f"/api/library/{lecture_id}")[0], 204)
        self.assertEqual(dave.get(f"/api/lectures/{lecture_id}")[0], 404)
        self.assertTrue((config.UPLOADS / f"{lecture_id}.pdf").exists())
        dave.upload("a.pdf", data)
        self.assertEqual(dave.get(f"/api/lectures/{lecture_id}/attempts")[2], [], "history went with the removal")


class DailyUploadLimit(unittest.TestCase):
    """UPLOADS_PER_DAY=3 in this module."""

    def test_new_lectures_over_the_limit_are_refused(self):
        erin = signed_in("erin")
        for lecture_id, data in LECTURES[:3]:
            self.assertEqual(erin.upload("x.pdf", data)[0], 200)
        status, _, body = erin.upload("x.pdf", LECTURES[3][1])
        self.assertEqual(status, 429, body)
        self.assertEqual(erin.upload("renamed.pdf", LECTURES[0][1])[0], 200, "re-adding one you have is free")

    def test_removing_lectures_does_not_free_up_uploads(self):
        user = Browser()
        PROFILES["code-frank"] = profile("frank")
        user.sign_in("code-frank")
        for lecture_id, data in LECTURES[:3]:
            self.assertEqual(user.upload("x.pdf", data)[0], 200)
            user.request("DELETE", f"/api/library/{lecture_id}")
        status, _, body = user.upload("x.pdf", LECTURES[3][1])
        self.assertEqual(status, 429, f"3 uploads today, then removed: a fourth must still be refused ({body})")


def new_user(name: str) -> Browser:
    PROFILES[f"code-{name}"] = profile(name)
    return signed_in(name)


class SummaryOnDemand(unittest.TestCase):
    """SUMMARIES_PER_USER=2 in this module: POST makes a summary and uses a slot, GET reads one you made."""

    def make(self, user: Browser, lecture_id: str) -> int:
        return user.request("POST", f"/api/lectures/{lecture_id}/summary")[0]

    def read(self, user: Browser, lecture_id: str) -> int:
        return user.get(f"/api/lectures/{lecture_id}/summary")[0]

    def test_opening_a_lecture_uses_no_slot(self):
        user = new_user("heidi")
        lecture_id, data = LECTURES[0]
        _, _, info = user.upload("x.pdf", data)
        self.assertFalse(info["has_summary"])
        self.assertEqual(self.read(user, lecture_id), 409, "no summary until you ask for one")
        self.assertEqual(user.get("/api/me")[2]["summaries_left"], 2)

    def test_making_a_summary_uses_one_slot_and_reopening_is_free(self):
        user = new_user("ivan")
        lecture_id, data = LECTURES[0]
        user.upload("x.pdf", data)
        self.assertEqual(self.make(user, lecture_id), 200)
        self.assertTrue(user.get(f"/api/lectures/{lecture_id}")[2]["has_summary"])
        self.assertEqual(self.read(user, lecture_id), 200)
        self.assertEqual(self.make(user, lecture_id), 200, "asking again for one you have is free")
        self.assertEqual(user.get("/api/me")[2]["summaries_left"], 1)

    def test_a_third_summary_is_refused_and_the_lecture_still_works(self):
        user = new_user("judy")
        for lecture_id, data in LECTURES[:3]:
            user.upload("x.pdf", data)
        self.assertEqual(self.make(user, LECTURES[0][0]), 200)
        self.assertEqual(self.make(user, LECTURES[1][0]), 200)
        self.assertEqual(self.make(user, LECTURES[2][0]), 429)
        self.assertEqual(user.get("/api/me")[2]["summaries_left"], 0)
        self.assertEqual(self.read(user, LECTURES[0][0]), 200)

    def test_the_limit_is_per_user(self):
        a, b = new_user("ken"), new_user("liz")
        for user in (a, b):
            for lecture_id, data in LECTURES[:2]:
                user.upload("x.pdf", data)
                self.assertEqual(self.make(user, lecture_id), 200)

    def test_removing_a_lecture_does_not_free_a_slot(self):
        user = new_user("mallory")
        for lecture_id, data in LECTURES[:3]:
            user.upload("x.pdf", data)
        self.make(user, LECTURES[0][0])
        self.make(user, LECTURES[1][0])
        user.request("DELETE", f"/api/library/{LECTURES[0][0]}")
        self.assertEqual(self.make(user, LECTURES[2][0]), 429)

    def test_a_failed_summary_does_not_use_a_slot(self):
        user = new_user("niaj")
        lecture_id, data = LECTURES[0]
        user.upload("x.pdf", data)
        with mock.patch("app.generate.summary", side_effect=LLMError("model down")):
            self.assertEqual(self.make(user, lecture_id), 502)
        self.assertEqual(user.get("/api/me")[2]["summaries_left"], 2)
        self.assertEqual(self.read(user, lecture_id), 409)


def fake_quiz(*args, **kwargs) -> Quiz:
    return Quiz(questions=[QuizQuestion(question="Q", choices=["a", "b", "c", "d"], answer_index=0,
                                        explanation="e", source_page=1, evidence="page 1")])


def fake_cards(*args, **kwargs) -> Flashcards:
    return Flashcards(cards=[Flashcard(front="F", back="B", source_page=1, evidence="page 1")])


class OnePerLecturePerLanguage(unittest.TestCase):
    """A quiz, a mistakes-practice set and a flashcard deck: one each per lecture, per language, per user."""

    def setUp(self):
        patches = [mock.patch("app.generate.quiz", side_effect=fake_quiz),
                   mock.patch("app.generate.flashcards", side_effect=fake_cards)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def user_with_lecture(self, name: str) -> tuple[Browser, str]:
        user = new_user(name)
        lecture_id, data = LECTURES[0]
        user.upload("x.pdf", data)
        return user, lecture_id

    def quiz(self, user, lecture_id, lang="th", focus_pages=()):
        return user.post_json(f"/api/lectures/{lecture_id}/quiz", {"lang": lang, "focus_pages": list(focus_pages)})[0]

    def cards(self, user, lecture_id, lang="th"):
        return user.post_json(f"/api/lectures/{lecture_id}/flashcards", {"lang": lang})[0]

    def generated(self, user, lecture_id, lang="th"):
        return user.get(f"/api/lectures/{lecture_id}/generated?lang={lang}")[2]

    def test_nothing_is_generated_at_first(self):
        user, lecture_id = self.user_with_lecture("olivia")
        self.assertEqual(self.generated(user, lecture_id), {"quiz": None, "practice": None, "cards": None})

    def test_one_quiz_per_language_and_it_is_kept(self):
        user, lecture_id = self.user_with_lecture("peggy")
        self.assertEqual(self.quiz(user, lecture_id, "th"), 200)
        self.assertEqual(self.quiz(user, lecture_id, "th"), 429)
        self.assertEqual(self.quiz(user, lecture_id, "en"), 200, "English has its own")
        kept = self.generated(user, lecture_id, "th")["quiz"]
        self.assertEqual((kept["questions"][0]["question"], kept["stats"]["total"]), ("Q", 1))

    def test_one_practice_set_besides_the_quiz(self):
        user, lecture_id = self.user_with_lecture("quinn")
        self.assertEqual(self.quiz(user, lecture_id), 200)
        self.assertEqual(self.quiz(user, lecture_id, focus_pages=[1]), 200)
        self.assertEqual(self.quiz(user, lecture_id, focus_pages=[2]), 429)
        self.assertIsNotNone(self.generated(user, lecture_id)["practice"])

    def test_one_deck_per_language(self):
        user, lecture_id = self.user_with_lecture("rupert")
        self.assertEqual(self.cards(user, lecture_id, "th"), 200)
        self.assertEqual(self.cards(user, lecture_id, "th"), 429)
        self.assertEqual(self.cards(user, lecture_id, "en"), 200)
        self.assertEqual(self.generated(user, lecture_id, "en")["cards"]["cards"][0]["front"], "F")

    def test_limits_are_per_user(self):
        a, lecture_id = self.user_with_lecture("sybil")
        b, _ = self.user_with_lecture("trent")
        self.assertEqual(self.quiz(a, lecture_id), 200)
        self.assertEqual(self.quiz(b, lecture_id), 200)
        self.assertIsNone(self.generated(b, lecture_id, "en")["quiz"])

    def test_removing_and_re_adding_keeps_what_you_made(self):
        user, lecture_id = self.user_with_lecture("victor")
        self.quiz(user, lecture_id)
        user.request("DELETE", f"/api/library/{lecture_id}")
        user.upload("x.pdf", LECTURES[0][1])
        self.assertEqual(self.quiz(user, lecture_id), 429)
        self.assertIsNotNone(self.generated(user, lecture_id)["quiz"])

    def test_a_failed_generation_can_be_tried_again(self):
        user, lecture_id = self.user_with_lecture("walter")
        with mock.patch("app.generate.quiz", side_effect=LLMError("model down")):
            self.assertEqual(self.quiz(user, lecture_id), 502)
        self.assertIsNone(self.generated(user, lecture_id)["quiz"])
        self.assertEqual(self.quiz(user, lecture_id), 200)

    def test_only_your_own_lectures(self):
        _, lecture_id = self.user_with_lecture("xena")
        stranger = new_user("yuri")
        self.assertEqual(self.quiz(stranger, lecture_id), 404)
        self.assertEqual(stranger.get(f"/api/lectures/{lecture_id}/generated?lang=th")[0], 404)


class Attempts(unittest.TestCase):
    def test_attempts_are_validated_and_listed_newest_first(self):
        lecture_id, data = LECTURES[1]
        b = Browser()
        PROFILES["code-grace"] = profile("grace")
        b.sign_in("code-grace")
        b.upload("x.pdf", data)
        status, _, saved = b.post_json(f"/api/lectures/{lecture_id}/attempts",
                                       {"lang": "th", "correct": 7, "total": 10, "wrong_pages": [3]})
        self.assertEqual((status, saved["wrong_pages"]), (201, [3]))
        b.post_json(f"/api/lectures/{lecture_id}/attempts", {"lang": "en", "correct": 2, "total": 2})
        for bad in [{"lang": "th", "correct": 11, "total": 10}, {"lang": "fr", "correct": 1, "total": 1}]:
            with self.subTest(body=bad):
                self.assertEqual(b.post_json(f"/api/lectures/{lecture_id}/attempts", bad)[0], 422)
        self.assertEqual([a["lang"] for a in b.get(f"/api/lectures/{lecture_id}/attempts")[2]], ["en", "th"])


if __name__ == "__main__":
    unittest.main()
