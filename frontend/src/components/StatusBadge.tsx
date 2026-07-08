import type { ArticleStatus, JobStatus } from '../types'

const statusLabels: Record<JobStatus | ArticleStatus, string> = {
  approved: '已通过',
  created: '已创建',
  draft: '草稿',
  drafting: '成稿中',
  failed: '失败',
  in_review: '待审核',
  locked: '已锁定',
  needs_revision: '需修改',
  published: '已发布',
  publishing: '发布中',
  rejected: '已驳回',
  researching: '检索中',
  reviewing: '待审核',
}

export function StatusBadge({ status }: { status: JobStatus | ArticleStatus }) {
  return <span className={`status-badge status-${status}`}>{statusLabels[status]}</span>
}
