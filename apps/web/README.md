# Recruiter AI web app

Next.js app for recruiters, plus the public job, screening, interview, shortlist and feedback pages.

```bash
npm ci
npm run dev        # http://localhost:3000, proxies /api/* to http://127.0.0.1:8000
npm run typecheck
npm test
npm run build
```

Set `API_INTERNAL_URL` if the API is not on `http://127.0.0.1:8000`. Setup for the whole project:
[`docs/LOCAL_DEVELOPMENT.md`](../../docs/LOCAL_DEVELOPMENT.md).
