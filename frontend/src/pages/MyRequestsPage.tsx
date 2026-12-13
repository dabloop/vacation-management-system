import AddRoundedIcon from '@mui/icons-material/AddRounded'
import { Box, Button, Tab, Tabs, Typography } from '@mui/material'
import dayjs from 'dayjs'
import { useMemo, useState } from 'react'

import { useMyRequests } from '../api/queries'
import type { RequestStatus, VacationRequest } from '../api/types'
import { NewRequestDialog } from '../components/NewRequestDialog'
import { PageHeader } from '../components/PageHeader'
import { Notes, RequestTable, type Column } from '../components/RequestTable'
import { EmptyState, ErrorState, LoadingRows } from '../components/states'
import { StatusChip } from '../components/StatusChip'
import { formatDay, formatRange, plural } from '../lib/dates'

type Filter = 'all' | RequestStatus

const columns: Column[] = [
  {
    key: 'dates',
    header: 'Dates',
    mobileLabel: false,
    render: (r) => <Typography sx={{ fontWeight: 600 }}>{formatRange(r.start_date, r.end_date)}</Typography>,
  },
  { key: 'days', header: 'Days', render: (r) => r.days, width: 70 },
  { key: 'notes', header: 'Notes', render: (r) => <Notes text={r.notes} /> },
  { key: 'status', header: 'Status', render: (r) => <StatusChip status={r.status} />, width: 130 },
  {
    key: 'activity',
    header: 'Last update',
    width: 200,
    render: (r) => (
      <Typography variant="body2" color="text.secondary">
        {r.decided_at
          ? `${r.status === 'approved' ? 'Approved' : 'Rejected'} by ${r.decided_by_name ?? 'a manager'} on ${formatDay(r.decided_at)}`
          : `Submitted ${formatDay(r.created_at)}`}
      </Typography>
    ),
  },
]

function summary(requests: VacationRequest[]) {
  const year = dayjs().year()
  const approvedDays = requests
    .filter((r) => r.status === 'approved' && dayjs(r.start_date).year() === year)
    .reduce((sum, r) => sum + r.days, 0)
  const pending = requests.filter((r) => r.status === 'pending').length
  const parts = [`${plural(approvedDays, 'day')} approved in ${year}`]
  if (pending) parts.push(`${pending} waiting for a decision`)
  return parts.join(', ') + '.'
}

export function MyRequestsPage() {
  const { data, isPending, isError, error, refetch } = useMyRequests()
  const [filter, setFilter] = useState<Filter>('all')
  const [dialogOpen, setDialogOpen] = useState(false)

  const counts = useMemo(() => {
    const c = { all: 0, pending: 0, approved: 0, rejected: 0 }
    for (const r of data ?? []) {
      c.all++
      c[r.status]++
    }
    return c
  }, [data])

  const rows = (data ?? []).filter((r) => filter === 'all' || r.status === filter)
  const newButton = (
    <Button variant="contained" startIcon={<AddRoundedIcon />} onClick={() => setDialogOpen(true)}>
      Request time off
    </Button>
  )

  return (
    <>
      <PageHeader title="My requests" subtitle={data && data.length > 0 ? summary(data) : undefined} action={newButton} />

      {isPending ? (
        <LoadingRows />
      ) : isError ? (
        <ErrorState message={error.message} onRetry={() => refetch()} />
      ) : data.length === 0 ? (
        <EmptyState
          title="No requests yet"
          body="When you ask for time off, it shows up here with its status."
          action={newButton}
        />
      ) : (
        <>
          <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}>
            <Tabs value={filter} onChange={(_, v: Filter) => setFilter(v)} variant="scrollable" allowScrollButtonsMobile>
              <Tab value="all" label={`All (${counts.all})`} />
              <Tab value="pending" label={`Pending (${counts.pending})`} />
              <Tab value="approved" label={`Approved (${counts.approved})`} />
              <Tab value="rejected" label={`Rejected (${counts.rejected})`} />
            </Tabs>
          </Box>
          {rows.length === 0 ? (
            <EmptyState title={`No ${filter} requests`} />
          ) : (
            <RequestTable rows={rows} columns={columns} label="My vacation requests" />
          )}
        </>
      )}

      <NewRequestDialog open={dialogOpen} onClose={() => setDialogOpen(false)} />
    </>
  )
}
