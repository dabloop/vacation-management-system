import NotificationsNoneRoundedIcon from '@mui/icons-material/NotificationsNoneRounded'
import { Badge, Box, IconButton, Menu, Tooltip, Typography } from '@mui/material'
import { useState } from 'react'

import { useMarkNotificationsRead, useNotifications } from '../api/queries'
import type { AppNotification } from '../api/types'
import { fromNow } from '../lib/dates'
import { colors } from '../theme'

/** Decision notifications, written to the DB by the RabbitMQ worker. */
export function NotificationsMenu() {
  const { data = [] } = useNotifications(true)
  const markRead = useMarkNotificationsRead()
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  // Snapshot of what was unread when the menu opened, so items stay
  // highlighted while you read them even though we mark them read right away.
  const [unreadOnOpen, setUnreadOnOpen] = useState<Set<number>>(new Set())

  const unread = data.filter((n) => !n.read_at)

  const open = (el: HTMLElement) => {
    setAnchor(el)
    setUnreadOnOpen(new Set(unread.map((n) => n.id)))
    if (unread.length > 0) markRead.mutate()
  }

  return (
    <>
      <Tooltip title="Notifications">
        <IconButton
          color="inherit"
          onClick={(e) => open(e.currentTarget)}
          aria-label={unread.length ? `Notifications, ${unread.length} unread` : 'Notifications'}
        >
          <Badge badgeContent={unread.length} color="warning">
            <NotificationsNoneRoundedIcon />
          </Badge>
        </IconButton>
      </Tooltip>
      <Menu
        anchorEl={anchor}
        open={Boolean(anchor)}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{ paper: { sx: { width: 360, maxWidth: 'calc(100vw - 24px)', mt: 1 } } }}
      >
        <Box sx={{ px: 2, py: 1.25 }}>
          <Typography variant="h6">Notifications</Typography>
        </Box>
        {data.length === 0 ? (
          <Typography color="text.secondary" sx={{ px: 2, pb: 2 }}>
            You'll hear here when a manager decides on one of your requests.
          </Typography>
        ) : (
          data.map((n) => <NotificationItem key={n.id} n={n} fresh={unreadOnOpen.has(n.id)} />)
        )}
      </Menu>
    </>
  )
}

function NotificationItem({ n, fresh }: { n: AppNotification; fresh: boolean }) {
  const approved = n.message.includes(' approved')
  return (
    <Box
      sx={{
        px: 2,
        py: 1.25,
        borderTop: `1px solid ${colors.line}`,
        borderLeft: `3px solid ${fresh ? (approved ? colors.approved.solid : colors.rejected.solid) : 'transparent'}`,
        bgcolor: fresh ? '#FAFCFC' : undefined,
      }}
    >
      <Typography variant="body2">{n.message}</Typography>
      <Typography variant="caption" color="text.secondary">{fromNow(n.created_at)}</Typography>
    </Box>
  )
}
