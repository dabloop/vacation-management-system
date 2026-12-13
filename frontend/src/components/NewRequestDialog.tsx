import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  TextField,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material'
import { DatePicker } from '@mui/x-date-pickers/DatePicker'
import type { Dayjs } from 'dayjs'
import { useState } from 'react'

import { ApiError } from '../api/client'
import { useCreateRequest } from '../api/queries'
import { countDays, plural, toIso, today } from '../lib/dates'
import { useToast } from './Toast'

const NOTES_MAX = 500

export function NewRequestDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const theme = useTheme()
  const fullScreen = useMediaQuery(theme.breakpoints.down('sm'))
  const create = useCreateRequest()
  const toast = useToast()

  const [start, setStart] = useState<Dayjs | null>(null)
  const [end, setEnd] = useState<Dayjs | null>(null)
  const [notes, setNotes] = useState('')
  const [serverError, setServerError] = useState<string | null>(null)

  const reset = () => {
    setStart(null)
    setEnd(null)
    setNotes('')
    setServerError(null)
    create.reset()
  }
  const close = () => {
    onClose()
    reset()
  }

  // Client-side checks mirror the server rules for instant feedback.
  // The server still validates everything: never trust the client.
  const startInPast = start?.isBefore(today(), 'day') ?? false
  const endBeforeStart = start && end ? end.isBefore(start, 'day') : false
  const valid = Boolean(start?.isValid() && end?.isValid()) && !startInPast && !endBeforeStart
  const counts = valid && start && end ? countDays(start, end) : null

  const submit = () => {
    if (!valid || !start || !end) return
    setServerError(null)
    create.mutate(
      { start_date: toIso(start), end_date: toIso(end), notes: notes.trim() || null },
      {
        onSuccess: () => {
          toast.success('Request submitted. Your manager will review it.')
          close()
        },
        onError: (err) => setServerError(err instanceof ApiError ? err.message : 'Could not submit the request.'),
      },
    )
  }

  return (
    <Dialog open={open} onClose={close} fullScreen={fullScreen} fullWidth maxWidth="sm">
      <DialogTitle sx={{ pb: 1 }}>
        <Typography variant="h5" component="span">Request time off</Typography>
      </DialogTitle>
      <DialogContent>
        <Stack spacing={2.5} sx={{ pt: 1 }}>
          {serverError && <Alert severity="error">{serverError}</Alert>}
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <DatePicker
              label="First day off"
              value={start}
              onChange={(v) => {
                setStart(v)
                if (v && end && end.isBefore(v, 'day')) setEnd(v)
              }}
              minDate={today()}
              disablePast
              format="MMM D, YYYY"
              slotProps={{
                textField: {
                  fullWidth: true,
                  required: true,
                  error: startInPast,
                  helperText: startInPast ? 'Pick today or a later date' : ' ',
                },
              }}
            />
            <DatePicker
              label="Last day off"
              value={end}
              onChange={setEnd}
              minDate={start ?? today()}
              referenceDate={start ?? undefined}
              format="MMM D, YYYY"
              slotProps={{
                textField: {
                  fullWidth: true,
                  required: true,
                  error: endBeforeStart,
                  helperText: endBeforeStart ? 'Must be on or after the first day' : ' ',
                },
              }}
            />
          </Stack>

          <Box sx={{ minHeight: 24 }}>
            {counts && (
              <Typography color="text.secondary">
                {plural(counts.total, 'day')} off
                {counts.weekend > 0 && `, including ${plural(counts.weekend, 'weekend day')}`}
              </Typography>
            )}
          </Box>

          <TextField
            label="Notes for your manager"
            placeholder="Optional, e.g. a family event or coverage plans"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            multiline
            minRows={3}
            fullWidth
            slotProps={{ htmlInput: { maxLength: NOTES_MAX } }}
            helperText={`${notes.length}/${NOTES_MAX}`}
          />
        </Stack>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2.5 }}>
        <Button onClick={close} color="inherit">Cancel</Button>
        <Button variant="contained" onClick={submit} disabled={!valid || create.isPending}>
          {create.isPending ? 'Submitting…' : 'Submit request'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}
