import { Box, CircularProgress } from '@mui/material'
import { Navigate, Outlet, useLocation } from 'react-router'

import type { Role } from '../api/types'
import { useAuth } from './AuthContext'

export function homePathFor(role: Role) {
  return role === 'manager' ? '/requests' : '/my-requests'
}

/** Signed-in users only. UX convenience: the API enforces access on its own. */
export function RequireAuth() {
  const { user, initializing } = useAuth()
  const location = useLocation()

  if (initializing) {
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', minHeight: '100vh' }}>
        <CircularProgress aria-label="Loading" />
      </Box>
    )
  }
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return <Outlet />
}

/** Wrong role: send them to their own home page instead of a dead end. */
export function RequireRole({ role }: { role: Role }) {
  const { user } = useAuth()
  if (!user) return null
  if (user.role !== role) return <Navigate to={homePathFor(user.role)} replace />
  return <Outlet />
}

export function HomeRedirect() {
  const { user } = useAuth()
  return user ? <Navigate to={homePathFor(user.role)} replace /> : <Navigate to="/login" replace />
}
