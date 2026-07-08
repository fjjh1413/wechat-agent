import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import App from './App'

beforeEach(() => {
  sessionStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
})

test('creates a topic draft and opens the article workspace', async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    if (url.includes('/jobs/auto-drafts') && init?.method === 'POST') {
      return jsonResponse({
        job: jobFixture,
        article_id: 'article-1',
        article: articleFixture,
        sources: [sourceFixture],
        source_count: 1,
        model: 'openai/gpt-5-mini',
      })
    }
    if (url.includes('/articles/article-1')) {
      return jsonResponse(articleDetailFixture)
    }
    if (url.includes('/jobs')) {
      return jsonResponse({ data: [], pagination: paginationFixture })
    }
    return jsonResponse({ detail: 'not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()

  renderWithClient(<App />)

  await user.type(screen.getByLabelText(/api key/i), 'dev-local-key')
  await user.type(screen.getByRole('textbox', { name: /topic/i }), 'AI publisher workflow')
  await user.click(screen.getByRole('button', { name: /create draft/i }))

  await waitFor(() => {
    expect(screen.getByRole('heading', { name: /generated draft/i })).toBeInTheDocument()
  })
  expect(screen.getByText('Source title')).toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining('/jobs/auto-drafts'),
    expect.objectContaining({
      headers: expect.objectContaining({ 'X-API-Key': 'dev-local-key' }),
    }),
  )
})

function renderWithClient(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const jobFixture = {
  id: 'job-1',
  topic: 'AI publisher workflow',
  status: 'reviewing',
  model: 'openai/gpt-5-mini',
  search_provider: 'tavily',
  article_id: 'article-1',
  error_message: null,
  created_at: '2026-07-08T00:00:00Z',
  updated_at: '2026-07-08T00:01:00Z',
  completed_at: null,
}

const articleFixture = {
  title: 'Generated draft',
  content: '<p>Generated body</p>',
  thumb_media_id: 'cover-media-id',
  author: 'Codex',
  digest: 'Generated digest',
}

const sourceFixture = {
  url: 'https://example.com/source',
  title: 'Source title',
  content: 'Source content',
  credibility_score: 0.91,
  provider: 'tavily',
}

const articleDetailFixture = {
  article_id: 'article-1',
  job_id: 'job-1',
  article_status: 'in_review',
  article: articleFixture,
  sources: [sourceFixture],
  quality_reports: [],
  content_hash: 'a'.repeat(64),
}

const paginationFixture = {
  page: 1,
  page_size: 20,
  total_items: 0,
  total_pages: 0,
}
