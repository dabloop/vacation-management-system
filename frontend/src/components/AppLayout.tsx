import LogoutRoundedIcon from '@mui/icons-material/LogoutRounded'
import {
  AppBar,
  Avatar,
  Badge,
  Box,
  Button,
  Container,
  Divider,
  IconButton,
  ListItemIcon,
  Menu,
  MenuItem,
  Toolbar,
  Typography,
} from '@mui/material'
import { useState } from 'react'
import { NavLink, Outlet } from 'react-router'

import { useAllRequests, useDeductionSummary } from '../api/queries'
import { useAuth } from '../auth/AuthContext'
import { colors } from '../theme'
import { NotificationsMenu } from './NotificationsMenu'

export function initials(name: string) {
  return name.split(/\s+/).map((p) => p[0]).slice(0, 2).join('').toUpperCase()
}

export function Logo() {
  return (
    <Box component="svg" viewBox="0 0 32 32" sx={{ width: 30, height: 30, flexShrink: 0 }} aria-hidden>
      <rect width="32" height="32" rx="8" fill="rgba(255,255,255,0.08)" />
      <rect x="6" y="9" width="14" height="4" rx="2" fill={colors.lagoonLight} />
      <rect x="11" y="15" width="15" height="4" rx="2" fill="#F3F6F6" />
      <rect x="6" y="21" width="9" height="4" rx="2" fill={colors.lagoonLight} />
    </Box>
  )
}

function NavItem({ to, label, badge }: { to: string; label: string; badge?: number }) {
  return (
    <Button
      component={NavLink}
      to={to}
      color="inherit"
      sx={{
        px: 1.5,
        opacity: 0.75,
        borderRadius: 2,
        '&.active': { opacity: 1, bgcolor: 'rgba(255,255,255,0.1)' },
        '&:hover': { opacity: 1 },
      }}
    >
      <Badge badgeContent={badge} color="warning" sx={{ '& .MuiBadge-badge': { right: -10, top: 2 } }}>
        {label}
      </Badge>
    </Button>
  )
}

function ManagerNav() {
  const { data } = useAllRequests()
  const { data: deductions } = useDeductionSummary()
  const pending = data?.filter((r) => r.status === 'pending').length
  return (
    <>
      <NavItem to="/requests" label="Requests" badge={pending || undefined} />
      <NavItem to="/calendar" label="Calendar" />
      <NavItem to="/deductions" label="Deductions" badge={deductions?.failed || undefined} />
    </>
  )
}

export function AppLayout() {
  const { user, logout } = useAuth()
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null)
  if (!user) return null
  const isManager = user.role === 'manager'

  return (
    <Box sx={{ minHeight: '100vh' }}>
      <AppBar position="sticky" elevation={0} sx={{ bgcolor: colors.ink }}>
        <Toolbar sx={{ gap: { xs: 0.5, sm: 1.5 } }}>
          <Logo />
          <Typography
            variant="h6"
            sx={{ mr: { xs: 1, sm: 3 }, display: { xs: 'none', sm: 'block' }, fontSize: '1.15rem' }}
          >
            Time Off
          </Typography>
          <Box component="nav" sx={{ display: 'flex', gap: 0.5 }}>
            {isManager ? <ManagerNav /> : <NavItem to="/my-requests" label="My requests" />}
          </Box>
          <Box sx={{ flex: 1 }} />
          {!isManager && <NotificationsMenu />}
          <IconButton onClick={(e) => setMenuAnchor(e.currentTarget)} aria-label="Account menu" sx={{ p: 0.5 }}>
            <Avatar sx={{ width: 34, height: 34, fontSize: '0.85rem', bgcolor: colors.lagoon }}>
              {initials(user.full_name)}
            </Avatar>
          </IconButton>
          <Menu
            anchorEl={menuAnchor}
            open={Boolean(menuAnchor)}
            onClose={() => setMenuAnchor(null)}
            anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
            transformOrigin={{ vertical: 'top', horizontal: 'right' }}
            slotProps={{ paper: { sx: { minWidth: 220, mt: 1 } } }}
          >
            <Box sx={{ px: 2, py: 1 }}>
              <Typography sx={{ fontWeight: 600 }}>{user.full_name}</Typography>
              <Typography variant="body2" color="text.secondary">{user.email}</Typography>
              <Typography variant="body2" color="text.secondary">
                {isManager ? 'Manager' : 'Employee'}
              </Typography>
            </Box>
            <Divider />
            <MenuItem onClick={logout}>
              <ListItemIcon><LogoutRoundedIcon fontSize="small" /></ListItemIcon>
              Sign out
            </MenuItem>
          </Menu>
        </Toolbar>
      </AppBar>
      <Container maxWidth="lg" component="main" sx={{ py: { xs: 3, md: 5 } }}>
        <Outlet />
      </Container>
    </Box>
  )
}
