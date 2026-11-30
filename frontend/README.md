# RootTrace frontend

React + Vite + TypeScript UI for RootTrace. Read [UI_RULES.md](UI_RULES.md) first.

```bash
nvm use            # Node 20 (.nvmrc)
npm install
npm run dev        # http://localhost:5173, /api proxied to http://localhost:8000
npm run typecheck && npm run lint && npm run build
```

Config: copy `.env.example` to `.env.local` if you need to change the API URL or turn mocks off.
