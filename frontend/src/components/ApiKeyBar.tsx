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
      <div>
        <h1>WeChat Publisher Console</h1>
        <p>Research, draft, review, and publish from one controlled workflow.</p>
      </div>
      <div className="topbar-actions" aria-label="API connection controls">
        <label className="field compact">
          <span>
            <KeyRound aria-hidden="true" size={16} />
            API Key
          </span>
          <input
            aria-label="API key"
            type="password"
            value={apiKey}
            onChange={(event) => onApiKeyChange(event.target.value)}
            placeholder="X-API-Key"
          />
        </label>
        <button
          type="button"
          className="icon-button"
          onClick={onRefresh}
          aria-label="Refresh jobs"
          title="Refresh jobs"
          disabled={isRefreshing}
        >
          <RefreshCcw aria-hidden="true" size={18} />
        </button>
      </div>
    </header>
  )
}
