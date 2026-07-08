# WeChat Publisher Console

React + TypeScript console for the WeChat Publisher Agent workflow.

## Development

```powershell
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. The dev server proxies `/api` to
`http://127.0.0.1:8000`.

## Checks

```powershell
npm run lint
npm run test
npm run build
```

The console stores the entered API key in `sessionStorage` and sends it as `X-API-Key`.
