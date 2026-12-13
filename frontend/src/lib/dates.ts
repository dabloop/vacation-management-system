import dayjs, { type Dayjs } from 'dayjs'
import relativeTime from 'dayjs/plugin/relativeTime'

dayjs.extend(relativeTime)

export const ISO = 'YYYY-MM-DD'

/** Israeli work week: Friday (5) and Saturday (6) are the weekend. */
export const WEEKEND_DAYS = new Set([5, 6])

export const toIso = (d: Dayjs) => d.format(ISO)
export const today = () => dayjs().startOf('day')

/** "Dec 14 – 18, 2026", "Dec 30, 2026 – Jan 2, 2027", or "Mon, Dec 14, 2026". */
export function formatRange(startIso: string, endIso: string): string {
  const s = dayjs(startIso)
  const e = dayjs(endIso)
  if (s.isSame(e, 'day')) return s.format('ddd, MMM D, YYYY')
  if (s.year() !== e.year()) return `${s.format('MMM D, YYYY')} – ${e.format('MMM D, YYYY')}`
  if (s.month() !== e.month()) return `${s.format('MMM D')} – ${e.format('MMM D, YYYY')}`
  return `${s.format('MMM D')} – ${e.format('D, YYYY')}`
}

export const formatDay = (iso: string) => dayjs(iso).format('MMM D, YYYY')
export const fromNow = (iso: string) => dayjs(iso).fromNow()

/** Inclusive day count and how many of those days fall on the weekend. */
export function countDays(start: Dayjs, end: Dayjs): { total: number; weekend: number } {
  const total = end.diff(start, 'day') + 1
  let weekend = 0
  for (let i = 0; i < total; i++) if (WEEKEND_DAYS.has(start.add(i, 'day').day())) weekend++
  return { total, weekend }
}

export function rangesOverlap(aStart: string, aEnd: string, bStart: string, bEnd: string) {
  // ISO dates compare correctly as strings.
  return aStart <= bEnd && aEnd >= bStart
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`
