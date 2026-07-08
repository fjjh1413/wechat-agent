import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, CheckCircle2 } from 'lucide-react'
import { useMemo, useState } from 'react'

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
      setNotice({ kind: 'success', message: 'Draft created and saved to workflow.' })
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
      setNotice({ kind: 'success', message: 'Article saved. Approval was reset.' })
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
      setNotice({ kind: 'success', message: `Review action saved: ${result.action}.` })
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
          ? result.message || 'Manual action is required in WeChat.'
          : `WeChat draft created: ${result.draft_media_id}`,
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
          ? `Publish submitted: ${result.publish_id}`
          : 'Publish workflow completed.',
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
      setNotice({ kind: 'error', message: 'Set an API key before creating a draft.' })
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
        Dismiss
      </button>
    </div>
  )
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
  return 'Request failed'
}

export default App
