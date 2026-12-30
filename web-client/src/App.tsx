import { useCallback, useEffect, useState } from 'react'
import { api } from './api/client'
import type { AnalyticsLearningStatus, AnalyticsModelStatus, TasteModelStatus } from './api/types'
import { CreatePanel } from './components/CreatePanel'
import { LibraryPanel } from './components/LibraryPanel'
import { MontagePanel } from './components/MontagePanel'
import { HowToPanel } from './components/HowToPanel'
import { LiveTipsBanner } from './components/LiveTipsBanner'
import { LangGraphPanel } from './components/LangGraphPanel'
import { QueuePanel } from './components/QueuePanel'
import { ResearchPanel } from './components/ResearchPanel'
import { SystemPanel } from './components/SystemPanel'
import { RoadmapToolsPanel } from './components/RoadmapToolsPanel'
import { CreatorOSPanel } from './components/CreatorOSPanel'
import { ManualClippingPanel } from './components/ManualClippingPanel'
import { useWorkspacePolling } from './hooks/usePolling'

type Notice = { message: string; isError: boolean } | null

export default function App() {
  const { jobs, videos, loading, error, refresh } = useWorkspacePolling()
  const [notice, setNotice] = useState<Notice>(null)
  const [taste, setTaste] = useState<TasteModelStatus | null>(null)
  const [analytics, setAnalytics] = useState<AnalyticsModelStatus | null>(null)
  const [learning, setLearning] = useState<AnalyticsLearningStatus | null>(null)
  const [analyticsBusy, setAnalyticsBusy] = useState(false)
  const [selectedGraphJobId, setSelectedGraphJobId] = useState<string | null>(null)
  const notify = useCallback((message: string, isError = false) => {
    setNotice({ message, isError })
  }, [])

  const inspectJobLangGraph = useCallback((jobId: string) => {
    setSelectedGraphJobId(jobId)
    document.getElementById('langgraph')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [])

  useEffect(() => {
    if (error) window.setTimeout(() => notify(error, true), 0)
  }, [error, notify])

  const refreshStatuses = useCallback(async () => {
    try {
      const [tasteResult, analyticsResult, learningResult] = await Promise.all([
        api.tasteStatus(), api.analyticsStatus(), api.analyticsLearning(),
      ])
      setTaste(tasteResult)
      setAnalytics(analyticsResult)
      setLearning(learningResult)
    } catch {
      // Core queue and library polling remains available when optional model data is absent.
    }
  }, [])

  useEffect(() => {
    const initial = window.setTimeout(() => void refreshStatuses(), 0)
    const timer = window.setInterval(() => void refreshStatuses(), 12000)
    return () => {
      window.clearTimeout(initial)
      window.clearInterval(timer)
    }
  }, [refreshStatuses])

  const active = jobs.filter((job) => ['queued', 'running', 'cancelling'].includes(job.state)).length
  const reviewing = jobs.filter((job) => job.state === 'awaiting_review').length

  const toggleAnalytics = async () => {
    if (!learning) return
    setAnalyticsBusy(true)
    const enabled = ['starting', 'collecting', 'waiting', 'failed'].includes(learning.state)
    try {
      setLearning(await api.setAnalyticsLearning(enabled ? 'stop' : 'start'))
      notify(enabled ? 'Analytics learning disabled.' : 'Analytics learning enabled for future highlights.')
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not change analytics learning.', true)
    } finally {
      setAnalyticsBusy(false)
    }
  }

  return (
    <>
      <a className="skip-link" href="#create">Skip to create</a>
      <header className="site-header"><div className="header-inner">
        <a className="brand" href="#top" aria-label="Shorts Studio home"><span className="brand-mark" aria-hidden="true">S</span><span>Shorts Studio<small>CREATOR WORKSPACE</small></span></a>
        <nav aria-label="Studio sections"><a href="#research">Discover</a><a href="#creator-os">Creator OS</a><a href="#manual-clipping">Manual clip</a><a href="#create">Create</a><a href="#queue">Queue</a><a href="#langgraph">LangGraph</a><a href="#montage">Montage</a><a href="#library">Library</a><a href="#storage">Storage</a><a href="#how-to">How to</a></nav>
        <span className="badge"><span className="status-dot" aria-hidden="true" />Local workspace</span>
      </div></header>
      <LiveTipsBanner jobs={jobs} videoCount={videos.length} />
      <main id="top">
        {notice && <div id="notice" className={notice.isError ? 'error' : ''} role={notice.isError ? 'alert' : 'status'}>{notice.message}</div>}
        <section className="workspace-intro"><div><p className="eyebrow">YOUR CREATIVE WORKSPACE</p><h1>Make moments worth sharing.</h1><p>Turn gameplay into Shorts, review the results, and publish when you’re ready.</p></div>
          <div className="overview" aria-label="Workspace overview">
            <a href="#queue"><strong>{loading ? '—' : active}</strong><span>Active (recent)</span></a>
            <a href="#queue"><strong>{loading ? '—' : reviewing}</strong><span>Review (recent)</span></a>
            <a href="#library"><strong>{loading ? '—' : videos.length}</strong><span>Library videos</span></a>
          </div>
        </section>
        <ResearchPanel notify={notify} />
        <ManualClippingPanel refresh={refresh} notify={notify} />
        <CreatePanel videos={videos} refresh={refresh} notify={notify} />
        <QueuePanel jobs={jobs} refresh={refresh} notify={notify} onInspectLangGraph={inspectJobLangGraph} />
        <LangGraphPanel jobs={jobs} selectedJobId={selectedGraphJobId} onSelectJob={setSelectedGraphJobId} notify={notify} />
        <MontagePanel videos={videos} refresh={refresh} notify={notify} />
        <div className="analytics-strip panel">
          <div><h2>Local learning status</h2><p className="hint">{taste?.trained ? `Taste model: ${taste.usable ? 'active' : 'not active'}${taste.ratings ? `, ${taste.ratings} ratings` : ''}.` : 'Taste model: not trained yet.'} {analytics?.usable ? `Analytics model: validated across ${analytics.clips} clips.` : 'Analytics model: not active.'}</p>{analytics?.coach_report?.map((tip) => <p className="hint" key={tip}>{tip}</p>)}</div>
          <div className="analytics-actions"><span className="hint" role="status">{learning?.error || (learning ? `Analytics learning: ${learning.state}` : 'Analytics learning: status unavailable')}</span><button type="button" className="secondary" disabled={!learning || analyticsBusy} onClick={() => void toggleAnalytics()}>{analyticsBusy ? 'Updating...' : learning && ['starting', 'collecting', 'waiting', 'failed'].includes(learning.state) ? 'Disable analytics learning' : 'Enable analytics learning'}</button></div>
        </div>
        <LibraryPanel videos={videos} refresh={refresh} notify={notify} />
        <CreatorOSPanel videos={videos} refresh={refresh} notify={notify} />
        <SystemPanel notify={notify} />
        <RoadmapToolsPanel videos={videos} notify={notify} />
        <HowToPanel />
      </main>
    </>
  )
}
