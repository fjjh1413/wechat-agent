import {
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  LockKeyhole,
  Save,
  Send,
  UploadCloud,
  XCircle,
} from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import type { ArticleUpdateInput } from '../api'
import type { ArticleDetailResponse, Job, WeChatDraftArticle } from '../types'
import { StatusBadge } from './StatusBadge'

interface ArticleWorkspaceProps {
  detail: ArticleDetailResponse | null
  job: Job | null
  isLoading: boolean
  isSaving: boolean
  isReviewing: boolean
  isCreatingDraft: boolean
  isPublishing: boolean
  onSave: (input: ArticleUpdateInput) => void
  onReview: (action: 'approve' | 'reject' | 'lock', reviewer: string, comment?: string) => void
  onCreateWechatDraft: (article: WeChatDraftArticle) => void
  onPublish: (article: WeChatDraftArticle) => void
}

export function ArticleWorkspace({
  detail,
  job,
  isLoading,
  isSaving,
  isReviewing,
  isCreatingDraft,
  isPublishing,
  onSave,
  onReview,
  onCreateWechatDraft,
  onPublish,
}: ArticleWorkspaceProps) {
  const [article, setArticle] = useState<WeChatDraftArticle | null>(null)
  const [reviewer, setReviewer] = useState('editor@example.com')
  const [comment, setComment] = useState('')

  useEffect(() => {
    setArticle(detail?.article ?? null)
  }, [detail?.article])

  const hasArticle = detail !== null && article !== null
  const canLock = detail?.article_status === 'approved'
  const canPublish = detail?.article_status === 'locked' && job?.status === 'approved'
  const sourceCount = detail?.sources.length ?? 0
  const blockingCount =
    detail?.quality_reports.filter((report) => report.severity === 'blocking').length ?? 0
  const previewHtml = useMemo(() => buildPreviewHtml(article?.content ?? ''), [article?.content])

  if (isLoading) {
    return (
      <section className="workspace panel" aria-label="Loading article" aria-busy="true">
        <div className="workspace-skeleton">
          <span />
          <span />
          <span />
        </div>
      </section>
    )
  }

  if (!hasArticle) {
    return (
      <section className="workspace panel empty-workspace">
        <FileCheck2 aria-hidden="true" size={28} />
        <h2>No Article Selected</h2>
        <p>Create a topic draft or select a job with an article.</p>
      </section>
    )
  }

  return (
    <section className="workspace" aria-labelledby="article-title">
      <div className="workspace-header">
        <div>
          <div className="title-line">
            <h2 id="article-title">{article.title || 'Untitled article'}</h2>
            <StatusBadge status={detail.article_status} />
          </div>
          <p>
            {sourceCount} sources · {detail.quality_reports.length} quality checks · hash{' '}
            {detail.content_hash.slice(0, 8)}
          </p>
        </div>
        <div className="workspace-actions">
          <button
            type="button"
            className="secondary-button"
            onClick={() => onCreateWechatDraft(article)}
            disabled={isCreatingDraft}
          >
            <UploadCloud aria-hidden="true" size={17} />
            {isCreatingDraft ? 'Creating' : 'WeChat Draft'}
          </button>
          <button
            type="button"
            className="primary-button"
            onClick={() => onPublish(article)}
            disabled={!canPublish || isPublishing}
          >
            <Send aria-hidden="true" size={17} />
            {isPublishing ? 'Publishing' : 'Publish'}
          </button>
        </div>
      </div>

      <div className="workspace-grid">
        <div className="editor-column panel">
          <div className="section-heading">
            <h3>Edit Draft</h3>
            <button
              type="button"
              className="secondary-button"
              onClick={() =>
                onSave({
                  title: article.title,
                  content: article.content,
                  thumb_media_id: article.thumb_media_id,
                  author: article.author ?? undefined,
                  digest: article.digest ?? undefined,
                  reviewer,
                  comment: comment || 'Edited in console',
                })
              }
              disabled={isSaving}
            >
              <Save aria-hidden="true" size={16} />
              {isSaving ? 'Saving' : 'Save'}
            </button>
          </div>

          <label className="field">
            <span>Title</span>
            <input
              value={article.title}
              onChange={(event) => setArticle({ ...article, title: event.target.value })}
            />
          </label>
          <label className="field">
            <span>Digest</span>
            <input
              value={article.digest ?? ''}
              onChange={(event) => setArticle({ ...article, digest: event.target.value })}
            />
          </label>
          <label className="field">
            <span>Author</span>
            <input
              value={article.author ?? ''}
              onChange={(event) => setArticle({ ...article, author: event.target.value })}
            />
          </label>
          <label className="field">
            <span>Content HTML</span>
            <textarea
              className="content-editor"
              value={article.content}
              onChange={(event) => setArticle({ ...article, content: event.target.value })}
              rows={16}
            />
          </label>
        </div>

        <div className="preview-column panel">
          <div className="section-heading">
            <h3>Preview</h3>
            <span className="quiet-label">Sandboxed</span>
          </div>
          <iframe title="Article preview" sandbox="" srcDoc={previewHtml} />
        </div>
      </div>

      <div className="lower-grid">
        <section className="panel" aria-labelledby="review-title">
          <div className="section-heading">
            <h3 id="review-title">Review</h3>
            <span className={blockingCount > 0 ? 'risk-count blocking' : 'risk-count'}>
              {blockingCount} blocking
            </span>
          </div>
          <label className="field">
            <span>Reviewer</span>
            <input value={reviewer} onChange={(event) => setReviewer(event.target.value)} />
          </label>
          <label className="field">
            <span>Comment</span>
            <textarea
              value={comment}
              onChange={(event) => setComment(event.target.value)}
              rows={3}
            />
          </label>
          <div className="review-actions">
            <button
              type="button"
              className="secondary-button"
              onClick={() => onReview('approve', reviewer, comment)}
              disabled={isReviewing}
            >
              <CheckCircle2 aria-hidden="true" size={16} />
              Approve
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => onReview('lock', reviewer, comment)}
              disabled={!canLock || isReviewing}
            >
              <LockKeyhole aria-hidden="true" size={16} />
              Lock
            </button>
            <button
              type="button"
              className="danger-button"
              onClick={() => onReview('reject', reviewer, comment)}
              disabled={isReviewing}
            >
              <XCircle aria-hidden="true" size={16} />
              Reject
            </button>
          </div>
        </section>

        <section className="panel" aria-labelledby="sources-title">
          <div className="section-heading">
            <h3 id="sources-title">Sources</h3>
            <span className="quiet-label">{sourceCount}</span>
          </div>
          <div className="source-list">
            {detail.sources.map((source) => (
              <a href={source.url} target="_blank" rel="noreferrer" key={source.url}>
                <span>{source.title}</span>
                <span>
                  {(source.credibility_score * 100).toFixed(0)} · {source.provider ?? 'source'}
                  <ExternalLink aria-hidden="true" size={14} />
                </span>
              </a>
            ))}
          </div>
        </section>

        <section className="panel" aria-labelledby="quality-title">
          <div className="section-heading">
            <h3 id="quality-title">Quality</h3>
            <span className="quiet-label">{detail.quality_reports.length}</span>
          </div>
          <div className="quality-list">
            {detail.quality_reports.length === 0 ? (
              <p className="muted">No quality report saved.</p>
            ) : (
              detail.quality_reports.map((report) => (
                <div className="quality-row" key={`${report.checker_name}-${report.message}`}>
                  <span className={`severity severity-${report.severity}`}>{report.severity}</span>
                  <strong>{report.checker_name}</strong>
                  <p>{report.message}</p>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </section>
  )
}

function buildPreviewHtml(content: string) {
  return `<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <style>
      body { color: #111827; font: 15px/1.7 system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0; padding: 20px; }
      img { max-width: 100%; height: auto; }
      p { margin: 0 0 14px; }
      h1, h2, h3 { line-height: 1.3; margin: 20px 0 12px; }
      a { color: #0f766e; }
    </style>
  </head>
  <body>${content}</body>
</html>`
}
