import { KeyRound, RefreshCcw } from 'lucide-react'

interface ApiKeyBarProps {
  apiKey: string
  onApiKeyChange: (value: string) => void
  onRefresh: () => void
  isRefreshing: boolean
}

export function ApiKeyBar({
  apiKey,
  onApiKeyChange,
  onRefresh,
  isRefreshing,
}: ApiKeyBarProps) {
  return (
    <header className="topbar">
      <div className="brand-lockup">
        <span className="brand-mark" aria-hidden="true">
          <span>A</span>
        </span>
        <div>
          <span className="eyebrow">自动化公众号 Agent</span>
          <h1>公众号发布工作台</h1>
          <p>检索、写稿、质检、审核、发布集中在一个可追溯流程里。</p>
        </div>
      </div>
      <div className="topbar-actions" aria-label="接口连接控制">
        <label className="field compact">
          <span>
            <KeyRound aria-hidden="true" size={16} />
            接口密钥
          </span>
          <span className="api-key-control">
            <input
              aria-label="接口密钥"
              type="password"
              value={apiKey}
              onChange={(event) => onApiKeyChange(event.target.value)}
              placeholder="输入 X-API-Key"
            />
            <button type="button" onClick={onRefresh} disabled={isRefreshing}>
              检测
            </button>
          </span>
        </label>
        <button
          type="button"
          className="icon-button"
          onClick={onRefresh}
          aria-label="刷新任务列表"
          title="刷新任务列表"
          disabled={isRefreshing}
        >
          <RefreshCcw aria-hidden="true" size={18} />
        </button>
      </div>
    </header>
  )
}
