import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type {
  Job,
  JobLangGraphInspection,
  LangGraphWorkflowSpec,
  WorkflowCatalogResponse,
} from '../api/types'

interface Props {
  jobs: Job[]
  selectedJobId: string | null
  onSelectJob: (jobId: string | null) => void
  notify: (message: string, isError?: boolean) => void
}

const activeStates = new Set<Job['state']>(['queued', 'running', 'cancelling'])

const workflowLabels: Record<string, string> = {
  highlight_selection: 'Highlight Selection',
  game_explainer: 'Game Explainer',
  debate_script: '2-Voice Debate',
  longform_planning: 'Long-Form 16:9 Planning',
}

function prettyNode(name: string): string {
  if (name === '__start__') return 'START'
  if (name === '__end__') return 'END'
  return name.replaceAll('_', ' ')
}

function GraphSvg({
  graph,
  executedNodes,
  retriedNodes,
  failedNodes,
}: {
  graph: LangGraphWorkflowSpec
  executedNodes: string[]
  retriedNodes: string[]
  failedNodes: string[]
}) {
  const ordered = useMemo(() => ['__start__', ...graph.nodes, '__end__'], [graph.nodes])
  const nodeWidth = 156
  const nodeHeight = 44
  const gapX = 48
  const padX = 28
  const rowY = 74
  const positions = useMemo(() => {
    const map: Record<string, { x: number; y: number; cx: number; cy: number }> = {}
    ordered.forEach((id, index) => {
      const x = padX + index * (nodeWidth + gapX)
      const y = rowY
      map[id] = { x, y, cx: x + nodeWidth / 2, cy: y + nodeHeight / 2 }
    })
    return map
  }, [ordered])

  const totalWidth = Math.max(640, padX * 2 + ordered.length * nodeWidth + Math.max(0, ordered.length - 1) * gapX)
  const totalHeight = 196
  const executedSet = new Set(executedNodes)
  const retriedSet = new Set(retriedNodes)
  const failedSet = new Set(failedNodes)

  return (
    <div className="lg-svg-wrap" role="img" aria-label={`LangGraph diagram with ${graph.nodes.length} workflow nodes`}>
      <svg viewBox={`0 0 ${totalWidth} ${totalHeight}`} width={totalWidth} height={totalHeight} className="lg-svg">
        <defs>
          <marker id="lg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#68a797" />
          </marker>
          <marker id="lg-arrow-retry" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#f0c36d" />
          </marker>
        </defs>

        {graph.edges.map((edge, idx) => {
          const from = positions[edge.source]
          const to = positions[edge.target]
          if (!from || !to) return null
          const fromIdx = ordered.indexOf(edge.source)
          const toIdx = ordered.indexOf(edge.target)
          const isBackward = toIdx <= fromIdx
          const isJump = Math.abs(toIdx - fromIdx) > 1
          const isRetry = isBackward || edge.target.includes('revise') || edge.target.includes('correction')

          let d: string
          if (fromIdx === toIdx) {
            const x1 = from.cx - 18
            const x2 = from.cx + 18
            const topY = from.y
            d = `M ${x1} ${topY} C ${x1 - 12} ${topY - 46}, ${x2 + 12} ${topY - 46}, ${x2} ${topY}`
          } else if (isBackward) {
            const x1 = from.cx
            const x2 = to.cx
            const bottomY = from.y + nodeHeight
            const arcDepth = 38 + Math.min(34, (fromIdx - toIdx) * 14)
            d = `M ${x1} ${bottomY} C ${x1} ${bottomY + arcDepth}, ${x2} ${bottomY + arcDepth}, ${x2} ${bottomY + 2}`
          } else if (isJump) {
            const x1 = from.cx
            const x2 = to.cx
            const topY = from.y
            const arcLift = 30 + Math.min(34, (toIdx - fromIdx) * 12)
            d = `M ${x1} ${topY} C ${x1} ${topY - arcLift}, ${x2} ${topY - arcLift}, ${x2} ${topY - 2}`
          } else {
            const x1 = from.x + nodeWidth
            const x2 = to.x - 2
            d = `M ${x1} ${from.cy} L ${x2} ${to.cy}`
          }

          return (
            <path
              key={`${edge.source}-${edge.target}-${idx}`}
              d={d}
              fill="none"
              stroke={isRetry ? '#f0c36d' : edge.conditional ? '#7ccdb8' : '#588592'}
              strokeWidth={isRetry ? 2 : 1.75}
              strokeDasharray={edge.conditional || isRetry ? '5 4' : undefined}
              markerEnd={isRetry ? 'url(#lg-arrow-retry)' : 'url(#lg-arrow)'}
              opacity={0.9}
            />
          )
        })}

        {ordered.map((id) => {
          const pos = positions[id]
          const isTerminal = id === '__start__' || id === '__end__'
          const isFailed = failedSet.has(id)
          const isRetried = retriedSet.has(id)
          const isExecuted = executedSet.has(id)
          const statusClass = isTerminal
            ? 'lg-node-terminal'
            : isFailed
              ? 'lg-node-failed'
              : isRetried
                ? 'lg-node-retried'
                : isExecuted
                  ? 'lg-node-executed'
                  : 'lg-node-idle'
          return (
            <g key={id} className={`lg-node ${statusClass}`}>
              <rect
                x={pos.x}
                y={pos.y}
                width={nodeWidth}
                height={nodeHeight}
                rx={isTerminal ? 22 : 10}
              />
              <text x={pos.cx} y={pos.cy + 4} textAnchor="middle">
                {prettyNode(id)}
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}

export function LangGraphPanel({ jobs, selectedJobId, onSelectJob, notify }: Props) {
  const [viewMode, setViewMode] = useState<'job' | 'templates'>('job')
  const [catalog, setCatalog] = useState<WorkflowCatalogResponse | null>(null)
  const [templateKey, setTemplateKey] = useState<string>('highlight_selection')
  const [inspection, setInspection] = useState<JobLangGraphInspection | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const activeJobId = selectedJobId || (jobs.length ? jobs[0].id : null)
  const activeJob = jobs.find((job) => job.id === activeJobId) || null
  const isLiveJob = Boolean(activeJob && activeStates.has(activeJob.state))

  const loadCatalog = useCallback(async () => {
    try {
      const data = await api.workflowGraphs()
      setCatalog(data)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load LangGraph workflow definitions.')
    }
  }, [])

  const loadJobInspection = useCallback(async (jobId: string, signal?: AbortSignal) => {
    setLoading(true)
    setError('')
    try {
      const data = await api.jobLanggraph(jobId, signal)
      setInspection(data)
    } catch (cause) {
      if ((cause as Error)?.name === 'AbortError') return
      setError(cause instanceof Error ? cause.message : 'Could not inspect LangGraph checkpoints for this job.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadCatalog()
  }, [loadCatalog])

  useEffect(() => {
    if (viewMode !== 'job' || !activeJobId) {
      if (!activeJobId) setInspection(null)
      return
    }
    const controller = new AbortController()
    void loadJobInspection(activeJobId, controller.signal)
    if (!isLiveJob) {
      return () => controller.abort()
    }
    const timer = window.setInterval(() => {
      void loadJobInspection(activeJobId)
    }, 5000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [activeJobId, isLiveJob, loadJobInspection, viewMode])

  const copyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text)
      notify(`Copied ${label} to clipboard.`)
    } catch {
      notify(`Could not copy ${label} automatically; select it from the box below.`, true)
    }
  }

  const runtime = inspection?.runtime || catalog?.runtime || null
  const activeGraph =
    viewMode === 'job'
      ? inspection?.graph || null
      : catalog?.workflows[templateKey] || null

  return (
    <section className="panel langgraph-panel" id="langgraph" aria-labelledby="langgraph-heading">
      <div className="section-head">
        <div>
          <p className="eyebrow">03 / LANGGRAPH INSPECTOR</p>
          <h2 id="langgraph-heading">LangGraph workflow &amp; checkpoint inspector</h2>
          <p className="section-description">
            Inspect the compiled LangGraph topology, self-correction retry edges, SQLite checkpoint steps, and IDE Mermaid reports for any queue job.
          </p>
        </div>
        <div className="lg-mode-switch" role="tablist" aria-label="Inspector mode">
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'job'}
            className={viewMode === 'job' ? 'primary' : 'secondary'}
            onClick={() => setViewMode('job')}
          >
            Queue job trace
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'templates'}
            className={viewMode === 'templates' ? 'primary' : 'secondary'}
            onClick={() => setViewMode('templates')}
          >
            All 4 workflows
          </button>
        </div>
      </div>

      {runtime && (
        <div className="lg-runtime-bar">
          <span>LangGraph <strong>{runtime.packages.langgraph || 'n/a'}</strong></span>
          <span>LangChain Core <strong>{runtime.packages['langchain-core'] || 'n/a'}</strong></span>
          <span>LangSmith tracing <strong className={runtime.langsmith_tracing ? 'lg-on' : ''}>{runtime.langsmith_tracing ? 'enabled' : 'off'}</strong></span>
          <span>Registered tools <strong>{runtime.tools.length}</strong></span>
        </div>
      )}

      {viewMode === 'job' ? (
        <>
          <div className="lg-controls">
            <label>
              Queue job to inspect
              <select
                value={activeJobId || ''}
                onChange={(event) => onSelectJob(event.target.value || null)}
                disabled={!jobs.length}
              >
                {!jobs.length && <option value="">No queue jobs yet</option>}
                {jobs.map((job) => (
                  <option key={job.id} value={job.id}>
                    {job.kind.replaceAll('-', ' ')} · {job.state.replaceAll('_', ' ')} · {new Date(job.created).toLocaleString()} · {job.id.slice(0, 8)}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="secondary"
              disabled={!activeJobId || loading}
              onClick={() => activeJobId && void loadJobInspection(activeJobId)}
            >
              {loading ? 'Refreshing...' : 'Refresh graph'}
            </button>
          </div>

          {error && <p className="error">{error}</p>}

          {!jobs.length && (
            <p className="hint">Run any highlight, explainer, debate, or long-form job to inspect its live LangGraph checkpoints here, or switch to &ldquo;All 4 workflows&rdquo;.</p>
          )}

          {inspection && (
            <div className="lg-body">
              <div className="lg-meta-row">
                <span className="lg-pill">Workflow: <strong>{inspection.workflow_name ? (workflowLabels[inspection.workflow_name] || inspection.workflow_name) : 'Non-LangGraph job'}</strong></span>
                <span className={`state state-${inspection.job_state}`}>{inspection.job_state.replaceAll('_', ' ')}</span>
                <span className="lg-pill">Checkpoints: <strong>{inspection.step_count}</strong></span>
                <span className="lg-pill">Retries triggered: <strong>{inspection.retried_nodes.length}</strong></span>
              </div>

              {activeGraph ? (
                <>
                  <p className="hint">{activeGraph.description}</p>
                  <div className="lg-legend" aria-label="Node status legend">
                    <span><i className="lg-dot lg-dot-executed" />Executed</span>
                    <span><i className="lg-dot lg-dot-retried" />Self-correction retry</span>
                    <span><i className="lg-dot lg-dot-failed" />Failed</span>
                    <span><i className="lg-dot lg-dot-idle" />Not reached</span>
                  </div>
                  <GraphSvg
                    graph={activeGraph}
                    executedNodes={inspection.executed_nodes}
                    retriedNodes={inspection.retried_nodes}
                    failedNodes={inspection.failed_nodes}
                  />
                </>
              ) : (
                <p className="hint">This queue job kind ({inspection.job_kind}) does not use a LangGraph workflow.</p>
              )}

              {(inspection.report_path || inspection.checkpoint_db_path) && (
                <div className="lg-ide-files">
                  {inspection.report_path && (
                    <div className="lg-file-row">
                      <span>IDE Markdown/Mermaid report: <code>{inspection.report_path}</code></span>
                      <button type="button" className="secondary" onClick={() => void copyText(inspection.report_path, 'report path')}>
                        Copy path
                      </button>
                    </div>
                  )}
                  {inspection.checkpoint_db_path && (
                    <div className="lg-file-row">
                      <span>SQLite checkpoint DB: <code>{inspection.checkpoint_db_path}</code></span>
                      <button type="button" className="secondary" onClick={() => void copyText(inspection.checkpoint_db_path, 'checkpoint DB path')}>
                        Copy path
                      </button>
                    </div>
                  )}
                </div>
              )}

              <div className="lg-steps">
                <h3>Checkpoint execution timeline ({inspection.step_count})</h3>
                {!inspection.has_checkpoints ? (
                  <p className="hint">
                    No LangGraph SQLite checkpoints recorded yet for this job. Checkpoints appear automatically as soon as the job enters its LangGraph stage.
                  </p>
                ) : (
                  <ol className="lg-step-list">
                    {inspection.steps.map((step) => (
                      <li key={`${step.thread_id}-${step.checkpoint_id || step.step}`} className="lg-step-item">
                        <div className="lg-step-head">
                          <strong>Step {step.step}</strong>
                          <div className="lg-step-nodes">
                            {step.nodes.length ? (
                              step.nodes.map((node) => (
                                <span
                                  key={node}
                                  className={`lg-node-badge ${
                                    inspection.retried_nodes.includes(node) ? 'lg-node-badge-retry' : ''
                                  }`}
                                >
                                  {prettyNode(node)}
                                </span>
                              ))
                            ) : (
                              <span className="lg-node-badge">init</span>
                            )}
                          </div>
                          {step.timestamp && (
                            <small>{new Date(step.timestamp).toLocaleTimeString()}</small>
                          )}
                        </div>
                        {Object.keys(step.summary).length > 0 && (
                          <div className="lg-step-summary">
                            {Object.entries(step.summary).map(([key, value]) => (
                              <span key={key} className="lg-kv">
                                {key.replaceAll('_', ' ')}: <strong>{String(value)}</strong>
                              </span>
                            ))}
                          </div>
                        )}
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              {activeGraph && (
                <details className="disclosure">
                  <summary>
                    <span>Mermaid diagram source</span>
                    <small>Copy into any Markdown file or IDE Mermaid preview</small>
                  </summary>
                  <div className="disclosure-body">
                    <div className="actions compact">
                      <button type="button" className="secondary" onClick={() => void copyText(activeGraph.mermaid, 'Mermaid diagram')}>
                        Copy Mermaid
                      </button>
                    </div>
                    <pre>{activeGraph.mermaid}</pre>
                  </div>
                </details>
              )}
            </div>
          )}
        </>
      ) : (
        <div className="lg-body">
          <div className="actions compact">
            {Object.keys(catalog?.workflows || {}).map((key) => (
              <button
                key={key}
                type="button"
                className={templateKey === key ? 'primary' : 'secondary'}
                onClick={() => setTemplateKey(key)}
              >
                {workflowLabels[key] || key}
              </button>
            ))}
          </div>
          {activeGraph && (
            <>
              <p className="hint">{activeGraph.description}</p>
              <GraphSvg graph={activeGraph} executedNodes={[]} retriedNodes={[]} failedNodes={[]} />
              <details className="disclosure">
                <summary>
                  <span>Mermaid diagram source</span>
                  <small>Compiled directly from LangGraph</small>
                </summary>
                <div className="disclosure-body">
                  <div className="actions compact">
                    <button type="button" className="secondary" onClick={() => void copyText(activeGraph.mermaid, 'Mermaid diagram')}>
                      Copy Mermaid
                    </button>
                  </div>
                  <pre>{activeGraph.mermaid}</pre>
                </div>
              </details>
            </>
          )}
        </div>
      )}
    </section>
  )
}
