import { describe, expect, it } from 'vitest'
import { formatTimecode, parseTimecode } from './timecode'

describe('timecode utilities', () => {
  it('formats seconds as hh:mm:ss with optional tenths', () => {
    expect(formatTimecode(0)).toBe('00:00:00')
    expect(formatTimecode(30)).toBe('00:00:30')
    expect(formatTimecode(621)).toBe('00:10:21')
    expect(formatTimecode(3930)).toBe('01:05:30')
    expect(formatTimecode(621.5)).toBe('00:10:21.5')
  })

  it('parses mm:ss, hh:mm:ss, and plain seconds', () => {
    expect(parseTimecode('10:21')).toBe(621)
    expect(parseTimecode('00:10:21')).toBe(621)
    expect(parseTimecode('1:05:30')).toBe(3930)
    expect(parseTimecode('10:21.5')).toBe(621.5)
    expect(parseTimecode('621')).toBe(621)
  })

  it('rejects malformed or out-of-range timecodes', () => {
    expect(parseTimecode('')).toBeNull()
    expect(parseTimecode('10:')).toBeNull()
    expect(parseTimecode('10:60')).toBeNull()
    expect(parseTimecode('1:65:00')).toBeNull()
    expect(parseTimecode('-5')).toBeNull()
    expect(parseTimecode('abc')).toBeNull()
  })
})
