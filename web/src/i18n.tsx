import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

export type Lang = 'th' | 'en'

// Strings carried over from static/index.html. "\n" is a line break; U+2060 (word joiner)
// keeps "แฟลชการ์ด" and "ควิซ" on one line (the browser's Thai dictionary doesn't know them).
const T = {
  th: {
    overview: 'ภาพรวม', terms: 'คำสำคัญ', makeQuiz: 'สร้างควิซ', numQ: 'จำนวนข้อ', diffQ: 'ความยาก',
    diff_easy: 'ง่าย', diff_medium: 'กลาง', diff_hard: 'ยาก', makeCards: 'สร้างแฟลชการ์ด',
    loadingSum: 'กำลังสรุปเนื้อหา…', loadingQuiz: 'กำลังออกข้อสอบ…', loadingCards: 'กำลังทำแฟลชการ์ด…',
    verified: '✓ ตรวจกับสไลด์แล้ว', unverified: 'ยังไม่ยืนยัน', score: 'คะแนน', retry: 'ฝึกเฉพาะเรื่องที่ตอบผิด',
    flipHint: 'คลิกการ์ดเพื่อพลิก', evidence: 'จากสไลด์', why: 'เหตุผล', hideViewer: 'ซ่อน', showViewer: 'แสดง',
    uploadTitle: 'เปลี่ยนสไลด์เลกเชอร์\nเป็นสรุป ควิซ และแฟลช⁠การ์ด',
    uploadSub: 'สรุปได้ทั้งภาษาไทยและอังกฤษ ทุกคำถามและแฟลชการ์ดอ้างเลขหน้าในสไลด์\nกดเลขหน้าเพื่อเปิดสไลด์หน้านั้น',
    pickFile: 'อัปโหลดสไลด์ (PDF)', dragHint: 'หรือลากไฟล์มาวางตรงนี้ · รองรับสไลด์ไทย อังกฤษ และไทยปนอังกฤษ',
    newUpload: 'อัปโหลดใหม่', tabSummary: 'สรุป', tabQuiz: 'ควิซ', tabCards: 'แฟลชการ์ด',
    viewerHint: 'สไลด์ · คลิกเลขหน้า (p.) เพื่อเปิดหน้านั้น',
    reading: 'กำลังอ่านสไลด์ทุกหน้า… (ประมาณ 30–90 วินาที)', uploadFail: 'อัปโหลดไม่สำเร็จ',
    notFound: 'ไม่พบเลกเชอร์นี้ กรุณาอัปโหลดใหม่', prev: '← ก่อนหน้า', next: 'ถัดไป →',
    signIn: 'เข้าสู่ระบบด้วย Google', signInSub: 'เข้าสู่ระบบเพื่อเก็บเลกเชอร์และผลค⁠วิ⁠ซของคุณไว้ในบัญชี',
    signInFailed: 'เข้าสู่ระบบไม่สำเร็จ ลองอีกครั้ง', signOut: 'ออกจากระบบ',
    myLectures: 'เลกเชอร์ของฉัน', noLectures: 'ยังไม่มีเลกเชอร์ อัปโหลดสไลด์ไฟล์แรกได้เลย', pages: 'หน้า',
    remove: 'ลบ', removeConfirm: 'ลบเลกเชอร์นี้และประวัติควิซออกจากรายการของคุณ?',
    history: 'ประวัติควิซ', wrongOn: 'ตอบผิดหน้า', allCorrect: 'ถูกทุกข้อ', practiceThese: 'ฝึกหน้าเหล่านี้',
    saveFail: 'บันทึกคะแนนไม่สำเร็จ',
    summarize: 'สรุปเลกเชอร์นี้', summariesLeft: 'เหลือสิทธิ์สรุป',
    summaryIntro: 'บัญชีหนึ่งสรุปได้ 2 เลกเชอร์ เลกเชอร์ที่สรุปแล้วเปิดดูซ้ำได้ตลอด',
    quizOnce: 'สร้างค⁠วิ⁠ซได้ 1 ชุดต่อภาษา และชุดฝึกเรื่องที่ตอบผิดอีก 1 ชุด',
    cardsOnce: 'สร้างแฟลช⁠การ์ดได้ 1 ชุดต่อภาษา',
    startOver: 'เริ่มทำใหม่', openPractice: 'เปิดชุดฝึกเรื่องที่ตอบผิด', backToQuiz: 'กลับไปค⁠วิ⁠ซหลัก',
    practiceSet: 'ชุดฝึกเรื่องที่ตอบผิด',
    summaryLimit: 'บัญชีของคุณใช้สิทธิ์สรุปครบแล้ว เลกเชอร์นี้ยังทำค⁠วิ⁠ซและแฟลชการ์ดได้ตามปกติ',
  },
  en: {
    overview: 'Overview', terms: 'Key terms', makeQuiz: 'Generate quiz', numQ: 'Questions', diffQ: 'Difficulty',
    diff_easy: 'Easy', diff_medium: 'Medium', diff_hard: 'Hard', makeCards: 'Generate flashcards',
    loadingSum: 'Summarizing…', loadingQuiz: 'Writing questions…', loadingCards: 'Making flashcards…',
    verified: '✓ checked against slides', unverified: 'unverified', score: 'Score', retry: 'Practice my mistakes',
    flipHint: 'Click a card to flip', evidence: 'From the slides', why: 'Why', hideViewer: 'Hide', showViewer: 'Show',
    uploadTitle: 'Turn lecture slides into\na summary, quiz and flashcards',
    uploadSub: 'Summaries in Thai and English. Every question and flashcard cites a slide page.\nClick the page number to open that slide.',
    pickFile: 'Upload slides (PDF)', dragHint: 'or drop a PDF here · Thai, English and mixed-language slides work',
    newUpload: 'New upload', tabSummary: 'Summary', tabQuiz: 'Quiz', tabCards: 'Flashcards',
    viewerHint: 'Slides · click a page number (p.) to open it',
    reading: 'Reading every slide… (about 30–90 seconds)', uploadFail: 'Upload failed',
    notFound: 'Lecture not found. Please upload it again.', prev: '← Previous', next: 'Next →',
    signIn: 'Sign in with Google', signInSub: 'Sign in to keep your lectures and quiz scores in your account.',
    signInFailed: 'Sign-in failed. Please try again.', signOut: 'Sign out',
    myLectures: 'My lectures', noLectures: 'No lectures yet. Upload your first slides above.', pages: 'pages',
    remove: 'Remove', removeConfirm: 'Remove this lecture and its quiz history from your list?',
    history: 'Quiz history', wrongOn: 'Wrong on', allCorrect: 'All correct', practiceThese: 'Practice these pages',
    saveFail: "Couldn't save your score",
    summarize: 'Summarize this lecture', summariesLeft: 'Summaries left',
    summaryIntro: 'Each account can summarize 2 lectures. A lecture you summarized stays open to reread.',
    quizOnce: 'One quiz per language, plus one set to practice your mistakes.',
    cardsOnce: 'One flashcard deck per language.',
    startOver: 'Start over', openPractice: 'Open my mistakes set', backToQuiz: 'Back to the full quiz',
    practiceSet: 'Mistakes practice set',
    summaryLimit: "You've used all the summaries on your account. The quiz and flashcards still work for this lecture.",
  },
} satisfies Record<Lang, Record<string, string>>

export type TextKey = keyof typeof T.th

type LangState = { lang: Lang; setLang: (l: Lang) => void; t: (k: TextKey) => string }
/** Dates in the reader's language (Thai uses the Buddhist calendar, as Thai students expect). */
export const formatDate = (unixSeconds: number, lang: Lang) =>
  new Intl.DateTimeFormat(lang === 'th' ? 'th-TH' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short' }).format(
    unixSeconds * 1000,
  )

const LangContext = createContext<LangState | null>(null)
const STORAGE_KEY = 'll_lang'

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem(STORAGE_KEY) === 'en' ? 'en' : 'th'))
  useEffect(() => {
    document.documentElement.lang = lang
    localStorage.setItem(STORAGE_KEY, lang)
  }, [lang])
  return <LangContext value={{ lang, setLang, t: (k) => T[lang][k] }}>{children}</LangContext>
}

export function useLang(): LangState {
  const ctx = useContext(LangContext)
  if (!ctx) throw new Error('useLang must be used inside <LangProvider>')
  return ctx
}
