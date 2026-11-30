"""Lecture Lens API.  Run:  uvicorn app.main:app --reload --port 8000  (UI: cd web && npm run dev)"""

import asyncio
import hmac
import logging
import secrets
import time
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, config, db, generate
from .ingest import ingest_pdf, lecture_id_of, load_lecture, pdf_path
from .llm import LLMError
from .schemas import (
    Attempt, AttemptCreate, FlashcardRequest, FlashcardsResponse, Generated, Health, Lang, LectureInfo,
    LibraryItem, Me, Page, QuizRequest, QuizResponse, Summary, User,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("lecture_lens")
app = FastAPI(title="Lecture Lens")
db.init()

SESSION_COOKIE = "ll_session"
OAUTH_COOKIE = "ll_oauth"  # "<state>|<path to return to>", lives for the 10 minutes of a sign-in


def _set_cookie(request: Request, resp: Response, name: str, value: str, max_age: int) -> None:
    resp.set_cookie(name, value, max_age=max_age, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https")


def current_user(request: Request) -> User:
    user = db.session_user(request.cookies.get(SESSION_COOKIE, ""))
    if not user:
        raise HTTPException(401, "sign in required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


# ---------- sign in ----------


def _safe_next(path: str) -> str:
    """Only same-site paths, so the sign-in link can't be used to redirect elsewhere."""
    return path if path.startswith("/") and not path.startswith(("//", "/\\")) else "/"


@app.get("/api/auth/google/login", include_in_schema=False)
def google_login(request: Request, next: str = "/"):
    if not config.GOOGLE_CLIENT_ID:
        raise HTTPException(503, "sign-in is not configured (GOOGLE_CLIENT_ID is empty)")
    state = secrets.token_urlsafe(24)
    resp = RedirectResponse(auth.authorize_url(str(request.url_for("google_callback")), state), 303)
    _set_cookie(request, resp, OAUTH_COOKIE, f"{state}|{_safe_next(next)}", 600)
    return resp


@app.get("/api/auth/google/callback", include_in_schema=False)
async def google_callback(request: Request, code: str = "", state: str = ""):
    saved_state, _, next_path = request.cookies.get(OAUTH_COOKIE, "").partition("|")
    resp = RedirectResponse("/?signin=failed", 303)
    resp.delete_cookie(OAUTH_COOKIE)
    if not (code and saved_state and hmac.compare_digest(state, saved_state)):
        return resp  # cancelled on Google's page, expired, or not started here
    try:
        profile = await asyncio.to_thread(auth.fetch_profile, code, str(request.url_for("google_callback")))
    except auth.GoogleError as e:
        log.warning("Google sign-in failed: %s", e)
        return resp
    user_id = db.upsert_user(profile.sub, profile.email, profile.name, profile.picture)
    resp.headers["location"] = _safe_next(next_path)
    _set_cookie(request, resp, SESSION_COOKIE, db.create_session(user_id), db.SESSION_DAYS * 86400)
    return resp


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    db.delete_session(request.cookies.get(SESSION_COOKIE, ""))
    response.delete_cookie(SESSION_COOKIE)


@app.get("/api/me")
def me(user: CurrentUser) -> Me:
    return Me(**user.model_dump(), summaries_left=max(0, config.SUMMARIES_PER_USER - db.summaries_used(user.id)))


# ---------- lectures (each user sees only the ones in their library) ----------


def _lecture(user: User, lecture_id: str):
    lecture = load_lecture(lecture_id) if db.library_entry(user.id, lecture_id) else None
    if not lecture:
        raise HTTPException(404, "lecture not found; upload it again")
    return lecture


def _model_error(e: LLMError):
    return HTTPException(502, f"Model API error: {e}")


@app.get("/api/health")
def health() -> Health:
    return Health(ok=True, model=config.MODEL, api_key_configured=bool(config.MODEL_API_KEY))


@app.post("/api/lectures")
async def upload(user: CurrentUser, file: UploadFile = File(...)) -> LectureInfo:
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(400, "please upload a PDF (export your slides as PDF first)")
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"file is larger than {config.MAX_UPLOAD_MB} MB")
    if (not db.library_entry(user.id, lecture_id_of(data))
            and db.uploads_since(user.id, int(time.time()) - 86400) >= config.UPLOADS_PER_DAY):
        raise HTTPException(429, f"you can add {config.UPLOADS_PER_DAY} new lectures per day; try again tomorrow")
    try:
        lecture = await ingest_pdf(filename, data)
    except LLMError as e:
        raise _model_error(e)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.library_add(user.id, lecture.id, filename, lecture.num_pages)
    return _info(user, lecture, filename)


def _info(user: User, lecture, filename: str) -> LectureInfo:
    return LectureInfo(id=lecture.id, filename=filename, num_pages=lecture.num_pages,
                       fallback_pages=lecture.fallback_pages, has_summary=db.has_summary(user.id, lecture.id))


@app.get("/api/lectures/{lecture_id}")
def get_lecture(user: CurrentUser, lecture_id: str) -> LectureInfo:
    lecture = _lecture(user, lecture_id)
    return _info(user, lecture, db.library_entry(user.id, lecture_id)["filename"])


@app.get("/api/library")
def library(user: CurrentUser) -> list[LibraryItem]:
    return [LibraryItem(id=r["lecture_id"], filename=r["filename"], num_pages=r["num_pages"], added_at=r["added_at"])
            for r in db.library_list(user.id)]


@app.delete("/api/library/{lecture_id}", status_code=204)
def remove_from_library(user: CurrentUser, lecture_id: str) -> None:
    """Removes it from this user's library and history. The shared lecture files stay."""
    db.library_remove(user.id, lecture_id)


@app.get("/api/lectures/{lecture_id}/attempts")
def list_attempts(user: CurrentUser, lecture_id: str) -> list[Attempt]:
    _lecture(user, lecture_id)
    return db.attempts_list(user.id, lecture_id)


@app.post("/api/lectures/{lecture_id}/attempts", status_code=201)
def add_attempt(user: CurrentUser, lecture_id: str, attempt: AttemptCreate) -> Attempt:
    _lecture(user, lecture_id)
    return db.attempt_add(user.id, lecture_id, attempt)


@app.post("/api/lectures/{lecture_id}/summary")
async def make_summary(user: CurrentUser, lecture_id: str) -> Summary:
    """Uses one of the user's SUMMARIES_PER_USER slots, unless they already made this one."""
    lecture = _lecture(user, lecture_id)
    claim = db.claim_summary(user.id, lecture_id, config.SUMMARIES_PER_USER)
    if claim == "denied":
        raise HTTPException(429, f"you have used all {config.SUMMARIES_PER_USER} summaries on your account; "
                                 "the quiz and flashcards still work")
    try:
        return await generate.summary(lecture)
    except LLMError as e:
        if claim == "new":
            db.release_summary(user.id, lecture_id)
        raise _model_error(e)


@app.get("/api/lectures/{lecture_id}/summary")
async def get_summary(user: CurrentUser, lecture_id: str) -> Summary:
    """A summary this user already made. 409 until they make one (POST)."""
    lecture = _lecture(user, lecture_id)
    if not db.has_summary(user.id, lecture_id):
        raise HTTPException(409, "no summary for this lecture yet")
    try:
        return await generate.summary(lecture)
    except LLMError as e:
        raise _model_error(e)


@app.get("/api/lectures/{lecture_id}/generated")
def get_generated(user: CurrentUser, lecture_id: str, lang: Lang) -> Generated:
    _lecture(user, lecture_id)
    made = db.generated(user.id, lecture_id, lang)
    return Generated(
        quiz=QuizResponse.model_validate_json(made["quiz"]) if "quiz" in made else None,
        practice=QuizResponse.model_validate_json(made["practice"]) if "practice" in made else None,
        cards=FlashcardsResponse.model_validate_json(made["cards"]) if "cards" in made else None,
    )


NAMES = {"quiz": "quiz", "practice": "mistakes practice set", "cards": "flashcard deck"}


async def _once(user: User, lecture_id: str, kind: db.Kind, lang: str, make):
    """Make it if this user hasn't made this kind for this lecture and language; keep it."""
    if not db.claim_generated(user.id, lecture_id, kind, lang):
        raise HTTPException(429, f"you already made the {lang.upper()} {NAMES[kind]} for this lecture")
    try:
        result = await make()
    except BaseException as e:
        db.release_generated(user.id, lecture_id, kind, lang)
        if isinstance(e, LLMError):
            raise _model_error(e)
        raise
    db.save_generated(user.id, lecture_id, kind, lang, result.model_dump_json())
    return result


@app.post("/api/lectures/{lecture_id}/quiz")
async def make_quiz(user: CurrentUser, lecture_id: str, req: QuizRequest) -> QuizResponse:
    """One quiz and one practice set (focus_pages set) per lecture and language."""
    lecture = _lecture(user, lecture_id)

    async def make():
        q = await generate.quiz(lecture, req.lang, req.n, req.focus_pages, difficulty=req.difficulty)
        return QuizResponse(questions=q.questions, stats=generate.stats(q.questions))

    return await _once(user, lecture_id, "practice" if req.focus_pages else "quiz", req.lang, make)


@app.post("/api/lectures/{lecture_id}/flashcards")
async def make_flashcards(user: CurrentUser, lecture_id: str, req: FlashcardRequest) -> FlashcardsResponse:
    """One deck per lecture and language."""
    lecture = _lecture(user, lecture_id)

    async def make():
        f = await generate.flashcards(lecture, req.lang, req.n)
        return FlashcardsResponse(cards=f.cards, stats=generate.stats(f.cards))

    return await _once(user, lecture_id, "cards", req.lang, make)


@app.get("/api/lectures/{lecture_id}/pages/{page}")
def page_text(user: CurrentUser, lecture_id: str, page: int) -> Page:
    for p in _lecture(user, lecture_id).pages:
        if p.page == page:
            return p
    raise HTTPException(404, "no such page")


@app.get("/api/lectures/{lecture_id}/pdf", response_class=FileResponse,
         responses={200: {"content": {"application/pdf": {}}, "description": "The uploaded PDF"}})
def get_pdf(user: CurrentUser, lecture_id: str):
    _lecture(user, lecture_id)
    path = pdf_path(lecture_id)
    if not path.is_file():
        raise HTTPException(404, "pdf not found")
    return FileResponse(path, media_type="application/pdf")


class SPAFiles(StaticFiles):
    """Serve the frontend; any unknown non-API path gets index.html so client-side routes
    like /lecture/<id> survive a refresh. Unknown /api/* paths stay a 404."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404 or path == "api" or path.startswith("api/"):
                raise
            return await super().get_response("index.html", scope)


if (config.FRONTEND_DIR / "index.html").is_file():
    app.mount("/", SPAFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
else:
    logging.getLogger("lecture_lens").info(
        "No frontend build at %s: serving the API only. Run `cd web && npm run dev` for the UI.", config.FRONTEND_DIR)
