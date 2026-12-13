import {
  Avatar,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Stack,
  Tab,
  Tabs,
  Tooltip,
  Typography,
} from '@mui/material'
import { useMemo, useState } from 'react'

import { ApiError } from '../api/client'
import { useAllRequests, useDecideRequest } from '../api/queries'
import type { RequestStatus, VacationRequest } from '../api/types'
import { initials } from '../components/AppLayout'
import { PageHeader } from '../components/PageHeader'
import { Notes, RequestTable, type Column } from '../components/RequestTable'
import { EmptyState, ErrorState, LoadingRows } from '../components/states'
import { StatusChip } from '../components/StatusChip'
import { useToast } from '../components/Toast'
import { formatDay, formatRange, plural, rangesOverlap } from '../lib/dates'
import { colors } from '../theme'

type Filter = 'all' | RequestStatus

/** Approved colleagues who are already off during this request: context for the decision. */
function alreadyOff(req: VacationRequest, all: VacationRequest[]) {
  return all.filter(
    (o) =>
      o.status === 'approved' &&
      o.employee_id !== req.employee_id &&
      rangesOverlap(o.start_date, o.end_date, req.start_date, req.end_date),
  )
}

export function ManageRequestsPage() {
  const { data, isPending, isError, error, refetch } = useAllRequests()
  const decide = useDecideRequest()
  const toast = useToast()
  const [filter, setFilter] = useState<Filter>('pending')
  const [confirmReject, setConfirmReject] = useState<VacationRequest | null>(null)

  const all = useMemo(() => data ?? [], [data])
  const counts = useMemo(() => {
    const c = { all: 0, pending: 0, approved: 0, rejected: 0 }
    for (const r of all) {
      c.all++
      c[r.status]++
    }
    return c
  }, [all])

  // Pending: oldest first (first come, first served). Others: newest first (API order).
  const rows = useMemo(() => {
    const filtered = all.filter((r) => filter === 'all' || r.status === filter)
    return filter === 'pending' ? [...filtered].reverse() : filtered
  }, [all, filter])

  const run = (req: VacationRequest, decision: 'approve' | 'reject') => {
    decide.mutate(
      { id: req.id, decision },
      {
        onSuccess: () =>
          toast.success(`${decision === 'approve' ? 'Approved' : 'Rejected'} ${req.employee_name}'s request`),
        // 409 = another manager decided it first. The list refreshes on its own.
        onError: (err) => toast.error(err instanceof ApiError ? err.message : 'Could not save the decision'),
        onSettled: () => setConfirmReject(null),
      },
    )
  }

  const busyId = decide.isPending ? decide.variables?.id : undefined

  const columns: Column[] = [
    {
      key: 'employee',
      header: 'Employee',
      mobileLabel: false,
      render: (r) => (
        <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
          <Avatar sx={{ width: 32, height: 32, fontSize: '0.8rem', bgcolor: colors.ink }}>
            {initials(r.employee_name)}
          </Avatar>
          <Typography sx={{ fontWeight: 600 }}>{r.employee_name}</Typography>
        </Stack>
      ),
    },
    {
      key: 'dates',
      header: 'Dates',
      render: (r) => {
        const others = r.status === 'pending' ? alreadyOff(r, all) : []
        return (
          <Box>
            <Typography variant="body2" sx={{ fontWeight: 600, whiteSpace: 'nowrap' }}>
              {formatRange(r.start_date, r.end_date)}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {plural(r.days, 'day')}
            </Typography>
            {others.length > 0 && (
              <Tooltip title={`Also off: ${others.map((o) => o.employee_name).join(', ')}`}>
                <Typography variant="body2" sx={{ color: colors.pending.fg, cursor: 'help' }}>
                  {plural(others.length, 'colleague')} already off
                </Typography>
              </Tooltip>
            )}
          </Box>
        )
      },
    },
    { key: 'notes', header: 'Notes', render: (r) => <Notes text={r.notes} /> },
    {
      key: 'submitted',
      header: 'Submitted',
      width: 130,
      render: (r) => <Typography variant="body2" color="text.secondary">{formatDay(r.created_at)}</Typography>,
    },
    {
      key: 'decision',
      header: 'Decision',
      align: 'right',
      width: 220,
      render: (r) =>
        r.status === 'pending' ? (
          <Stack direction="row" spacing={1} sx={{ justifyContent: { xs: 'flex-start', md: 'flex-end' } }}>
            <Button
              size="small"
              variant="outlined"
              color="error"
              disabled={busyId === r.id}
              onClick={() => setConfirmReject(r)}
            >
              Reject
            </Button>
            <Button
              size="small"
              variant="contained"
              color="success"
              disabled={busyId === r.id}
              onClick={() => run(r, 'approve')}
            >
              Approve
            </Button>
          </Stack>
        ) : (
          <Box sx={{ textAlign: { xs: 'left', md: 'right' } }}>
            <StatusChip status={r.status} />
            {r.decided_by_name && (
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
                by {r.decided_by_name}
              </Typography>
            )}
          </Box>
        ),
    },
  ]

  return (
    <>
      <PageHeader
        title="Requests"
        subtitle={
          counts.pending
            ? `${plural(counts.pending, 'request')} waiting for your decision.`
            : data
              ? 'You are all caught up.'
              : undefined
        }
      />

      {isPending ? (
        <LoadingRows rows={5} />
      ) : isError ? (
        <ErrorState message={error.message} onRetry={() => refetch()} />
      ) : (
        <>
          <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}>
            <Tabs value={filter} onChange={(_, v: Filter) => setFilter(v)} variant="scrollable" allowScrollButtonsMobile>
              <Tab value="pending" label={`Pending (${counts.pending})`} />
              <Tab value="approved" label={`Approved (${counts.approved})`} />
              <Tab value="rejected" label={`Rejected (${counts.rejected})`} />
              <Tab value="all" label={`All (${counts.all})`} />
            </Tabs>
          </Box>
          {rows.length === 0 ? (
            <EmptyState
              title={filter === 'pending' ? 'Nothing to review' : `No ${filter === 'all' ? '' : filter + ' '}requests`}
              body={filter === 'pending' ? 'New requests from your team will appear here.' : undefined}
            />
          ) : (
            <RequestTable rows={rows} columns={columns} label="Team vacation requests" />
          )}
        </>
      )}

      <Dialog open={Boolean(confirmReject)} onClose={() => setConfirmReject(null)} maxWidth="xs" fullWidth>
        <DialogTitle>Reject this request?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            {confirmReject &&
              `${confirmReject.employee_name} asked for ${formatRange(confirmReject.start_date, confirmReject.end_date)}. They will be notified, and they can submit a new request for these dates.`}
          </DialogContentText>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button color="inherit" onClick={() => setConfirmReject(null)}>Cancel</Button>
          <Button
            color="error"
            variant="contained"
            disabled={decide.isPending}
            onClick={() => confirmReject && run(confirmReject, 'reject')}
          >
            Reject request
          </Button>
        </DialogActions>
      </Dialog>
    </>
  )
}
