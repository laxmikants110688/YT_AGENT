import { useState } from 'react'

interface Props {
  children: React.ReactNode
  className?: string
}

export function SafeZonePreview({ children, className = '' }: Props) {
  const [visible, setVisible] = useState(true)
  return (
    <div className={`safe-zone-wrap ${className}`}>
      <div className="safe-zone-media">{children}</div>
      {visible && <div className="safe-zone-overlay" aria-hidden="true">
        <div className="safe-zone-title">Title &amp; channel UI</div>
        <div className="safe-zone-actions">Like<br />Comment<br />Share</div>
        <div className="safe-zone-bottom">Bottom navigation</div>
      </div>}
      <label className="inline-check safe-zone-toggle">
        <input type="checkbox" checked={visible} onChange={(event) => setVisible(event.target.checked)} />
        Show YouTube Shorts safe zones
      </label>
    </div>
  )
}
