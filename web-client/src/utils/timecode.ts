export function formatTimecode(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return '00:00:00'
  const roundedTenths = Math.round(totalSeconds * 10)
  const wholeSeconds = Math.floor(roundedTenths / 10)
  const tenths = roundedTenths % 10
  const hours = Math.floor(wholeSeconds / 3600)
  const minutes = Math.floor((wholeSeconds % 3600) / 60)
  const seconds = wholeSeconds % 60
  const base = [hours, minutes, seconds].map((part) => String(part).padStart(2, '0')).join(':')
  return tenths ? `${base}.${tenths}` : base
}

export function parseTimecode(raw: string): number | null {
  const trimmed = raw.trim()
  if (!trimmed) return null

  if (!trimmed.includes(':')) {
    if (!/^\d+(?:\.\d+)?$/.test(trimmed)) return null
    const value = Number(trimmed)
    return Number.isFinite(value) && value >= 0 ? value : null
  }

  const parts = trimmed.split(':')
  if (parts.length !== 2 && parts.length !== 3) return null

  if (parts.length === 2) {
    const [minPart, secPart] = parts
    if (!/^\d+$/.test(minPart) || !/^\d+(?:\.\d+)?$/.test(secPart)) return null
    const minutes = Number(minPart)
    const seconds = Number(secPart)
    if (!Number.isFinite(minutes) || !Number.isFinite(seconds) || seconds >= 60) return null
    return minutes * 60 + seconds
  }

  const [hourPart, minPart, secPart] = parts
  if (!/^\d+$/.test(hourPart) || !/^\d+$/.test(minPart) || !/^\d+(?:\.\d+)?$/.test(secPart)) return null
  const hours = Number(hourPart)
  const minutes = Number(minPart)
  const seconds = Number(secPart)
  if (!Number.isFinite(hours) || !Number.isFinite(minutes) || !Number.isFinite(seconds)) return null
  if (minutes >= 60 || seconds >= 60) return null
  return hours * 3600 + minutes * 60 + seconds
}
