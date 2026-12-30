import { useEffect, useState } from 'react'
import { formatTimecode, parseTimecode } from '../utils/timecode'

interface Props {
  value: number
  min?: number
  max?: number
  ariaLabel?: string
  placeholder?: string
  onChange: (seconds: number) => void
}

export function TimecodeInput({
  value,
  min = 0,
  max,
  ariaLabel,
  placeholder = '00:00:00',
  onChange,
}: Props) {
  const [draft, setDraft] = useState(() => formatTimecode(value))
  const [focused, setFocused] = useState(false)
  const [invalid, setInvalid] = useState(false)

  useEffect(() => {
    if (!focused) {
      setDraft(formatTimecode(value))
      setInvalid(false)
    }
  }, [value, focused])

  const clamp = (seconds: number) => {
    let clamped = Math.max(min, seconds)
    if (max !== undefined) clamped = Math.min(max, clamped)
    return Math.round(clamped * 10) / 10
  }

  const commit = (raw: string) => {
    const parsed = parseTimecode(raw)
    if (parsed === null) {
      setDraft(formatTimecode(value))
      setInvalid(false)
      return
    }
    const clamped = clamp(parsed)
    onChange(clamped)
    setDraft(formatTimecode(clamped))
    setInvalid(false)
  }

  return (
    <input
      type="text"
      inputMode="numeric"
      aria-label={ariaLabel}
      aria-invalid={invalid || undefined}
      placeholder={placeholder}
      value={draft}
      onFocus={() => setFocused(true)}
      onChange={(event) => {
        const next = event.target.value
        setDraft(next)
        const parsed = parseTimecode(next)
        if (parsed === null) {
          setInvalid(next.trim().length > 0)
          return
        }
        setInvalid(false)
        onChange(clamp(parsed))
      }}
      onBlur={() => {
        setFocused(false)
        commit(draft)
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.currentTarget.blur()
        }
      }}
    />
  )
}
