import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api } from '@/api/client'
import { attemptsKey, lectureKey, libraryKey, useLibrary } from '@/api/queries'
import { ErrorCard } from '@/components/status'
import { Button } from '@/components/ui/button'
import { formatDate, useLang } from '@/i18n'

/** The signed-in user's lectures, newest first, under the upload box. */
export function LibraryList() {
  const { lang, t } = useLang()
  const queryClient = useQueryClient()
  const library = useLibrary()
  const remove = useMutation({
    mutationFn: api.removeFromLibrary,
    onSuccess: (_, id) => {
      queryClient.removeQueries({ queryKey: lectureKey(id) })
      queryClient.removeQueries({ queryKey: attemptsKey(id) })
      return queryClient.invalidateQueries({ queryKey: libraryKey })
    },
  })

  if (library.isPending) return null
  return (
    <section aria-labelledby="my-lectures" className="mx-auto mb-10 max-w-[640px]">
      <h2 id="my-lectures" className="mb-3 text-lg font-bold">
        {t('myLectures')}
      </h2>
      {library.isError && <ErrorCard error={library.error} />}
      {remove.isError && <ErrorCard error={remove.error} />}
      {library.data?.length === 0 && <p className="text-muted-foreground">{t('noLectures')}</p>}
      <ul className="flex flex-col gap-2">
        {library.data?.map((item) => (
          <li key={item.id} className="flex items-center gap-2 rounded-[12px] border bg-card py-1.5 pr-1.5 pl-4 shadow-xs">
            <Link to={`/lecture/${item.id}`} className="min-w-0 flex-1 py-1.5 hover:text-primary">
              <div className="truncate font-semibold">{item.filename}</div>
              <div className="text-sm text-muted-foreground">
                {item.num_pages} {t('pages')} · {formatDate(item.added_at, lang)}
              </div>
            </Link>
            <Button
              variant="ghost"
              className="text-muted-foreground hover:text-destructive"
              disabled={remove.isPending && remove.variables === item.id}
              aria-label={`${t('remove')} ${item.filename}`}
              onClick={() => window.confirm(`${t('removeConfirm')}\n\n${item.filename}`) && remove.mutate(item.id)}
            >
              {t('remove')}
            </Button>
          </li>
        ))}
      </ul>
    </section>
  )
}
