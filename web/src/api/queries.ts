import { useQuery } from '@tanstack/react-query'
import { api } from './client'

// The signed-in user. A 401 from any request refetches this (see main.tsx), which shows the sign-in page.
export const meKey = ['me'] as const

export function useMe() {
  // retryOnMount: false, or every component that mounts useMe on the sign-in page would refetch the 401,
  // flip the query back to pending, unmount the page, and loop.
  return useQuery({ queryKey: meKey, queryFn: api.me, staleTime: Infinity, retry: false, retryOnMount: false })
}

// Lecture content never changes for a given id (it is the PDF's hash), so cached data never goes stale.
export const lectureKey = (id: string) => ['lecture', id] as const

export function useLecture(id: string) {
  return useQuery({ queryKey: lectureKey(id), queryFn: () => api.lecture(id), staleTime: Infinity, retry: false })
}

// Only fetched once the user has made the summary (LectureInfo.has_summary); making one uses a slot.
export const summaryKey = (id: string) => ['summary', id] as const

export function useSummary(id: string, enabled: boolean) {
  return useQuery({ queryKey: summaryKey(id), queryFn: () => api.summary(id), staleTime: Infinity, retry: false, enabled })
}

// The quiz, practice set and deck this user made for a lecture in one language (each can be made once).
// Making one writes the result into this cache, so it never needs refetching.
export const generatedKey = (id: string, lang: 'th' | 'en') => ['generated', id, lang] as const

export function useGenerated(id: string, lang: 'th' | 'en') {
  return useQuery({ queryKey: generatedKey(id, lang), queryFn: () => api.generated(id, lang), staleTime: Infinity })
}

// Change when the user uploads or removes a lecture: those mutations invalidate this key.
export const libraryKey = ['library'] as const

export function useLibrary() {
  return useQuery({ queryKey: libraryKey, queryFn: api.library })
}

// Change when a quiz is finished: QuizView saves the attempt and invalidates this key.
export const attemptsKey = (id: string) => ['attempts', id] as const

export function useAttempts(id: string) {
  return useQuery({ queryKey: attemptsKey(id), queryFn: () => api.attempts(id) })
}
