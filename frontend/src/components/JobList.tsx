import { Clock3, FileText } from 'lucide-react'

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
          <h2 id="jobs-title">Jobs</h2>
          <p>Latest workflow activity.</p>
        </div>
        <Clock3 aria-hidden="true" size={20} />
      </div>

      {isLoading ? (
        <div className="skeleton-list" aria-label="Loading jobs" aria-busy="true">
          <span />
          <span />
          <span />
        </div>
      ) : jobs.length === 0 ? (
        <div className="empty-state">
          <FileText aria-hidden="true" size={24} />
          <p>No jobs yet.</p>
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
  return new Intl.DateTimeFormat(undefined, {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}
