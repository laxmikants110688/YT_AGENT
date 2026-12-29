import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'

interface Props {
  jobId: string
  live: boolean
}

export function JobLog({ jobId, live }: Props) {
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const pre = useRef<HTMLPreElement>(null)
  const follow = useRef(true)

  useEffect(() => {
    if (!open) return
    const load = async () => {
      const controller = new AbortController()
      try {
        const result = await api.jobLog(jobId, controller.signal)
        setText(result.log || '')
        window.requestAnimationFrame(() => {
          if (follow.current && pre.current) pre.current.scrollTop = pre.current.scrollHeight
        })
      } catch {
        setText('Log unavailable.')
      }
      return () => controller.abort()
    }
    void load()
    if (!live) return
    const timer = window.setInterval(() => void load(), 2000)
    return () => window.clearInterval(timer)
  }, [jobId, live, open])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      pre.current?.focus()
      const range = document.createRange()
      if (pre.current) range.selectNodeContents(pre.current)
      const selection = window.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
    }
  }

  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{live ? 'View live log' : 'View log'}</summary>
      <div className="actions compact">
        <button type="button" className="secondary" onClick={() => void copy()}>Copy log</button>
        <button type="button" className="secondary" onClick={() => {
          follow.current = true
          if (pre.current) pre.current.scrollTop = pre.current.scrollHeight
        }}>Jump to latest</button>
      </div>
      <pre
        className="job-log"
        ref={pre}
        tabIndex={0}
        onScroll={() => {
          if (!pre.current) return
          const element = pre.current
          follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 24
        }}
      >{text || 'Loading log...'}</pre>
    </details>
  )
}
