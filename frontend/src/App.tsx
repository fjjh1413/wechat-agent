import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity, AlertCircle, AlertTriangle, CheckCircle2, SendHorizontal } from 'lucide-react'
import { useMemo, useState } from 'react'
import type { ReactElement } from 'react'

import { ApiError, createApiClient, type AutoDraftInput } from './api'
import './App.css'
import { ApiKeyBar } from './components/ApiKeyBar'
import { ArticleWorkspace } from './components/ArticleWorkspace'
import { JobList } from './components/JobList'
import { TopicComposer } from './components/TopicComposer'
import type { Job, WeChatDraftArticle } from './types'

const apiKeyStorageKey = 'wechat-agent.api-key'

function App() {
  const queryClient = useQueryClient()
  const [apiKey, setApiKey] = useState(() => sessionStorage.getItem(apiKeyStorageKey) ?? '')
  const [selectedJob, setSelectedJob] = useState<Job | null>(null)
  const [selectedArticleId, setSelectedArticleId] = useState<string | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const client = useMemo(() => createApiClient(apiKey), [apiKey])

  const jobsQuery = useQuery({
    queryKey: ['jobs', apiKey],
    queryFn: client.listJobs,
    enabled: apiKey.length > 0,
  })

  const articleQuery = useQuery({
    queryKey: ['article', selectedArticleId, apiKey],
    queryFn: () => client.getArticle(selectedArticleId as string),
    enabled: apiKey.length > 0 && selectedArticleId !== null,
  })

  const createDraftMutation = useMutation({
    mutationFn: client.createAutoDraft,
    onSuccess: (result) => {
      setSelectedJob(result.job)
      setSelectedArticleId(result.article_id)
      setNotice({ kind: 'success', message: '草稿已生成，并已保存到流程。' })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      queryClient.setQueryData(['article', result.article_id, apiKey], {
        article_id: result.article_id,
        job_id: result.job.id,
        article_status: 'in_review',
        article: result.article,
        sources: result.sources,
        quality_reports: [],
        content_hash: '',
      })
    },
    onError: (error) => setNotice({ kind: 'error', message: errorMessage(error) }),
  })

  const saveArticleMutation = useMutation({
    mutationFn: (input: Parameters<typeof client.updateArticle>[1]) =>
      client.updateArticle(selectedArticleId as string, input),
    onSuccess: () => {
      setNotice({ kind: 'success', message: '稿件已保存，原审核状态已重置。' })
      invalidateCurrentArticle()
    },
    onError: (error) => setNotice({ kind: 'error', message: errorMessage(error) }),
  })

  const reviewMutation = useMutation({
    mutationFn: ({
      action,
      reviewer,
      comment,
    }: {
      action: 'approve' | 'reject' | 'lock'
      reviewer: string
      comment?: string
    }) => client.reviewArticle(selectedArticleId as string, { action, reviewer, comment }),
    onSuccess: (result) => {
      setNotice({ kind: 'success', message: `审核动作已保存：${reviewActionLabel(result.action)}。` })
      invalidateCurrentArticle()
    },
    onError: (error) => setNotice({ kind: 'error', message: errorMessage(error) }),
  })

  const createWechatDraftMutation = useMutation({
    mutationFn: client.createWechatDraft,
    onSuccess: (result) => {
      setNotice({
        kind: result.manual_required ? 'error' : 'success',
        message: result.manual_required
          ? result.message || '需要在微信公众号后台人工处理。'
          : `微信草稿已创建：${result.draft_media_id}`,
      })
    },
    onError: (error) => setNotice({ kind: 'error', message: errorMessage(error) }),
  })

  const publishMutation = useMutation({
    mutationFn: (article: WeChatDraftArticle) =>
      client.publishJob(selectedJob?.id as string, {
        thumb_media_id: article.thumb_media_id,
        author: article.author ?? undefined,
        publish: true,
        human_reviewed: true,
      }),
    onSuccess: (result) => {
      setSelectedJob(result.job)
      setNotice({
        kind: 'success',
        message: result.publish_id
          ? `发布已提交：${result.publish_id}`
          : '发布流程已完成。',
      })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      invalidateCurrentArticle()
    },
    onError: (error) => setNotice({ kind: 'error', message: errorMessage(error) }),
  })

  function handleApiKeyChange(value: string) {
    setApiKey(value)
    sessionStorage.setItem(apiKeyStorageKey, value)
  }

  function handleSelectJob(job: Job) {
    setSelectedJob(job)
    setSelectedArticleId(job.article_id)
  }

  function handleCreateAutoDraft(input: AutoDraftInput) {
    if (!apiKey) {
      setNotice({ kind: 'error', message: '请先填写接口密钥。' })
      return
    }
    createDraftMutation.mutate(input)
  }

  function invalidateCurrentArticle() {
    queryClient.invalidateQueries({ queryKey: ['article', selectedArticleId, apiKey] })
    queryClient.invalidateQueries({ queryKey: ['jobs'] })
  }

  const jobs = jobsQuery.data?.data ?? []
  const selectedDetail = articleQuery.data ?? null

  return (
    <div className="app-shell">
      <ApiKeyBar
        apiKey={apiKey}
        onApiKeyChange={handleApiKeyChange}
        onRefresh={() => jobsQuery.refetch()}
        isRefreshing={jobsQuery.isFetching}
      />

      {notice && <NoticeBanner notice={notice} onDismiss={() => setNotice(null)} />}
      {jobsQuery.error && (
        <NoticeBanner
          notice={{ kind: 'error', message: errorMessage(jobsQuery.error) }}
          onDismiss={() => jobsQuery.refetch()}
        />
      )}

      <OverviewStrip jobs={jobs} />

      <main className="dashboard-layout">
        <aside className="left-rail">
          <TopicComposer
            isSubmitting={createDraftMutation.isPending}
            onSubmit={handleCreateAutoDraft}
          />
          <JobList
            jobs={jobs}
            selectedJobId={selectedJob?.id ?? null}
            isLoading={jobsQuery.isLoading}
            onSelect={handleSelectJob}
          />
        </aside>

        <ArticleWorkspace
          detail={selectedDetail}
          job={selectedJob}
          isLoading={articleQuery.isFetching}
          isSaving={saveArticleMutation.isPending}
          isReviewing={reviewMutation.isPending}
          isCreatingDraft={createWechatDraftMutation.isPending}
          isPublishing={publishMutation.isPending}
          onSave={(input) => saveArticleMutation.mutate(input)}
          onReview={(action, reviewer, comment) =>
            reviewMutation.mutate({ action, reviewer, comment })
          }
          onCreateWechatDraft={(article) => createWechatDraftMutation.mutate(article)}
          onPublish={(article) => publishMutation.mutate(article)}
        />
      </main>
    </div>
  )
}

interface Notice {
  kind: 'success' | 'error'
  message: string
}

function NoticeBanner({ notice, onDismiss }: { notice: Notice; onDismiss: () => void }) {
  const Icon = notice.kind === 'success' ? CheckCircle2 : AlertCircle
  return (
    <div className={`notice notice-${notice.kind}`} role="status">
      <Icon aria-hidden="true" size={18} />
      <span>{notice.message}</span>
      <button type="button" onClick={onDismiss}>
        关闭
      </button>
    </div>
  )
}

function OverviewStrip({ jobs }: { jobs: Job[] }) {
  const activeCount = jobs.filter((job) =>
    ['created', 'researching', 'drafting', 'reviewing', 'publishing'].includes(job.status),
  ).length
  const needsAttentionCount = jobs.filter((job) =>
    ['needs_revision', 'failed'].includes(job.status),
  ).length
  const publishedCount = jobs.filter((job) => job.status === 'published').length
  const latestUpdate = jobs
    .map((job) => new Date(job.updated_at).getTime())
    .filter((timestamp) => Number.isFinite(timestamp))
    .sort((a, b) => b - a)[0]

  return (
    <section className="overview-strip" aria-label="任务概览">
      <MetricCard
        label="全量任务"
        helper={latestUpdate ? `最近更新 ${formatDateTime(latestUpdate)}` : '全部任务总数'}
        value={jobs.length}
        icon={<Activity aria-hidden="true" />}
      />
      <MetricCard
        label="进行中"
        helper="正在执行的任务"
        value={activeCount}
        icon={<CheckCircle2 aria-hidden="true" />}
      />
      <MetricCard
        label="需处理"
        helper="待处理的任务"
        value={needsAttentionCount}
        icon={<AlertTriangle aria-hidden="true" />}
      />
      <MetricCard
        label="已发布"
        helper="已成功发布"
        value={publishedCount}
        icon={<SendHorizontal aria-hidden="true" />}
      />
    </section>
  )
}

function MetricCard({
  label,
  helper,
  value,
  icon,
}: {
  label: string
  helper: string
  value: number
  icon: ReactElement
}) {
  return (
    <div className="metric-card">
      <span className="metric-icon">{icon}</span>
      <span className="metric-value">{value}</span>
      <span className="metric-label">{label}</span>
      <span className="metric-helper">{helper}</span>
    </div>
  )
}

function formatDateTime(value: number) {
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}

function reviewActionLabel(action: 'approve' | 'reject' | 'lock') {
  if (action === 'approve') {
    return '通过'
  }
  if (action === 'lock') {
    return '锁定'
  }
  return '驳回'
}

function errorMessage(error: unknown) {
  if (error instanceof ApiError) {
    if (typeof error.detail === 'string') {
      return error.detail
    }
    return JSON.stringify(error.detail)
  }
  if (error instanceof Error) {
    return error.message
  }
  return '请求失败'
}

export default App
