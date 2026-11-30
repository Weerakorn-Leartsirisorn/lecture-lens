# Lecture Lens

Upload lecture slides (PDF) and get a bilingual Thai/English summary, a practice quiz and flashcards.
Every question and flashcard cites the slide it came from, and the app checks that the quoted text
really is on that slide before marking it verified.

**Live:** https://lecture-lens.fly.dev (sign in with Google)

Built for the Meta Global AI Developer Hackathon 2026 with Muse Spark on the Meta Model API.

![Quiz: a wrong answer, the right one, the explanation, and the verified quote from slide 4, which the viewer on the right has opened](docs/screenshots/quiz.png)

## The problem
At Thai universities, lectures mix Thai and English and the slides are dense. Generic AI summarizers
invent facts and translate technical terms into Thai nobody uses in class, and students can't tell
whether a generated question is even covered by their slides.

## What it does
- **Reads every slide**, including tables, formulas and text inside diagrams.
- **Bilingual summary**: Thai and English, sections in lecture order, a key-term glossary.
  Technical terms stay in English, the way they are used in class.
- **Quiz**: multiple choice, with three difficulty levels. After each answer you see the explanation,
  the exact quote from the slide and its page, which opens in the viewer beside it.
- **Practice my mistakes**: a short quiz on just the pages you got wrong.
- **Flashcards**: flip cards, each traced to its page.
- **Your library**: sign in with Google. Your lectures and quiz scores stay in your account.

| Summary with page links | Flashcards, dark mode |
|---|---|
| ![Summary in Thai with page chips, slide viewer beside it](docs/screenshots/summary.png) | ![A flipped flashcard with its source quote and page](docs/screenshots/flashcards-dark.png) |
| **Your lectures** | **Phone** |
| ![Home page in English: upload box and the user's lecture list](docs/screenshots/home-en.png) | <img src="docs/screenshots/mobile.png" alt="The quiz on a 390px-wide phone screen" width="260"> |

## Engineering highlights
- **Answers are checked, not trusted.** The model must return a page number and a verbatim quote for
  every question and card. The app looks for that quote on that page (whitespace-insensitive, since
  Thai has no spaces, plus a fuzzy match), shows verified items first and swaps unverified ones for
  spare questions.
- **Slide reading that degrades gracefully.** PDFs are split into 8-page chunks and transcribed in
  parallel. A failed chunk falls back to the PDF's text layer, and such a lecture is read again on its
  next upload. Results are cached by the PDF's SHA-256, so the same slides are only read once, even
  when different users upload them.
- **Types from end to end.** Pydantic models define every response. The React app's TypeScript types
  are generated from FastAPI's OpenAPI schema, and CI fails if they drift.
- **Google sign-in without an auth library.** The OAuth authorization-code flow uses Python's standard
  library: a single-use `state` cookie, return paths limited to this site, sessions stored as hashes
  of random tokens, HttpOnly SameSite cookies.
- **Usage limits that hold.** Each user gets 10 new lectures a day, 2 summaries, and one quiz,
  practice set and deck per lecture and language. A slot is claimed in a single SQL statement before
  the model call, so a double click can't take two, and given back if the call fails. Removing and
  re-adding a lecture doesn't reset anything. Generated quizzes and decks are saved, so a reload
  never loses one.
- **Tested before every deploy.** 31 API tests run the real app against a fake Google and a stubbed
  model, so they need no keys and cost nothing. GitHub Actions runs them with the frontend build on
  every pull request, and a merge to `main` deploys to Fly.io only after they pass.

## How it works
```
PDF ──split into 8-page chunks──► Files API ──► Muse Spark transcribes pages (parallel)
                                                   │ (fallback: PDF text layer if a chunk fails)
                                                   ▼
                                     page-by-page text, cached by sha256
                                                   │
                ┌──────────────────────────────────┼──────────────────────────────┐
                ▼                                  ▼                              ▼
       bilingual summary                quiz (+ spare questions)            flashcards
                                                   │
                       evidence check: is the quoted text really on source_page?
                       (whitespace-insensitive for Thai + fuzzy match) → verified ✓
                       verified items shown first; unverified ones replaced by spares
```
- **Responses API** in JSON mode; every reply is validated with **Pydantic** and checked for
  impossible page numbers. Invalid replies go back to the model with the error (up to 3 tries).
- **Grounding by design**: the model must cite `source_page` + a verbatim `evidence` quote; the app
  verifies it instead of trusting it.

## Tech stack
- **Backend:** Python 3.12, FastAPI, Pydantic, SQLite, pypdf, Muse Spark 1.3 on the Meta Model API
  (Responses and Files APIs)
- **Frontend:** React 19, TypeScript, Vite, TanStack Query, React Router, Tailwind CSS, shadcn/ui
- **Infrastructure:** Docker (multi-stage: Node builds the UI, Python serves it), Fly.io with a
  persistent volume, GitHub Actions

## Run it locally
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add MODEL_API_KEY (Meta Model API dashboard → API keys)
uvicorn app.main:app --reload --port 8000     # API
cd web && npm install && npm run dev          # UI: http://localhost:5173 (proxies /api to :8000)
```

## Tests
```bash
python -m unittest discover -s tests   # API: sign-in, per-user access, upload limit, attempts
```
They run the real app with a fake Google and pre-seeded lectures, so they need no keys and make no model calls.
CI runs them, plus the frontend build and `npm run check:api`, before every deploy.

## Frontend (web/, React + shadcn/ui)
In production the Docker image builds `web/` and FastAPI serves it from the same origin.
To serve the built app from FastAPI locally, run `npm run build` in `web/` and open http://localhost:8000.
API types in `web/src/api/schema.d.ts` are generated from FastAPI's OpenAPI schema.
After changing `app/schemas.py` or a route, run `npm run gen:api` in `web/`.
`npm run check:api` fails if the committed types are out of date.

## Deploy (Fly.io)
The app runs as one container with a volume at `/data` for PDFs, lecture caches and the
SQLite database (`app.db`: accounts, sessions, libraries, quiz attempts).
A volume belongs to one machine, so keep the app at one machine.
```bash
fly launch --no-deploy            # first time only; keeps fly.toml
fly volumes create lecture_data --region sin --size 1
fly secrets set MODEL_API_KEY=... GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=...
fly deploy
```
Pushing to `main` tests and then deploys automatically (`.github/workflows/fly-deploy.yml`).

## Accounts
Users sign in with Google (an OAuth client of type "Web application" in Google Cloud Console).
Add one authorized redirect URI per place the app runs:
`https://<app>.fly.dev/api/auth/google/callback`, `http://localhost:5173/api/auth/google/callback`
(`npm run dev`) and `http://localhost:8000/api/auth/google/callback` (built app).
Every API route except `/api/health` and sign-in returns 401 without a session. Each user sees only
the lectures in their own library; the PDF and its caches are shared by content hash, so the same
PDF uploaded twice is read once. `UPLOADS_PER_DAY` (default 10) limits new lectures per user, and
`SUMMARIES_PER_USER` (default 2) limits how many lectures each user can summarize, in total: the
summary tab shows a button instead of loading by itself, and a summary you made reopens for free.
Each user can make one quiz, one "practice my mistakes" set and one flashcard deck per lecture and
language. They are saved, so they come back after a reload. A failed model call never uses a slot,
and removing a lecture doesn't give slots back.

## API
| Method | Path | |
|---|---|---|
| GET | `/api/auth/google/login?next=/path` | start Google sign-in, come back to `next` |
| POST | `/api/auth/logout` | end the session |
| GET | `/api/me` | the signed-in user (401 if none) |
| GET | `/api/library` | your lectures, newest first |
| DELETE | `/api/library/{id}` | remove a lecture and its quiz history from your library |
| POST | `/api/lectures` | upload PDF → `{id, filename, num_pages}`, adds it to your library |
| POST | `/api/lectures/{id}/summary` | make the bilingual summary (uses a slot; 429 when none left) |
| GET | `/api/lectures/{id}/summary` | a summary you made (409 before that) |
| POST | `/api/lectures/{id}/quiz` | `{lang: "th"\|"en", n, difficulty, focus_pages}`; once per language, once more with `focus_pages` (429 after) |
| POST | `/api/lectures/{id}/flashcards` | `{lang, n}`; once per language (429 after) |
| GET | `/api/lectures/{id}/generated?lang=` | the quiz, practice set and deck you made: `{quiz, practice, cards}` |
| GET | `/api/lectures/{id}/pdf` | original slides |
| GET/POST | `/api/lectures/{id}/attempts` | your quiz scores for a lecture |
