import type {
  ArticleDetailResponse,
  ArticleReviewResponse,
  ArticleUpdateResponse,
  CreateDraftResponse,
  JobAutoDraftResponse,
  JobListResponse,
  JobRunResponse,
  ResearchProvider,
  WeChatDraftArticle,
} from './types'

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || '/api'

export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(status: number, detail: unknown) {
    super(typeof detail === 'string' ? detail : `API request failed with ${status}`)
    this.status = status
    this.detail = detail
  }
}

export interface ApiClient {
  listJobs: () => Promise<JobListResponse>
  createAutoDraft: (input: AutoDraftInput) => Promise<JobAutoDraftResponse>
  getArticle: (articleId: string) => Promise<ArticleDetailResponse>
  updateArticle: (
    articleId: string,
    input: ArticleUpdateInput,
  ) => Promise<ArticleUpdateResponse>
  reviewArticle: (
    articleId: string,
    input: ArticleReviewInput,
  ) => Promise<ArticleReviewResponse>
  createWechatDraft: (article: WeChatDraftArticle) => Promise<CreateDraftResponse>
  publishJob: (jobId: string, input: PublishJobInput) => Promise<JobRunResponse>
}

export interface AutoDraftInput {
  topic: string
  model?: string
  search_provider?: ResearchProvider
  thumb_media_id?: string
  author?: string
  target_audience?: string
  style_notes?: string
  research_max_results?: number
}

export interface ArticleUpdateInput {
  title?: string
  content?: string
  thumb_media_id?: string
  author?: string
  digest?: string
  reviewer: string
  comment?: string
}

export interface ArticleReviewInput {
  action: 'approve' | 'reject' | 'lock'
  reviewer: string
  comment?: string
}

export interface PublishJobInput {
  thumb_media_id: string
  author?: string
  publish: true
  human_reviewed: true
}

export function createApiClient(apiKey: string): ApiClient {
  const request = async <T>(path: string, init: RequestInit = {}): Promise<T> => {
    const response = await fetch(`${apiBaseUrl}${path}`, {
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        ...init.headers,
      },
    })
    if (!response.ok) {
      throw new ApiError(response.status, await parseErrorDetail(response))
    }
    return (await response.json()) as T
  }

  return {
    listJobs: () => request<JobListResponse>('/jobs?page=1&page_size=20'),
    createAutoDraft: (input) =>
      request<JobAutoDraftResponse>('/jobs/auto-drafts', {
        method: 'POST',
        body: JSON.stringify(input),
      }),
    getArticle: (articleId) => request<ArticleDetailResponse>(`/articles/${articleId}`),
    updateArticle: (articleId, input) =>
      request<ArticleUpdateResponse>(`/articles/${articleId}`, {
        method: 'PATCH',
        body: JSON.stringify(input),
      }),
    reviewArticle: (articleId, input) =>
      request<ArticleReviewResponse>(`/articles/${articleId}/reviews`, {
        method: 'POST',
        body: JSON.stringify(input),
      }),
    createWechatDraft: (article) =>
      request<CreateDraftResponse>('/wechat/drafts', {
        method: 'POST',
        body: JSON.stringify({ article, publish: false }),
      }),
    publishJob: (jobId, input) =>
      request<JobRunResponse>(`/jobs/${jobId}/runs`, {
        method: 'POST',
        body: JSON.stringify(input),
      }),
  }
}

async function parseErrorDetail(response: Response): Promise<unknown> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    return body.detail ?? body
  } catch {
    return response.statusText
  }
}
