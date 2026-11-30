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

export function useSummary(id: string) {
  return useQuery({ queryKey: ['summary', id], queryFn: () => api.summary(id), staleTime: Infinity, retry: false })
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
