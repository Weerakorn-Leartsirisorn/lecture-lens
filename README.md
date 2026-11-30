# Lecture Lens

I built Lecture Lens to help me study from lecture slides. You upload the slides as a PDF and it
makes a summary in Thai and English, a practice quiz and flashcards. Every question and flashcard
shows which slide it came from, and the app checks that the quote really is on that slide before it
marks it as verified.

**Try it:** https://lecture-lens.fly.dev (sign in with Google)

![Quiz: a wrong answer, the right one, the explanation, and the verified quote from slide 4, which the viewer on the right has opened](docs/screenshots/quiz.png)

## Why I made it
Most of my lectures mix Thai and English, and the slides are packed. When I tried AI summarizers on
them, they sometimes made things up, and they translated technical terms into Thai words that nobody
uses in class. I also couldn't tell whether a question the AI wrote was actually in my slides, which
matters a lot when you are studying for an exam.

So I wanted every answer to point back to a slide, and I wanted the app to check that, not just trust
the AI.

## How I built it

### At the hackathon (November 4 to 5, 2026)
I built the first version during the Meta Global AI Developer Hackathon 2026 using Muse Code. The app
itself uses Muse Spark on the Meta Model API to read the slides and write the summary, quiz and
flashcards. By the end of the hackathon it could:
- read a PDF page by page, including tables and text inside diagrams
- write the summary in Thai and English
- make a quiz and flashcards where every item quotes a slide, and check those quotes
- let you choose the number of questions and the difficulty, and practice the pages you got wrong
- run as one HTML page with a Thai/English toggle that also worked on phones

### After the hackathon
I wanted it to be a real app that people could use, not only a demo. I kept going with my own ideas,
and used Claude Code as my coding assistant to help write and test them:
- **Put it online** on Fly.io, with every merge to `main` deploying automatically
- **Rebuilt the frontend** in React, TypeScript and shadcn/ui, in small steps so the site kept
  working the whole time
- **Added Google sign-in**, so everyone has their own list of lectures and quiz history
- **Added usage limits**, because every summary and quiz costs API credit
- **Added tests and CI**, so a broken change can't reach the live site

For each change I decided what it should do, checked the plan and the result, and merged it as its
own pull request (#1 to #14 in this repo).

## What it does
- **Reads every slide**, including tables, formulas and text inside diagrams.
- **Summary in Thai and English**, in the same order as the lecture, with a list of key terms.
  Technical terms stay in English, the way lecturers use them.
- **Quiz** with easy, medium and hard levels. After you answer, it shows why, the exact quote from the
  slide, and the page, which opens in the slide viewer next to it.
- **Practice my mistakes** makes a short quiz on only the pages you got wrong.
- **Flashcards** you can flip, each with its page.
- **My lectures**: sign in with Google and your lectures and quiz scores are saved to your account.

| Summary with page links | Flashcards in dark mode |
|---|---|
| ![Summary in Thai with page chips, slide viewer beside it](docs/screenshots/summary.png) | ![A flipped flashcard with its source quote and page](docs/screenshots/flashcards-dark.png) |
| **My lectures** | **On a phone** |
| ![Home page in English: upload box and the user's lecture list](docs/screenshots/home-en.png) | <img src="docs/screenshots/mobile.png" alt="The quiz on a 390px-wide phone screen" width="260"> |

## What I learned
- **Checking the AI's answers.** For every question and flashcard, the model has to give a page number
  and an exact quote. The app then looks for that quote on that page. Thai doesn't put spaces between
  words, so I compare the text without spaces and allow a small fuzzy difference. Verified questions
  come first, and unverified ones get replaced by spare questions.
- **Reading slides without failing.** The app splits a PDF into 8-page parts and reads them at the
  same time. If one part fails, it uses the PDF's own text for those pages, and it tries the model
  again the next time that PDF is uploaded. Each PDF is saved by its SHA-256 hash, so the same slides
  are only read once, even if different people upload them.
- **Moving from one HTML file to React.** The hackathon version was a single HTML file with plain
  JavaScript. Moving it to React one step at a time, with the site working after every step, taught
  me to plan a big change as small ones. The TypeScript types are generated from the backend's API
  schema, so if the two stop matching, the build fails.
- **Google sign-in.** The OAuth flow uses Python's standard library instead of an auth library, so
  I had to understand each part: a one-time `state` value to stop fake sign-ins, redirects only
  inside the site, and session tokens stored as hashes.
- **Not running out of API credit.** Every summary and quiz costs a model call, so each user gets
  10 new lectures a day, 2 summaries, and one quiz, one practice set and one flashcard deck per
  lecture and language. I first had a bug where removing a lecture and adding it again reset the
  limit, so now each limit is counted in a single SQL statement, and removing a lecture doesn't give
  anything back. If the model call fails, the user gets their try back.
- **Testing and deploying.** There are 31 API tests that run the real app with a fake Google login and
  a fake model, so they don't need keys or cost anything. GitHub Actions runs them on every pull
  request, and the app only deploys to Fly.io if they pass.

## What I would do next
- Add browser tests to CI. Right now CI tests the API and builds the frontend, but nothing clicks
  through the UI automatically.
- Move to Postgres and cloud storage if more people use it. It runs on one server with SQLite now.
- Let lecturers share a lecture with their whole class.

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
