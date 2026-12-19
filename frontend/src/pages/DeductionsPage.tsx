// Operations view of the People integration: which approved vacations haven't
// been deducted from the employee's balance, why, and a way to send one again.

import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControlLabel,
  Paper,
  Stack,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tabs,
  TextField,
  Typography,
} from '@mui/material'
import { useState } from 'react'

import { ApiError } from '../api/client'
import { useDeductions, useDeductionSummary, useRequeueDeduction } from '../api/queries'
import type { Deduction, DeductionStatus, DeductionSummary } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { EmptyState, ErrorState, LoadingRows } from '../components/states'
import { useToast } from '../components/Toast'
import { formatRange, fromNow, plural } from '../lib/dates'

const ERROR_TEXT: Record<string, string> = {
  insufficient_balance: 'Not enough vacation days left',
  employee_not_found: 'Employee not found in People',
  already_deducted: 'Already deducted under another key',
  idempotency_conflict: 'People has different data for this job',
  connection_error: 'Could not connect to People',
  timeout: 'People did not answer in time',
  unconfirmed_response: 'People did not confirm the deduction',
}

const TABS: { value: DeductionStatus; label: string; empty: string }[] = [
  { value: 'failed', label: 'Failed', empty: 'No failed deductions' },
  { value: 'pending', label: 'Waiting', empty: 'Nothing is waiting' },
  { value: 'processing', label: 'In progress', empty: 'Nothing is in progress' },
  { value: 'completed', label: 'Completed', empty: 'No completed deductions yet' },
]

function duration(seconds: number) {
  if (seconds < 60) return 'under a minute'
  if (seconds < 3600) return plural(Math.floor(seconds / 60), 'minute')
  if (seconds < 86_400) return plural(Math.floor(seconds / 3600), 'hour')
  return plural(Math.floor(seconds / 86_400), 'day')
}

function Health({ summary }: { summary: DeductionSummary }) {
  const seen = summary.worker_last_seen_seconds_ago
  const workerDown = seen === null || seen > 120
  return (
    <Stack spacing={1.5} sx={{ mb: 3 }}>
      {workerDown && (
        <Alert severity="error" variant="outlined">
          {seen === null
            ? 'The People worker has never run. Approved days are saved, but not deducted yet.'
            : `The People worker was last seen ${duration(seen)} ago. Approved days are saved, but not deducted.`}
        </Alert>
      )}
      {summary.failed > 0 && (
        <Alert severity="warning" variant="outlined">
          {plural(summary.failed, 'approved vacation')} could not be deducted from the employee's balance. The
          approval still stands: fix the cause in People, then send the deduction again.
        </Alert>
      )}
      {summary.oldest_pending_age_seconds !== null && (
        <Typography variant="body2" color="text.secondary">
          The oldest waiting deduction is {duration(summary.oldest_pending_age_seconds)} old.
          {summary.retrying > 0 &&
            ` ${plural(summary.retrying, 'deduction')} being retried, up to ${plural(summary.max_attempts, 'attempt')}.`}
        </Typography>
      )}
    </Stack>
  )
}

function RequeueDialog({ deduction, onClose }: { deduction: Deduction; onClose: () => void }) {
  const requeue = useRequeueDeduction()
  const toast = useToast()
  const [reason, setReason] = useState('')
  const [confirmed, setConfirmed] = useState(false)

  const submit = () =>
    requeue.mutate(
      { id: deduction.id, reason: reason.trim() },
      {
        onSuccess: () => {
          toast.success(`Sending ${deduction.employee_name}'s deduction again`)
          onClose()
        },
        onError: (err) => toast.error(err instanceof ApiError ? err.message : 'Could not send it again'),
      },
    )

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Send this deduction again?</DialogTitle>
      <DialogContent>
        <DialogContentText sx={{ mb: 2 }}>
          {plural(deduction.days, 'day')} for {deduction.employee_name} (
          {formatRange(deduction.start_date, deduction.end_date)}). Your name and reason are saved.
        </DialogContentText>
        <TextField
          label="Reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          slotProps={{ htmlInput: { maxLength: 500 } }}
          multiline
          minRows={2}
          fullWidth
          autoFocus
        />
        <FormControlLabel
          sx={{ mt: 1 }}
          control={<Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />}
          label="The cause has been fixed in People"
        />
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button color="inherit" onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!reason.trim() || !confirmed || requeue.isPending} onClick={submit}>
          Send again
        </Button>
      </DialogActions>
    </Dialog>
  )
}

function Progress({ d }: { d: Deduction }) {
  const problem = d.last_error_code && (ERROR_TEXT[d.last_error_code] ?? d.last_error ?? d.last_error_code)
  return (
    <>
      <Typography variant="body2" sx={{ fontWeight: problem ? 600 : 400 }}>
        {problem || (d.status === 'completed' ? 'Deducted' : 'No problems so far')}
      </Typography>
      <Typography variant="body2" color="text.secondary">
        {plural(d.attempts, 'attempt')}
        {d.status === 'pending' && d.attempts > 0 && `, next ${fromNow(d.next_attempt_at)}`}
        {d.processed_at && `, ${fromNow(d.processed_at)}`}
      </Typography>
    </>
  )
}

export function DeductionsPage() {
  const [status, setStatus] = useState<DeductionStatus>('failed')
  const [selected, setSelected] = useState<Deduction | null>(null)
  const summary = useDeductionSummary()
  const list = useDeductions(status)

  return (
    <>
      <PageHeader title="Balance deductions" subtitle="Approved vacation days sent to the People system." />
      {summary.data && <Health summary={summary.data} />}

      <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}>
        <Tabs
          value={status}
          onChange={(_, v: DeductionStatus) => setStatus(v)}
          variant="scrollable"
          allowScrollButtonsMobile
        >
          {TABS.map((t) => (
            <Tab key={t.value} value={t.value} label={summary.data ? `${t.label} (${summary.data[t.value]})` : t.label} />
          ))}
        </Tabs>
      </Box>

      {list.isPending ? (
        <LoadingRows rows={4} />
      ) : list.isError ? (
        <ErrorState message={list.error.message} onRetry={() => list.refetch()} />
      ) : list.data.length === 0 ? (
        <EmptyState title={TABS.find((t) => t.value === status)!.empty} />
      ) : (
        <TableContainer component={Paper} variant="outlined">
          <Table aria-label="Balance deductions">
            <TableHead>
              <TableRow>
                <TableCell>Employee</TableCell>
                <TableCell>Vacation</TableCell>
                <TableCell>Progress</TableCell>
                {status === 'failed' && <TableCell align="right">Action</TableCell>}
              </TableRow>
            </TableHead>
            <TableBody>
              {list.data.map((d) => (
                <TableRow key={d.id}>
                  <TableCell sx={{ fontWeight: 600 }}>{d.employee_name}</TableCell>
                  <TableCell>
                    <Typography variant="body2">{formatRange(d.start_date, d.end_date)}</Typography>
                    <Typography variant="body2" color="text.secondary">{plural(d.days, 'day')}</Typography>
                  </TableCell>
                  <TableCell><Progress d={d} /></TableCell>
                  {status === 'failed' && (
                    <TableCell align="right">
                      <Button size="small" variant="outlined" onClick={() => setSelected(d)}>Send again</Button>
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      {selected && <RequeueDialog deduction={selected} onClose={() => setSelected(null)} />}
    </>
  )
}
