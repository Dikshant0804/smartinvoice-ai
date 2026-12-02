import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Clock, FileText, Hash } from 'lucide-react'
import { api } from '../api'
import DecisionPanel from '../components/DecisionPanel.jsx'
import RunTabs from '../components/RunTabs.jsx'
import StageTimeline from '../components/StageTimeline.jsx'
import { Card, DecisionPill, Empty } from '../components/ui.jsx'
import { dateTime, duration } from '../format'

/** Live run state: Server-Sent Events, with polling as a fallback if the stream drops. */
function useRunStream(id) {
  const [run, setRun] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let es
    let poll
    let finished = false
    setRun(null)
    setError(null)

    const startPolling = () => {
      if (poll) return
      poll = setInterval(async () => {
        try {
          const r = await api.run(id)
          setRun(r)
          if (r.status === 'completed' || r.status === 'error') clearInterval(poll)
        } catch (e) {
          setError(e.message)
          clearInterval(poll)
        }
      }, 600)
    }

    es = new EventSource(api.eventsUrl(id))
    es.onmessage = (e) => setRun(JSON.parse(e.data))
    es.addEventListener('done', () => { finished = true; es.close() })
    es.addEventListener('missing', () => { finished = true; es.close(); setError('Run not found') })
    es.onerror = () => {
      es.close()
      if (!finished) startPolling()
    }
    return () => {
      finished = true
      es?.close()
      clearInterval(poll)
    }
  }, [id])

  return [run, setRun, error]
}

export default function RunPage() {
  const { id } = useParams()
  const [run, setRun, error] = useRunStream(id)

  if (error) return <div className="page"><Empty title={error}><Link to="/">Back to processing</Link></Empty></div>
  if (!run) return <div className="page"><p className="muted">Connecting to run {id}…</p></div>

  const running = run.status === 'queued' || run.status === 'running'
  return (
    <div className="page">
      <Link to="/" className="back"><ArrowLeft size={15} /> Process another invoice</Link>
      <header className="page-head run-head">
        <div>
          <h1 className="run-title"><FileText size={22} /> {run.filename}</h1>
          <div className="run-meta muted small">
            <span><Hash size={13} /> run {run.id}</span>
            <span><Clock size={13} /> {dateTime(run.created_at)}</span>
            <span>source: {run.source}</span>
            {!running && (
              <span title={`Wall-clock ${duration(run.wall_ms)}: the live view adds a short pause per stage so it can be followed`}>
                processing time {duration(run.duration_ms)}
              </span>
            )}
          </div>
        </div>
        <DecisionPill status={run.final_status} running={running} reviewed={!!run.review} />
      </header>

      <div className="run-grid">
        <Card title="Live run" subtitle="Each stage reports what it did and which checks it ran." className="timeline-card">
          <StageTimeline run={run} />
        </Card>
        <div className="decision-col">
          <DecisionPanel run={run} onReviewed={setRun} />
        </div>
      </div>

      {!running && <RunTabs run={run} />}
    </div>
  )
}
