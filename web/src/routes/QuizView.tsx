import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type AttemptCreate, type Generated, type QuizRequest, type QuizResponse } from '@/api/client'
import { attemptsKey, generatedKey, useAttempts, useGenerated } from '@/api/queries'
import { EvidenceQuote } from '@/components/evidence'
import { ErrorCard, LoadingCard } from '@/components/status'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Segmented } from '@/components/segmented'
import { PageChip } from '@/components/viewer'
import { formatDate, useLang, type Lang } from '@/i18n'
import { cn } from '@/lib/utils'

type Options = Pick<QuizRequest, 'n' | 'difficulty'>
type Kind = 'quiz' | 'practice'
type Answers = Record<number, number>

const DEFAULT_OPTIONS: Options = { n: 10, difficulty: 'medium' }
const MISTAKES_N = 5 // size of the "practice my mistakes" set

/** Score, progress and the pages of wrong answers (derived, never stored). */
export function scoreOf(quiz: QuizResponse, answers: Answers) {
  const answered = Object.keys(answers).length
  const total = quiz.questions.length
  const correct = quiz.questions.filter((q, i) => answers[i] === q.answer_index).length
  const wrongPages = [
    ...new Set(quiz.questions.filter((q, i) => i in answers && answers[i] !== q.answer_index).map((q) => q.source_page)),
  ]
  return { answered, total, correct, wrongPages, done: answered === total }
}

/**
 * Each lecture gets one quiz and one mistakes-practice set per language, kept on the server
 * (useGenerated). Answers are local: "Start over" clears them, and finishing a set saves its score.
 */
export function QuizView({ lectureId }: { lectureId: string }) {
  const { lang, t } = useLang()
  const queryClient = useQueryClient()
  const generated = useGenerated(lectureId, lang)
  const [options, setOptions] = useState<Record<Lang, Options>>({ th: DEFAULT_OPTIONS, en: DEFAULT_OPTIONS })
  const [answers, setAnswers] = useState<Record<string, Answers>>({}) // key: `${lang}:${kind}`
  const [showing, setShowing] = useState<Record<Lang, Kind>>({ th: 'quiz', en: 'quiz' })

  const generate = useMutation({
    mutationFn: (req: QuizRequest) => api.quiz(lectureId, req),
    onSuccess: (quiz, req) => {
      const kind: Kind = req.focus_pages?.length ? 'practice' : 'quiz'
      queryClient.setQueryData<Generated>(generatedKey(lectureId, req.lang), (g) => g && { ...g, [kind]: quiz })
      setShowing((s) => ({ ...s, [req.lang]: kind }))
    },
  })
  const save = useMutation({
    mutationFn: (a: AttemptCreate) => api.addAttempt(lectureId, a),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: attemptsKey(lectureId) }),
  })

  const opts = options[lang]
  const makeQuiz = () => generate.mutate({ lang, n: opts.n, difficulty: opts.difficulty, focus_pages: [] })
  const makePractice = (pages: number[]) =>
    generate.mutate({ lang, n: MISTAKES_N, difficulty: opts.difficulty, focus_pages: pages })
  const error = generate.isError && generate.variables?.lang === lang && <ErrorCard error={generate.error} />

  if (generate.isPending && generate.variables?.lang === lang) return <LoadingCard text={t('loadingQuiz')} />
  if (generated.isPending) return <LoadingCard text="…" />
  if (generated.isError) return <ErrorCard error={generated.error} />
  const g = generated.data
  const canPractice = g.practice ? undefined : makePractice

  if (!g.quiz && !g.practice) {
    const setOpt = (patch: Partial<Options>) => setOptions((o) => ({ ...o, [lang]: { ...o[lang], ...patch } }))
    return (
      <div className="flex flex-col gap-3.5">
        {error}
        <Card className="gap-4 px-4 py-4 text-base sm:px-[22px] sm:py-5">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-muted-foreground">{t('numQ')}</span>
            <Segmented
              label={t('numQ')}
              value={String(opts.n)}
              options={[10, 20, 30].map((n) => ({ value: String(n), label: String(n) }))}
              onChange={(v) => setOpt({ n: Number(v) })}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-muted-foreground">{t('diffQ')}</span>
            <Segmented
              label={t('diffQ')}
              value={opts.difficulty}
              options={(['easy', 'medium', 'hard'] as const).map((d) => ({ value: d, label: t(`diff_${d}`) }))}
              onChange={(v) => setOpt({ difficulty: v as Options['difficulty'] })}
            />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button size="lg" className="h-10 px-[18px] text-base font-semibold" onClick={makeQuiz}>
              {t('makeQuiz')}
            </Button>
            <span className="text-sm text-muted-foreground">{t('quizOnce')}</span>
          </div>
        </Card>
        <AttemptHistory lectureId={lectureId} onPractice={canPractice} />
      </div>
    )
  }

  const kind: Kind = (showing[lang] === 'practice' && g.practice) || !g.quiz ? 'practice' : 'quiz'
  const quiz = (kind === 'practice' ? g.practice : g.quiz)!
  const key = `${lang}:${kind}`
  const given = answers[key] ?? {}
  const score = scoreOf(quiz, given)
  const answer = (i: number, choice: number) => {
    const next = { ...given, [i]: choice }
    setAnswers((a) => ({ ...a, [key]: next }))
    // Answers lock once given, so a run completes exactly once: save the score then.
    const s = scoreOf(quiz, next)
    if (s.done) save.mutate({ lang, correct: s.correct, total: s.total, wrong_pages: s.wrongPages })
  }

  return (
    <div className="flex flex-col gap-3.5">
      {error}
      {kind === 'practice' && <div className="font-semibold text-primary">{t('practiceSet')}</div>}
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="text-xl font-bold">
          {t('score')} {score.correct}/{score.total}
        </span>
        <span className="text-muted-foreground">
          {quiz.stats.verified}/{quiz.stats.total} {t('verified')}
        </span>
        {save.isError && <span className="text-sm text-destructive">{t('saveFail')}</span>}
        <span className="flex-1" />
        {kind === 'quiz' && g.practice && (
          <Button className="h-10 px-[18px] text-base font-semibold" onClick={() => setShowing((s) => ({ ...s, [lang]: 'practice' }))}>
            {t('openPractice')}
          </Button>
        )}
        {kind === 'quiz' && !g.practice && score.done && score.wrongPages.length > 0 && (
          <Button className="h-10 px-[18px] text-base font-semibold" onClick={() => makePractice(score.wrongPages)}>
            {t('retry')}
          </Button>
        )}
        {kind === 'practice' && g.quiz && (
          <Button variant="outline" className="h-10 px-[18px] text-base font-semibold" onClick={() => setShowing((s) => ({ ...s, [lang]: 'quiz' }))}>
            {t('backToQuiz')}
          </Button>
        )}
        <Button
          variant="outline"
          className="h-10 px-[18px] text-base font-semibold"
          disabled={score.answered === 0}
          onClick={() => setAnswers((a) => ({ ...a, [key]: {} }))}
        >
          {t('startOver')}
        </Button>
      </div>
      {quiz.questions.map((q, i) => {
        const picked = given[i]
        const locked = picked !== undefined
        return (
          <Card key={`${key}:${i}`} className="gap-0 px-4 py-4 text-base sm:px-[22px] sm:py-5">
            <div className="mb-1.5 font-semibold">
              {i + 1}. {q.question}
            </div>
            <div className="mt-2.5 grid gap-2">
              {q.choices.map((c, j) => (
                <button
                  key={j}
                  type="button"
                  disabled={locked}
                  onClick={() => answer(i, j)}
                  className={cn(
                    'rounded-[10px] border bg-background px-3.5 py-2.5 text-left',
                    !locked && 'hover:border-foreground',
                    locked && j === q.answer_index && 'border-ok bg-ok-bg',
                    locked && j === picked && j !== q.answer_index && 'border-destructive bg-bad-bg',
                  )}
                >
                  {'ABCD'[j]}. {c}
                </button>
              ))}
            </div>
            {locked && (
              <div className="mt-3 border-t pt-3 text-[15px]">
                <b>{t('why')}:</b> {q.explanation}
                <EvidenceQuote page={q.source_page} evidence={q.evidence} verified={q.verified} label={t('evidence')} />
              </div>
            )}
          </Card>
        )
      })}
      <AttemptHistory lectureId={lectureId} onPractice={canPractice} />
    </div>
  )
}

/** Past scores on this lecture, newest first. Wrong pages open in the viewer, and start the practice set
 * while it hasn't been made (onPractice). */
function AttemptHistory({ lectureId, onPractice }: { lectureId: string; onPractice?: (pages: number[]) => void }) {
  const { lang, t } = useLang()
  const attempts = useAttempts(lectureId)
  if (!attempts.data?.length) return null
  return (
    <Card className="gap-0 px-4 py-4 text-base sm:px-[22px] sm:py-5">
      <h3 className="mb-2 font-bold">{t('history')}</h3>
      <ul className="divide-y">
        {attempts.data.map((a) => (
          <li key={`${a.created_at}-${a.lang}-${a.correct}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
            <span className="font-semibold tabular-nums">
              {a.correct}/{a.total}
            </span>
            <span className="rounded-md bg-secondary px-1.5 text-xs uppercase text-muted-foreground">{a.lang}</span>
            <span className="text-sm text-muted-foreground">{formatDate(a.created_at, lang)}</span>
            <span className="basis-full text-sm text-muted-foreground">
              {a.wrong_pages.length ? (
                <>
                  <span className="mr-1">{t('wrongOn')}</span>
                  {a.wrong_pages.map((p) => (
                    <PageChip key={p} page={p} />
                  ))}
                  {onPractice && (
                    <Button variant="link" className="h-auto p-0 text-sm" onClick={() => onPractice(a.wrong_pages)}>
                      {t('practiceThese')}
                    </Button>
                  )}
                </>
              ) : (
                t('allCorrect')
              )}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  )
}
