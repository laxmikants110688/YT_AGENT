import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import type { Job, JobLangGraphInspection, WorkflowCatalogResponse } from '../api/types'
import { LangGraphPanel } from './LangGraphPanel'

const sampleCatalog: WorkflowCatalogResponse = {
  runtime: {
    packages: { 'langchain-core': '1.9.8', langgraph: '1.3.6' },
    native_langchain_ollama: false,
    langsmith_tracing: true,
    tools: ['research_game_sources', 'steam_breakouts'],
  },
  workflows: {
    highlight_selection: {
      description: 'Multi-region highlight selection with metadata self-correction.',
      nodes: ['prepare_region', 'select_candidate', 'generate_metadata', 'revise_metadata', 'advance_region'],
      edges: [
        { source: '__start__', target: 'prepare_region', conditional: false },
        { source: 'generate_metadata', target: 'revise_metadata', conditional: true },
        { source: 'revise_metadata', target: 'generate_metadata', conditional: false },
      ],
      mermaid: 'graph TD\n  __start__ --> prepare_region',
    },
    debate_script: {
      description: '2-voice debate script generation.',
      nodes: ['draft_debate', 'validate_debate', 'revise_debate'],
      edges: [{ source: '__start__', target: 'draft_debate', conditional: false }],
      mermaid: 'graph TD\n  __start__ --> draft_debate',
    },
  },
}

const sampleInspection: JobLangGraphInspection = {
  job_id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
  job_kind: 'highlights',
  job_state: 'completed',
  job_created: '2026-12-30T04:00:00Z',
  job_detail: '1 video(s) created.',
  workflow_name: 'highlight_selection',
  has_checkpoints: true,
  checkpoint_db_path: 'C:\\Users\\cremz\\Documents\\YT_AGENT\\output\\web_jobs\\aaaa\\langgraph_checkpoints.sqlite',
  report_path: 'C:\\Users\\cremz\\Documents\\YT_AGENT\\output\\web_jobs\\aaaa\\langgraph_report.md',
  executed_nodes: ['prepare_region', 'select_candidate', 'generate_metadata', 'revise_metadata', 'advance_region'],
  retried_nodes: ['revise_metadata'],
  failed_nodes: [],
  step_count: 2,
  steps: [
    {
      step: 1,
      thread_id: 'highlights-123',
      checkpoint_id: 'cp-1',
      timestamp: '2026-12-30T04:00:01Z',
      source: 'loop',
      nodes: ['generate_metadata'],
      summary: { slot_index: 0, metadata_error: 'Ollama changed timestamps' },
    },
    {
      step: 2,
      thread_id: 'highlights-123',
      checkpoint_id: 'cp-2',
      timestamp: '2026-12-30T04:00:02Z',
      source: 'loop',
      nodes: ['revise_metadata'],
      summary: { metadata_attempts: 1 },
    },
  ],
  graph: sampleCatalog.workflows.highlight_selection,
  runtime: sampleCatalog.runtime,
}

const sampleJob: Job = {
  id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
  kind: 'highlights',
  state: 'completed',
  created: '2026-12-30T04:00:00Z',
  detail: '1 video(s) created.',
}

describe('LangGraphPanel', () => {
  it('renders job checkpoints, retry highlights, IDE report path, and template switcher', async () => {
    vi.spyOn(api, 'workflowGraphs').mockResolvedValue(sampleCatalog)
    vi.spyOn(api, 'jobLanggraph').mockResolvedValue(sampleInspection)
    const notify = vi.fn()
    const onSelectJob = vi.fn()

    render(
      <LangGraphPanel
        jobs={[sampleJob]}
        selectedJobId={sampleJob.id}
        onSelectJob={onSelectJob}
        notify={notify}
      />,
    )

    await waitFor(() => {
      expect(screen.getByText(/Checkpoint execution timeline \(2\)/i)).toBeInTheDocument()
    })
    expect(screen.getByText(/langgraph_report\.md/i)).toBeInTheDocument()
    expect(screen.getByText(/Ollama changed timestamps/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: /All 4 workflows/i }))
    fireEvent.click(screen.getByRole('button', { name: /2-Voice Debate/i }))
    expect(screen.getByText(/2-voice debate script generation\./i)).toBeInTheDocument()
  })
})
