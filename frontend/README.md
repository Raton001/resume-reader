# ResumeExtractor — frontend

Next.js 16 (App Router with Cache Components) + TypeScript + Tailwind CSS 4 + shadcn/ui.

```bash
npm install
npm run dev      # http://localhost:3000, proxies /api/* to BACKEND_INTERNAL_URL (default http://localhost:8000)
npm run build    # production build (standalone output, used by the Dockerfile)
```

* All data is fetched client-side with TanStack Query from the same-origin `/api` rewrite, so the backend's
  httpOnly session cookie is used automatically and the CSRF token is echoed from the `re_csrf` cookie
  (`src/lib/api.ts`).
* Pages that read URL state (`useSearchParams`, `useParams`) render inside `<Suspense>` as required by Cache Components.
* `src/proxy.ts` redirects signed-out visitors to `/login`; it excludes `/api` so upload bodies stream straight
  to the backend without being buffered.

See the repository root README for the full project documentation.
