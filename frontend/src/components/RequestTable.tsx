// Responsive list of requests: a table on desktop, stacked rows on phones.
// Columns are configurable so the employee and manager pages share it.

import {
  Box,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material'
import type { ReactNode } from 'react'

import type { VacationRequest } from '../api/types'

export interface Column {
  key: string
  header: string
  render: (r: VacationRequest) => ReactNode
  align?: 'left' | 'right'
  width?: number | string
  /** Hide this column's label in the mobile layout (e.g. for the primary line). */
  mobileLabel?: false
}

export function RequestTable({ rows, columns, label }: { rows: VacationRequest[]; columns: Column[]; label: string }) {
  const theme = useTheme()
  const mobile = useMediaQuery(theme.breakpoints.down('md'))

  if (mobile) {
    return (
      <Paper variant="outlined" component="ul" aria-label={label} sx={{ listStyle: 'none', m: 0, p: 0 }}>
        {rows.map((r, i) => (
          <Box component="li" key={r.id} sx={{ p: 2, borderTop: i ? 1 : 0, borderColor: 'divider' }}>
            <Stack spacing={1}>
              {columns.map((c) => (
                <Box key={c.key} sx={{ display: 'flex', gap: 2, alignItems: 'baseline' }}>
                  {c.mobileLabel !== false && (
                    <Typography variant="body2" color="text.secondary" sx={{ width: 90, flexShrink: 0 }}>
                      {c.header}
                    </Typography>
                  )}
                  <Box sx={{ minWidth: 0, flex: 1 }}>{c.render(r)}</Box>
                </Box>
              ))}
            </Stack>
          </Box>
        ))}
      </Paper>
    )
  }

  return (
    <TableContainer component={Paper} variant="outlined">
      <Table aria-label={label}>
        <TableHead>
          <TableRow>
            {columns.map((c) => (
              <TableCell key={c.key} align={c.align} sx={{ width: c.width }}>{c.header}</TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((r) => (
            <TableRow key={r.id} hover sx={{ '&:last-child td': { borderBottom: 0 } }}>
              {columns.map((c) => (
                <TableCell key={c.key} align={c.align}>{c.render(r)}</TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

export function Notes({ text }: { text: string | null }) {
  if (!text) return <Typography variant="body2" color="text.disabled">No notes</Typography>
  return (
    <Typography variant="body2" sx={{ maxWidth: 340, overflowWrap: 'anywhere' }} title={text}>
      {text}
    </Typography>
  )
}
