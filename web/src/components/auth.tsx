import type { ReactNode } from 'react'
import { useLocation, useSearchParams } from 'react-router'
import { ApiError, api, signInUrl, type User } from '@/api/client'
import { useMe } from '@/api/queries'
import { AppHeader } from '@/components/AppHeader'
import { ErrorCard, LoadingCard } from '@/components/status'
import { Button } from '@/components/ui/button'
import { useLang } from '@/i18n'
import { lastLecture } from '@/lib/lastLecture'

/** Renders the app for a signed-in user, the sign-in page otherwise. */
export function RequireUser({ children }: { children: ReactNode }) {
  const me = useMe()
  if (me.isPending) {
    return (
      <main className="mx-auto max-w-[640px] p-3.5 sm:p-6">
        <LoadingCard text="…" />
      </main>
    )
  }
  if (me.error instanceof ApiError && me.error.status === 401) return <SignInPage />
  if (me.isError) {
    return (
      <main className="mx-auto max-w-[640px] p-3.5 sm:p-6">
        <ErrorCard error={me.error} />
      </main>
    )
  }
  return children
}

function SignInPage() {
  const { t } = useLang()
  const { pathname, search } = useLocation()
  const [params] = useSearchParams()
  const returnTo = pathname === '/' ? '/' : pathname + search
  return (
    <>
      <AppHeader />
      <main className="mx-auto max-w-[1400px] p-3.5 sm:p-6">
        <div className="mx-auto my-[4vh] max-w-[640px] rounded-[20px] border bg-card px-5 py-9 text-center shadow-sm sm:my-[8vh] sm:px-10 sm:py-14">
          <h1 className="mb-4 whitespace-pre-line text-[26px] font-bold leading-normal text-balance sm:text-[32px]">
            {t('uploadTitle')}
          </h1>
          <p className="mx-auto mb-7 max-w-[520px] leading-[1.8] text-pretty text-muted-foreground">{t('signInSub')}</p>
          <Button asChild size="lg" className="h-11 px-5 text-base font-semibold">
            <a href={signInUrl(returnTo)}>{t('signIn')}</a>
          </Button>
          {params.get('signin') === 'failed' && (
            <div role="alert" className="mt-4 text-[15px] text-destructive">
              {t('signInFailed')}
            </div>
          )}
        </div>
      </main>
    </>
  )
}

/** Avatar (or initial) and a sign-out button, for the header. */
export function UserMenu({ user }: { user: User }) {
  const { t } = useLang()
  const signOut = async () => {
    await api.logout()
    lastLecture.clear() // it may belong to this account
    window.location.assign('/') // a full reload drops every cached query and quiz in memory
  }
  return (
    <div className="flex items-center gap-2">
      {user.picture ? (
        <img src={user.picture} alt="" referrerPolicy="no-referrer" className="size-8 rounded-full border" />
      ) : (
        <span aria-hidden className="grid size-8 place-items-center rounded-full bg-secondary text-sm font-semibold">
          {user.name.slice(0, 1).toUpperCase()}
        </span>
      )}
      <span className="sr-only">{user.email}</span>
      <Button variant="ghost" onClick={signOut} title={user.email}>
        {t('signOut')}
      </Button>
    </div>
  )
}
