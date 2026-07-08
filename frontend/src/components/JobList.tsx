import { Clock3, FileText, ShieldCheck } from 'lucide-react'

import { StatusBadge } from './StatusBadge'
import type { Job } from '../types'

interface JobListProps {
  jobs: Job[]
  selectedJobId: string | null
  isLoading: boolean
  onSelect: (job: Job) => void
}

export function JobList({ jobs, selectedJobId, isLoading, onSelect }: JobListProps) {
  return (
    <section className="panel job-panel" aria-labelledby="jobs-title">
      <div className="panel-heading">
        <div>
          <h2 id="jobs-title">任务队列</h2>
          <p>最近的检索、成稿、审核与发布状态。</p>
        </div>
        <Clock3 aria-hidden="true" size={18} />
      </div>

      {isLoading ? (
        <div className="skeleton-list" aria-label="正在加载任务" aria-busy="true">
          <span />
          <span />
          <span />
        </div>
      ) : jobs.length === 0 ? (
        <div className="empty-state job-empty">
          <div className="mini-illustration" aria-hidden="true">
            <ShieldCheck size={16} />
            <FileText size={34} />
          </div>
          <strong>暂无任务</strong>
          <p>开始创建新的选题，任务将显示在这里</p>
        </div>
      ) : (
        <div className="job-list" role="list">
          {jobs.map((job) => (
            <button
              type="button"
              key={job.id}
              className={`job-row ${selectedJobId === job.id ? 'selected' : ''}`}
              onClick={() => onSelect(job)}
              disabled={!job.article_id}
            >
              <span className="job-topic">{job.topic}</span>
              <span className="job-subline">
                {job.model ?? '默认模型'} · {job.search_provider ?? '未记录搜索源'}
              </span>
              {job.error_message && <span className="job-error">{job.error_message}</span>}
              <span className="job-meta">
                <StatusBadge status={job.status} />
                <span>{formatDate(job.updated_at)}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </section>
  )
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}
