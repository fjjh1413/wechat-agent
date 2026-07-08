import type { ArticleStatus, JobStatus } from '../types'

const statusLabels: Record<JobStatus | ArticleStatus, string> = {
  approved: 'Approved',
  created: 'Created',
  draft: 'Draft',
  drafting: 'Drafting',
  failed: 'Failed',
  in_review: 'In review',
  locked: 'Locked',
  needs_revision: 'Needs revision',
  published: 'Published',
  publishing: 'Publishing',
  rejected: 'Rejected',
  researching: 'Researching',
  reviewing: 'Reviewing',
}

export function StatusBadge({ status }: { status: JobStatus | ArticleStatus }) {
  return <span className={`status-badge status-${status}`}>{statusLabels[status]}</span>
}
