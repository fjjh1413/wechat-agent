export type JobStatus =
  | 'created'
  | 'researching'
  | 'drafting'
  | 'needs_revision'
  | 'reviewing'
  | 'approved'
  | 'publishing'
  | 'published'
  | 'failed'

export type ArticleStatus =
  | 'draft'
  | 'needs_revision'
  | 'in_review'
  | 'approved'
  | 'rejected'
  | 'locked'
  | 'published'

export type ResearchProvider = 'tavily' | 'firecrawl' | 'exa'

export interface Job {
  id: string
  topic: string
  status: JobStatus
  model: string | null
  search_provider: string | null
  article_id: string | null
  error_message: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface Pagination {
  page: number
  page_size: number
  total_items: number
  total_pages: number
}

export interface JobListResponse {
  data: Job[]
  pagination: Pagination
}

export interface SourceDocument {
  url: string
  title: string
  content: string
  credibility_score: number
  provider: string | null
}

export interface WeChatDraftArticle {
  title: string
  content: string
  thumb_media_id: string
  author?: string | null
  digest?: string | null
  content_source_url?: string | null
  need_open_comment?: number
  only_fans_can_comment?: number
  pic_crop_235_1?: string | null
  pic_crop_1_1?: string | null
}

export interface JobAutoDraftResponse {
  job: Job
  article_id: string
  article: WeChatDraftArticle
  sources: SourceDocument[]
  source_count: number
  model: string
}

export interface QualityCheck {
  checker_name: string
  score: number
  passed: boolean
  severity: string
  message: string
  evidence: Record<string, unknown>
}

export interface ArticleDetailResponse {
  article_id: string
  job_id: string | null
  article_status: ArticleStatus
  article: WeChatDraftArticle
  sources: SourceDocument[]
  quality_reports: QualityCheck[]
  content_hash: string
}

export interface ArticleUpdateResponse {
  article_id: string
  article_status: ArticleStatus
  content_hash: string
}

export interface ArticleReviewResponse {
  article_id: string
  action: 'approve' | 'reject' | 'lock'
  article_status: ArticleStatus
  content_hash: string
}

export interface JobRunResponse {
  job: Job
  article_id: string
  source_count: number
  model: string
  draft_media_id: string | null
  publish_id: string | null
}

export interface CreateDraftResponse {
  draft_media_id: string
  publish_id: string | null
  method: 'api' | 'browser'
  status: string | null
  manual_required: boolean
  message: string | null
  screenshot_path: string | null
}
