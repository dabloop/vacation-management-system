import { Alert, Box, Button, Paper, Stack, Tooltip, Typography, useMediaQuery, useTheme } from '@mui/material'
import { DatePicker } from '@mui/x-date-pickers/DatePicker'
import dayjs, { type Dayjs } from 'dayjs'
import { useMemo, useState } from 'react'

import { useCalendar } from '../api/queries'
import type { VacationRequest } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { EmptyState, ErrorState, LoadingRows } from '../components/states'
import { formatRange, plural, today, toIso, WEEKEND_DAYS } from '../lib/dates'
import { colors } from '../theme'

const MAX_RANGE_DAYS = 366 // same limit as the API
const NAME_COL = 170

// Muted hues so neighbouring people are easy to tell apart.
const BAR_COLORS = ['#1F6F78', '#3D5A80', '#5E7D4F', '#7A5C99', '#A0603A', '#2F6F57']

const PRESETS: { label: string; range: () => [Dayjs, Dayjs] }[] = [
  { label: 'This month', range: () => [dayjs().startOf('month'), dayjs().endOf('month').startOf('day')] },
  { label: 'Next 6 weeks', range: () => [today(), today().add(6, 'week').subtract(1, 'day')] },
  { label: 'Next 3 months', range: () => [today(), today().add(3, 'month').subtract(1, 'day')] },
]

interface Row {
  employeeId: number
  name: string
  color: string
  requests: VacationRequest[]
}

function groupByEmployee(requests: VacationRequest[]): Row[] {
  const map = new Map<number, Row>()
  for (const r of requests) {
    let row = map.get(r.employee_id)
    if (!row) {
      row = { employeeId: r.employee_id, name: r.employee_name, color: '', requests: [] }
      map.set(r.employee_id, row)
    }
    row.requests.push(r)
  }
  return [...map.values()]
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((row) => ({ ...row, color: BAR_COLORS[row.employeeId % BAR_COLORS.length] }))
}

export function CalendarPage() {
  const theme = useTheme()
  const narrow = useMediaQuery(theme.breakpoints.down('sm'))
  const [[from, to], setRange] = useState<[Dayjs, Dayjs]>(PRESETS[1].range)

  const rangeError =
    !from.isValid() || !to.isValid()
      ? 'Enter both dates.'
      : to.isBefore(from, 'day')
        ? 'The end date must be on or after the start date.'
        : to.diff(from, 'day') + 1 > MAX_RANGE_DAYS
          ? `Pick a range of ${MAX_RANGE_DAYS} days or less.`
          : null

  const { data, isPending, isError, error, refetch, isFetching } = useCalendar(
    from.isValid() ? toIso(from) : '',
    to.isValid() ? toIso(to) : '',
    !rangeError,
  )
  const rows = useMemo(() => groupByEmployee(data ?? []), [data])
  const totalDaysOff = useMemo(
    () =>
      (data ?? []).reduce((sum, r) => {
        // Count only the days inside the selected range.
        const s = dayjs(r.start_date).isBefore(from) ? from : dayjs(r.start_date)
        const e = dayjs(r.end_date).isAfter(to) ? to : dayjs(r.end_date)
        return sum + e.diff(s, 'day') + 1
      }, 0),
    [data, from, to],
  )

  return (
    <>
      <PageHeader
        title="Vacation calendar"
        subtitle={
          data && !rangeError
            ? rows.length
              ? `${rows.length} ${rows.length === 1 ? 'person' : 'people'} with approved time off, ${plural(totalDaysOff, 'day')} in total.`
              : 'Approved time off for your team.'
            : 'Approved time off for your team.'
        }
      />

      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} sx={{ alignItems: { md: 'center' } }}>
          <Stack direction="row" spacing={1.5} sx={{ flex: 1 }}>
            <DatePicker
              label="From"
              value={from}
              onChange={(v) => v && setRange([v, to])}
              format="MMM D, YYYY"
              slotProps={{ textField: { size: 'small', fullWidth: true } }}
            />
            <DatePicker
              label="To"
              value={to}
              onChange={(v) => v && setRange([from, v])}
              minDate={from}
              format="MMM D, YYYY"
              slotProps={{ textField: { size: 'small', fullWidth: true } }}
            />
          </Stack>
          <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', rowGap: 1 }}>
            {PRESETS.map((p) => (
              <Button key={p.label} size="small" variant="outlined" color="secondary" onClick={() => setRange(p.range())}>
                {p.label}
              </Button>
            ))}
          </Stack>
        </Stack>
      </Paper>

      {rangeError ? (
        <Alert severity="warning" variant="outlined">{rangeError}</Alert>
      ) : isPending ? (
        <LoadingRows rows={5} />
      ) : isError ? (
        <ErrorState message={error.message} onRetry={() => refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState
          title="Nobody is off in this range"
          body={`No approved vacations between ${formatRange(toIso(from), toIso(to))}.`}
        />
      ) : narrow ? (
        <AgendaList rows={rows} />
      ) : (
        <Box sx={{ opacity: isFetching ? 0.6 : 1, transition: 'opacity 150ms' }}>
          <Timeline rows={rows} from={from} to={to} />
        </Box>
      )}
    </>
  )
}

/** People × days grid. Weekends shaded, today outlined, one bar per approved request. */
function Timeline({ rows, from, to }: { rows: Row[]; from: Dayjs; to: Dayjs }) {
  const days = useMemo(() => {
    const n = to.diff(from, 'day') + 1
    return Array.from({ length: n }, (_, i) => from.add(i, 'day'))
  }, [from, to])
  const dense = days.length > 62
  const dayWidth = dense ? 14 : 34
  const todayIdx = days.findIndex((d) => d.isSame(today(), 'day'))

  // Month header: one cell spanning each month's days.
  const months: { label: string; span: number }[] = []
  for (const d of days) {
    const label = d.format(days.length > 31 || d.month() !== from.month() ? 'MMM YYYY' : 'MMMM YYYY')
    const last = months[months.length - 1]
    if (last && last.label === label) last.span++
    else months.push({ label, span: 1 })
  }

  const grid = { display: 'grid', gridTemplateColumns: `${NAME_COL}px repeat(${days.length}, ${dayWidth}px)` }
  const stickyName = {
    position: 'sticky' as const,
    left: 0,
    zIndex: 2,
    bgcolor: 'background.paper',
    borderRight: `1px solid ${colors.line}`,
  }
  const columnStart = (d: Dayjs) => Math.max(0, d.diff(from, 'day')) + 2 // +1 for 1-based, +1 for the name column

  return (
    <Paper variant="outlined" sx={{ overflowX: 'auto' }} role="region" aria-label="Vacation timeline" tabIndex={0}>
      <Box sx={{ minWidth: NAME_COL + days.length * dayWidth, position: 'relative' }}>
        {/* Month row */}
        <Box sx={{ ...grid, borderBottom: `1px solid ${colors.line}` }}>
          <Box sx={{ ...stickyName, gridRow: 'span 2', display: 'flex', alignItems: 'flex-end', px: 2, pb: 1 }}>
            <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>Team member</Typography>
          </Box>
          {months.map((m, i) => (
            <Box
              key={i}
              sx={{ gridColumn: `span ${m.span}`, px: 1, py: 0.75, borderLeft: i ? `1px solid ${colors.line}` : 0, overflow: 'hidden' }}
            >
              <Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>{m.span * dayWidth > 60 ? m.label : ''}</Typography>
            </Box>
          ))}
          {/* Day numbers */}
          {days.map((d, i) => {
            const weekend = WEEKEND_DAYS.has(d.day())
            return (
              <Box
                key={i}
                sx={{
                  textAlign: 'center',
                  py: 0.5,
                  bgcolor: weekend ? '#EEF2F2' : undefined,
                  color: i === todayIdx ? colors.lagoon : 'text.secondary',
                  fontWeight: i === todayIdx ? 700 : 400,
                  fontSize: '0.72rem',
                  lineHeight: 1.3,
                }}
              >
                {!dense && <div>{d.format('dd')}</div>}
                <div>{dense ? (d.date() === 1 || d.date() % 7 === 1 ? d.date() : '') : d.date()}</div>
              </Box>
            )
          })}
        </Box>

        {/* People rows */}
        {rows.map((row) => (
          <Box key={row.employeeId} sx={{ ...grid, gridTemplateRows: '44px', borderBottom: `1px solid ${colors.line}`, '&:last-child': { borderBottom: 0 } }}>
            <Box sx={{ ...stickyName, gridRow: 1, gridColumn: 1, display: 'flex', alignItems: 'center', px: 2 }}>
              <Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>{row.name}</Typography>
            </Box>
            {/* Background cells: weekends + today marker */}
            {days.map((d, i) => (
              <Box
                key={i}
                sx={{
                  gridRow: 1,
                  gridColumn: i + 2,
                  bgcolor: WEEKEND_DAYS.has(d.day()) ? '#F4F7F7' : undefined,
                  borderLeft: i === todayIdx ? `2px solid ${colors.lagoon}` : undefined,
                }}
              />
            ))}
            {/* Bars, clipped to the visible range */}
            {row.requests.map((r) => {
              const s = dayjs(r.start_date)
              const e = dayjs(r.end_date)
              const startCol = columnStart(s)
              const endCol = Math.min(days.length - 1, e.diff(from, 'day')) + 3 // exclusive grid line
              const clippedLeft = s.isBefore(from, 'day')
              const clippedRight = e.isAfter(to, 'day')
              return (
                <Tooltip
                  key={r.id}
                  title={
                    <>
                      <strong>{formatRange(r.start_date, r.end_date)}</strong> ({plural(r.days, 'day')})
                      {r.notes && <div>{r.notes}</div>}
                    </>
                  }
                >
                  <Box
                    tabIndex={0}
                    aria-label={`${row.name}: ${formatRange(r.start_date, r.end_date)}`}
                    sx={{
                      gridRow: 1,
                      gridColumn: `${startCol} / ${endCol}`,
                      alignSelf: 'center',
                      height: 26,
                      mx: '2px',
                      zIndex: 1,
                      bgcolor: row.color,
                      color: '#fff',
                      borderRadius: '7px',
                      borderTopLeftRadius: clippedLeft ? 0 : undefined,
                      borderBottomLeftRadius: clippedLeft ? 0 : undefined,
                      borderTopRightRadius: clippedRight ? 0 : undefined,
                      borderBottomRightRadius: clippedRight ? 0 : undefined,
                      px: 1,
                      display: 'flex',
                      alignItems: 'center',
                      overflow: 'hidden',
                      cursor: 'default',
                      '&:focus-visible': { outline: `2px solid ${colors.ink}`, outlineOffset: 2 },
                    }}
                  >
                    <Typography variant="caption" noWrap sx={{ fontWeight: 600 }}>
                      {(endCol - startCol) * dayWidth > 70 ? plural(r.days, 'day') : ''}
                    </Typography>
                  </Box>
                </Tooltip>
              )
            })}
          </Box>
        ))}
      </Box>
    </Paper>
  )
}

/** Phone layout: the same data as a list, since a day grid doesn't fit. */
function AgendaList({ rows }: { rows: Row[] }) {
  return (
    <Paper variant="outlined" component="ul" sx={{ listStyle: 'none', m: 0, p: 0 }}>
      {rows.map((row, i) => (
        <Box component="li" key={row.employeeId} sx={{ p: 2, borderTop: i ? `1px solid ${colors.line}` : 0 }}>
          <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 0.75 }}>
            <Box sx={{ width: 10, height: 10, borderRadius: '3px', bgcolor: row.color }} />
            <Typography sx={{ fontWeight: 600 }}>{row.name}</Typography>
          </Stack>
          {row.requests.map((r) => (
            <Typography key={r.id} variant="body2" color="text.secondary">
              {formatRange(r.start_date, r.end_date)} ({plural(r.days, 'day')})
            </Typography>
          ))}
        </Box>
      ))}
    </Paper>
  )
}
