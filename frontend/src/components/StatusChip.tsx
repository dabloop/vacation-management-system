import { Box } from '@mui/material'

import type { RequestStatus } from '../api/types'
import { colors } from '../theme'

const LABEL: Record<RequestStatus, string> = {
  pending: 'Pending',
  approved: 'Approved',
  rejected: 'Rejected',
}

export function StatusChip({ status }: { status: RequestStatus }) {
  const c = colors[status]
  return (
    <Box
      component="span"
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 0.75,
        px: 1.25,
        py: 0.25,
        borderRadius: 999,
        bgcolor: c.bg,
        color: c.fg,
        fontSize: '0.8rem',
        fontWeight: 600,
        whiteSpace: 'nowrap',
      }}
    >
      <Box component="span" sx={{ width: 7, height: 7, borderRadius: '50%', bgcolor: c.solid }} />
      {LABEL[status]}
    </Box>
  )
}
