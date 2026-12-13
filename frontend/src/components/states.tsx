// Loading / error / empty states shared by every page.

import { Alert, Box, Button, Paper, Skeleton, Stack, Typography } from '@mui/material'
import type { ReactNode } from 'react'

export function LoadingRows({ rows = 4 }: { rows?: number }) {
  return (
    <Paper variant="outlined" sx={{ p: 2 }} aria-busy="true" aria-label="Loading">
      <Stack spacing={1.5}>
        {Array.from({ length: rows }, (_, i) => (
          <Skeleton key={i} variant="rounded" height={44} />
        ))}
      </Stack>
    </Paper>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Alert
      severity="error"
      variant="outlined"
      action={onRetry && <Button color="inherit" size="small" onClick={onRetry}>Try again</Button>}
    >
      {message}
    </Alert>
  )
}

export function EmptyState({ title, body, action }: { title: string; body?: string; action?: ReactNode }) {
  return (
    <Paper variant="outlined" sx={{ py: 7, px: 3, textAlign: 'center' }}>
      <Box sx={{ maxWidth: 420, mx: 'auto' }}>
        <Typography variant="h6" gutterBottom>{title}</Typography>
        {body && <Typography color="text.secondary" sx={{ mb: action ? 3 : 0 }}>{body}</Typography>}
        {action}
      </Box>
    </Paper>
  )
}
