import {
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  FilePenLine,
  FileText,
  LockKeyhole,
  Save,
  Search,
  Send,
  ShieldCheck,
  UploadCloud,
  UserRound,
  XCircle,
} from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import type { ReactElement } from 'react'

import type { ArticleUpdateInput } from '../api'
import type { ArticleDetailResponse, Job, QualityCheck, WeChatDraftArticle } from '../types'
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
  const [reviewer, setReviewer] = useState('主编')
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
      <section className="workspace panel" aria-label="正在加载稿件" aria-busy="true">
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
      <section className="workspace panel empty-workspace" aria-label="未选择稿件">
        <div className="workspace-kicker">
          <span />
          <h2>工作区</h2>
        </div>
        <div className="empty-workspace-body">
          <div className="hero-illustration" aria-hidden="true">
            <span className="orbit orbit-one" />
            <span className="orbit orbit-two" />
            <span className="platform-glow" />
            <span className="document-card">
              <FileText size={72} />
            </span>
            <span className="spark spark-one" />
            <span className="spark spark-two" />
          </div>
          <h2>选择一篇稿件</h2>
          <p>从左侧生成草稿，或打开已有任务继续审核。</p>
          <div className="empty-flow" aria-label="内容流程">
            <WorkflowStep icon={<FileCheck2 size={17} />} title="选题" subtitle="发现热点" />
            <WorkflowStep icon={<Search size={17} />} title="检索" subtitle="收集信息" />
            <WorkflowStep icon={<FilePenLine size={17} />} title="成稿" subtitle="生成内容" />
            <WorkflowStep icon={<ShieldCheck size={17} />} title="质检" subtitle="质量检查" />
            <WorkflowStep icon={<UserRound size={17} />} title="审核" subtitle="人工审核" />
            <WorkflowStep icon={<Send size={17} />} title="发布" subtitle="发布推送" />
          </div>
        </div>
      </section>
    )
  }

  return (
    <section className="workspace" aria-labelledby="article-title">
      <div className="workspace-header">
        <div>
          <div className="title-line">
            <h2 id="article-title">{article.title || '未命名稿件'}</h2>
            <StatusBadge status={detail.article_status} />
          </div>
          <p>
            {sourceCount} 个来源 · {detail.quality_reports.length} 项质检 · 内容指纹{' '}
            {detail.content_hash ? detail.content_hash.slice(0, 8) : '未生成'}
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
            {isCreatingDraft ? '创建中' : '创建微信草稿'}
          </button>
          <button
            type="button"
            className="primary-button"
            onClick={() => onPublish(article)}
            disabled={!canPublish || isPublishing}
          >
            <Send aria-hidden="true" size={17} />
            {isPublishing ? '发布中' : '发布'}
          </button>
        </div>
      </div>

      <div className="workspace-grid">
        <div className="editor-column panel">
          <div className="section-heading">
            <h3>编辑稿件</h3>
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
                  comment: comment || '在控制台编辑',
                })
              }
              disabled={isSaving}
            >
              <Save aria-hidden="true" size={16} />
              {isSaving ? '保存中' : '保存'}
            </button>
          </div>

          <label className="field">
            <span>标题</span>
            <input
              value={article.title}
              onChange={(event) => setArticle({ ...article, title: event.target.value })}
            />
          </label>
          <label className="field">
            <span>摘要</span>
            <input
              value={article.digest ?? ''}
              onChange={(event) => setArticle({ ...article, digest: event.target.value })}
            />
          </label>
          <label className="field">
            <span>作者</span>
            <input
              value={article.author ?? ''}
              onChange={(event) => setArticle({ ...article, author: event.target.value })}
            />
          </label>
          <label className="field">
            <span>正文 HTML</span>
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
            <h3>预览</h3>
            <span className="quiet-label">沙箱预览</span>
          </div>
          <iframe title="文章预览" sandbox="" srcDoc={previewHtml} />
        </div>
      </div>

      <div className="lower-grid">
        <section className="panel" aria-labelledby="review-title">
          <div className="section-heading">
            <h3 id="review-title">人工审核</h3>
            <span className={blockingCount > 0 ? 'risk-count blocking' : 'risk-count'}>
              {blockingCount} 项阻断
            </span>
          </div>
          <label className="field">
            <span>审核人</span>
            <input value={reviewer} onChange={(event) => setReviewer(event.target.value)} />
          </label>
          <label className="field">
            <span>审核意见</span>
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
              通过
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => onReview('lock', reviewer, comment)}
              disabled={!canLock || isReviewing}
            >
              <LockKeyhole aria-hidden="true" size={16} />
              锁定
            </button>
            <button
              type="button"
              className="danger-button"
              onClick={() => onReview('reject', reviewer, comment)}
              disabled={isReviewing}
            >
              <XCircle aria-hidden="true" size={16} />
              驳回
            </button>
          </div>
        </section>

        <section className="panel" aria-labelledby="sources-title">
          <div className="section-heading">
            <h3 id="sources-title">来源</h3>
            <span className="quiet-label">{sourceCount}</span>
          </div>
          <div className="source-list">
            {detail.sources.map((source) => (
              <a href={source.url} target="_blank" rel="noreferrer" key={source.url}>
                <span>{source.title}</span>
                <span>
                  可信度 {(source.credibility_score * 100).toFixed(0)} ·{' '}
                  {source.provider ?? '来源'}
                  <ExternalLink aria-hidden="true" size={14} />
                </span>
              </a>
            ))}
          </div>
        </section>

        <section className="panel" aria-labelledby="quality-title">
          <div className="section-heading">
            <h3 id="quality-title">质检</h3>
            <span className="quiet-label">{detail.quality_reports.length}</span>
          </div>
          <div className="quality-list">
            {detail.quality_reports.length === 0 ? (
              <p className="muted">暂无质检报告</p>
            ) : (
              detail.quality_reports.map((report, index) => (
                <QualityRow report={report} key={`${report.checker_name}-${index}`} />
              ))
            )}
          </div>
        </section>
      </div>
    </section>
  )
}

function WorkflowStep({
  icon,
  title,
  subtitle,
}: {
  icon: ReactElement
  title: string
  subtitle: string
}) {
  return (
    <span className="workflow-step">
      <span className="workflow-icon" aria-hidden="true">
        {icon}
      </span>
      <span>
        <strong>{title}</strong>
        <small>{subtitle}</small>
      </span>
    </span>
  )
}

function QualityRow({ report }: { report: QualityCheck }) {
  return (
    <div className="quality-row">
      <span className={`severity severity-${report.severity}`}>
        {severityLabel(report.severity)}
      </span>
      <strong>{report.checker_name}</strong>
      <p>{report.message}</p>
    </div>
  )
}

function severityLabel(severity: string) {
  if (severity === 'blocking') {
    return '阻断'
  }
  if (severity === 'warning') {
    return '警告'
  }
  return '提示'
}

function buildPreviewHtml(content: string) {
  return `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <style>
      body {
        color: #111827;
        font: 15px/1.75 "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        margin: 0;
        padding: 22px;
      }
      img { max-width: 100%; height: auto; }
      p { margin: 0 0 14px; }
      h1, h2, h3 { line-height: 1.35; margin: 20px 0 12px; }
      a { color: #1e3a5f; }
    </style>
  </head>
  <body>${content}</body>
</html>`
}
