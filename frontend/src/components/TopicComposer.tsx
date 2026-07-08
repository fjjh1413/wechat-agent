import { ChevronUp, FilePlus2, Sparkles } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'

import type { AutoDraftInput } from '../api'
import type { ResearchProvider } from '../types'

interface TopicComposerProps {
  isSubmitting: boolean
  onSubmit: (input: AutoDraftInput) => void
}

export function TopicComposer({ isSubmitting, onSubmit }: TopicComposerProps) {
  const [topic, setTopic] = useState('')
  const [model, setModel] = useState('openai/gpt-5-mini')
  const [provider, setProvider] = useState<ResearchProvider>('tavily')
  const [thumbMediaId, setThumbMediaId] = useState('cover-media-id')
  const [author, setAuthor] = useState('')
  const [targetAudience, setTargetAudience] = useState('公众号读者')
  const [styleNotes, setStyleNotes] = useState('信息密度高，判断清晰，引用来源，不夸大。')
  const [researchMaxResults, setResearchMaxResults] = useState(5)

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!topic.trim()) {
      return
    }
    onSubmit({
      topic: topic.trim(),
      model: model.trim() || undefined,
      search_provider: provider,
      thumb_media_id: thumbMediaId.trim() || undefined,
      author: author.trim() || undefined,
      target_audience: targetAudience.trim() || undefined,
      style_notes: styleNotes.trim() || undefined,
      research_max_results: researchMaxResults,
    })
  }

  return (
    <section className="panel composer-panel" aria-labelledby="composer-title">
      <div className="panel-heading">
        <div>
          <h2 id="composer-title">
            <Sparkles aria-hidden="true" size={18} />
            新建选题
          </h2>
          <p>输入主题后自动检索、去重、评分并生成草稿。</p>
        </div>
        <ChevronUp aria-hidden="true" size={18} />
      </div>

      <form className="composer-form" onSubmit={handleSubmit}>
        <label className="field">
          <span>选题</span>
          <textarea
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            placeholder="例如：AI Agent 如何改变公众号内容生产"
            rows={3}
            required
          />
        </label>

        <div className="form-grid">
          <label className="field">
            <span>模型</span>
            <input value={model} onChange={(event) => setModel(event.target.value)} />
          </label>
          <label className="field">
            <span>搜索源</span>
            <select
              value={provider}
              onChange={(event) => setProvider(event.target.value as ResearchProvider)}
            >
              <option value="tavily">Tavily</option>
              <option value="firecrawl">Firecrawl</option>
              <option value="exa">Exa</option>
            </select>
          </label>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>封面 media_id</span>
            <input
              value={thumbMediaId}
              onChange={(event) => setThumbMediaId(event.target.value)}
            />
          </label>
          <label className="field">
            <span>来源数量</span>
            <input
              type="number"
              min={1}
              max={20}
              value={researchMaxResults}
              onChange={(event) => setResearchMaxResults(Number(event.target.value))}
            />
          </label>
        </div>

        <label className="field">
          <span>作者</span>
          <input value={author} onChange={(event) => setAuthor(event.target.value)} />
        </label>

        <label className="field">
          <span>目标读者</span>
          <input
            value={targetAudience}
            onChange={(event) => setTargetAudience(event.target.value)}
          />
        </label>

        <label className="field">
          <span>写作要求</span>
          <textarea
            value={styleNotes}
            onChange={(event) => setStyleNotes(event.target.value)}
            rows={3}
          />
        </label>

        <button type="submit" className="primary-button" disabled={isSubmitting}>
          <FilePlus2 aria-hidden="true" size={17} />
          {isSubmitting ? '生成中' : '生成草稿'}
        </button>
      </form>
    </section>
  )
}
