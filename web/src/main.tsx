import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'
import { ApiError } from './api/client'
import { meKey } from './api/queries'
import { RequireUser } from './components/auth'
import { LangProvider } from './i18n'
import { LecturePage } from './routes/LecturePage'
import { UploadPage } from './routes/UploadPage'
import './index.css'

// A 401 anywhere means the session ended (signed out elsewhere, or expired): recheck who is signed in,
// and RequireUser shows the sign-in page.
// The `me` query's own 401 is the signed-out state itself, so it never triggers a recheck.
const onError = (error: Error) => {
  if (error instanceof ApiError && error.status === 401) void queryClient.invalidateQueries({ queryKey: meKey })
}
const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError: (error, query) => query.queryKey[0] !== meKey[0] && onError(error) }),
  mutationCache: new MutationCache({ onError }),
  defaultOptions: { queries: { refetchOnWindowFocus: false } },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <LangProvider>
        <BrowserRouter>
          <RequireUser>
            <Routes>
              <Route path="/" element={<UploadPage />} />
              <Route path="/lecture/:id" element={<LecturePage />} />
              <Route path="*" element={<UploadPage />} />
            </Routes>
          </RequireUser>
        </BrowserRouter>
      </LangProvider>
    </QueryClientProvider>
  </StrictMode>,
)
