# 公众号发布工作台

用于微信公众号自动化 Agent 的 React + TypeScript 控制台，覆盖选题输入、任务状态、草稿编辑、人工审核和发布操作。

## 开发启动

```powershell
npm install
npm run dev
```

打开 `http://127.0.0.1:5173`。开发服务器会把 `/api` 代理到 `http://127.0.0.1:8000`。

## 检查命令

```powershell
npm run lint
npm run test
npm run build
```

控制台会把输入的接口密钥保存在 `sessionStorage`，并通过 `X-API-Key` 请求头发送给后端。
