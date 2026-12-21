import { Alert, Box, Button, Paper, Stack, TextField, Typography } from '@mui/material'
import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'

import { ApiError } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { homePathFor } from '../auth/guards'
import { Logo } from '../components/AppLayout'
import { colors } from '../theme'

// Build-time settings (see DEPLOYMENT.md). Defaults keep the local experience:
// panel visible, password123. A production build can hide the panel
// (VITE_SHOW_DEMO_ACCOUNTS=false) or show the deployed demo password.
// Anything VITE_* is public: only put a password here that is meant to be public.
const DEMO_PASSWORD = import.meta.env.VITE_DEMO_PASSWORD || 'password123'
const SHOW_DEMO_ACCOUNTS = import.meta.env.VITE_SHOW_DEMO_ACCOUNTS !== 'false'
const DEMO_ACCOUNTS = [
  { name: 'Ronit Shapira', email: 'manager@company.test', role: 'Manager' },
  { name: 'Noa Levi', email: 'noa@company.test', role: 'Employee' },
  { name: 'Daniel Cohen', email: 'daniel@company.test', role: 'Employee' },
]

// A miniature of the manager's calendar, used as the login illustration.
const PREVIEW_BARS = [
  { who: 'Noa', start: 2, len: 5 },
  { who: 'Daniel', start: 6, len: 3 },
  { who: 'Yael', start: 11, len: 4 },
  { who: 'Omer', start: 0, len: 2 },
]

function CalendarPreview() {
  const days = 16
  return (
    <Box aria-hidden sx={{ width: '100%', maxWidth: 420 }}>
      {PREVIEW_BARS.map((bar) => (
        <Box key={bar.who} sx={{ display: 'grid', gridTemplateColumns: '64px 1fr', alignItems: 'center', mb: 1.25 }}>
          <Typography variant="body2" sx={{ color: 'rgba(255,255,255,0.6)' }}>{bar.who}</Typography>
          <Box sx={{ display: 'grid', gridTemplateColumns: `repeat(${days}, 1fr)`, gap: '3px', height: 22 }}>
            {Array.from({ length: days }, (_, i) => (
              <Box
                key={i}
                sx={{
                  borderRadius: '4px',
                  bgcolor:
                    i >= bar.start && i < bar.start + bar.len
                      ? colors.lagoonLight
                      : i % 7 === 5 || i % 7 === 6
                        ? 'rgba(255,255,255,0.10)'
                        : 'rgba(255,255,255,0.05)',
                }}
              />
            ))}
          </Box>
        </Box>
      ))}
    </Box>
  )
}

export function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  if (user) return <Navigate to={homePathFor(user.role)} replace />

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      const u = await login(email, password)
      const from = (location.state as { from?: string } | null)?.from
      navigate(from && from !== '/login' ? from : homePathFor(u.role), { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1.1fr 1fr' } }}>
      <Box
        sx={{
          bgcolor: colors.ink,
          color: '#fff',
          p: { xs: 4, md: 8 },
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between',
          gap: 5,
        }}
      >
        <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
          <Logo />
          <Typography variant="h6" sx={{ fontSize: '1.15rem' }}>Time Off</Typography>
        </Stack>
        <Box>
          <Typography
            variant="h2"
            component="h1"
            sx={{ fontSize: { xs: '2.2rem', md: '3.2rem' }, lineHeight: 1.05, maxWidth: 520, mb: 2 }}
          >
            Plan time off without the back-and-forth.
          </Typography>
          <Typography sx={{ color: 'rgba(255,255,255,0.7)', maxWidth: 440, mb: 5 }}>
            Ask for days off in a minute. Managers approve requests and see who is away before they say yes.
          </Typography>
          <Box sx={{ display: { xs: 'none', sm: 'block' } }}>
            <CalendarPreview />
          </Box>
        </Box>
        <Box />
      </Box>

      <Box sx={{ display: 'grid', placeItems: 'center', p: { xs: 3, md: 6 } }}>
        <Box sx={{ width: '100%', maxWidth: 400 }}>
          <Typography variant="h4" component="h2" gutterBottom>Sign in</Typography>
          <Typography color="text.secondary" sx={{ mb: 3 }}>Use your work email and password.</Typography>

          <Box component="form" onSubmit={onSubmit} noValidate>
            <Stack spacing={2}>
              {error && <Alert severity="error">{error}</Alert>}
              <TextField
                label="Email"
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                fullWidth
                autoFocus
              />
              <TextField
                label="Password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                fullWidth
              />
              <Button type="submit" variant="contained" size="large" disabled={submitting || !email || !password}>
                {submitting ? 'Signing in…' : 'Sign in'}
              </Button>
            </Stack>
          </Box>

          {SHOW_DEMO_ACCOUNTS && (
          <Paper variant="outlined" sx={{ mt: 4, p: 2 }}>
            <Typography sx={{ fontWeight: 600, mb: 0.5 }}>Demo accounts</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              Pick one to fill in the form. The password for every demo account is {DEMO_PASSWORD}.
            </Typography>
            <Stack spacing={0.5}>
              {DEMO_ACCOUNTS.map((a) => (
                <Button
                  key={a.email}
                  onClick={() => {
                    setEmail(a.email)
                    setPassword(DEMO_PASSWORD)
                    setError(null)
                  }}
                  sx={{ justifyContent: 'space-between', color: 'text.primary', px: 1.5 }}
                >
                  <span>{a.name}</span>
                  <Typography component="span" variant="body2" color="text.secondary">{a.role}</Typography>
                </Button>
              ))}
            </Stack>
          </Paper>
          )}
        </Box>
      </Box>
    </Box>
  )
}
