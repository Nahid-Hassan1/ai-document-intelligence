# Web app (Next.js)

Part of the [AI Document Intelligence System](../README.md). Pages: Documents (upload and live
progress), document detail (review, correct, approve), Search, Cross-verify.

The browser never talks to the API directly: `src/app/api/backend/[...path]/route.ts` forwards
requests to the FastAPI service and adds the API key on the server.

```bash
npm install
BACKEND_URL=http://localhost:8000 API_KEY=your-api-key npm run dev   # http://localhost:3000
```

In Docker Compose this is the `web` service.
