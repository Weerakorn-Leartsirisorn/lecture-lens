"""Shapes of everything the model returns. Pydantic validates each reply;
an invalid reply is sent back to the model with the error (see llm.ask_json)."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Lang = Literal["th", "en"]


class Page(BaseModel):
    page: int
    text: str


class Lecture(BaseModel):
    id: str
    filename: str
    num_pages: int
    pages: list[Page]
    source: dict[str, str] = {}  # page -> "model" | "pdf_text" (how its text was obtained)

    @property
    def fallback_pages(self) -> list[int]:
        """Pages the model failed to read, filled from the PDF text layer instead."""
        return sorted(int(p) for p, s in self.source.items() if s != "model")


# ---------- summary (always bilingual) ----------


class KeyTerm(BaseModel):
    term: str  # keep the original technical term (usually English)
    meaning_th: str
    meaning_en: str
    page: int


class SummarySection(BaseModel):
    title_th: str
    title_en: str
    points_th: list[str]
    points_en: list[str]
    pages: list[int] = Field(min_length=1)


class Summary(BaseModel):
    overview_th: str
    overview_en: str
    sections: list[SummarySection] = Field(min_length=1)
    key_terms: list[KeyTerm] = []


# ---------- quiz / flashcards (one language per request) ----------


class QuizQuestion(BaseModel):
    question: str
    choices: list[str] = Field(min_length=4, max_length=4)
    answer_index: int = Field(ge=0, le=3)
    explanation: str
    source_page: int
    evidence: str  # short verbatim quote from source_page that supports the answer
    verified: bool = False  # set by us, not the model: evidence really appears on that page

    @field_validator("choices")
    @classmethod
    def distinct_choices(cls, v: list[str]) -> list[str]:
        if len({c.strip().lower() for c in v}) != 4:
            raise ValueError("the 4 choices must be different")
        return v


class Quiz(BaseModel):
    questions: list[QuizQuestion] = Field(min_length=1)


class Flashcard(BaseModel):
    front: str
    back: str
    source_page: int
    evidence: str
    verified: bool = False


class Flashcards(BaseModel):
    cards: list[Flashcard] = Field(min_length=1)


# ---------- request bodies ----------


class QuizRequest(BaseModel):
    lang: Lang = "th"
    n: int = Field(default=10, ge=1, le=30)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    focus_pages: list[int] = []  # "practice my mistakes": only ask about these pages


class FlashcardRequest(BaseModel):
    lang: Lang = "th"
    n: int = Field(default=15, ge=1, le=40)


# ---------- API responses (the React app's types are generated from these) ----------


class Health(BaseModel):
    ok: bool
    model: str
    api_key_configured: bool


class LectureInfo(BaseModel):
    id: str
    filename: str
    num_pages: int
    fallback_pages: list[int]
    has_summary: bool  # this user made its summary (reading it again is free)


class User(BaseModel):
    id: int
    email: str
    name: str
    picture: str  # avatar URL, may be empty


class Me(User):
    summaries_left: int


class LibraryItem(BaseModel):
    id: str
    filename: str
    num_pages: int
    added_at: int  # unix seconds


class AttemptCreate(BaseModel):
    lang: Lang
    correct: int = Field(ge=0)
    total: int = Field(ge=1, le=100)
    wrong_pages: list[int] = Field(default=[], max_length=200)

    @model_validator(mode="after")
    def correct_at_most_total(self):
        if self.correct > self.total:
            raise ValueError("correct cannot exceed total")
        return self


class Attempt(AttemptCreate):
    created_at: int  # unix seconds


class Stats(BaseModel):
    total: int
    verified: int


class QuizResponse(Quiz):
    stats: Stats


class FlashcardsResponse(Flashcards):
    stats: Stats


class Generated(BaseModel):
    """What this user made for one lecture in one language. Each can be made once."""
    quiz: QuizResponse | None
    practice: QuizResponse | None  # the "practice my mistakes" set
    cards: FlashcardsResponse | None
