import { createTheme } from '@mui/material/styles'

// Harbor palette: cool, calm tones for a tool people open to plan a break.
export const colors = {
  ink: '#14303B',
  lagoon: '#1F6F78',
  lagoonLight: '#7FC4C9',
  mist: '#F3F6F6',
  line: '#DCE4E5',
  muted: '#5B7179',
  pending: { fg: '#8A5A12', bg: '#FBF1DE', solid: '#B7791F' },
  approved: { fg: '#22613F', bg: '#E3F1EA', solid: '#2E7D5B' },
  rejected: { fg: '#8E322B', bg: '#F7E4E2', solid: '#B4443C' },
}

const display = '"Bricolage Grotesque Variable", "Segoe UI", sans-serif'
const body = '"Public Sans Variable", "Segoe UI", system-ui, sans-serif'

export const theme = createTheme({
  palette: {
    primary: { main: colors.lagoon, contrastText: '#fff' },
    secondary: { main: colors.ink },
    success: { main: colors.approved.solid },
    warning: { main: colors.pending.solid },
    error: { main: colors.rejected.solid },
    background: { default: colors.mist, paper: '#FFFFFF' },
    text: { primary: colors.ink, secondary: colors.muted },
    divider: colors.line,
  },
  shape: { borderRadius: 10 },
  typography: {
    fontFamily: body,
    h1: { fontFamily: display, fontWeight: 700, letterSpacing: '-0.02em' },
    h2: { fontFamily: display, fontWeight: 700, letterSpacing: '-0.02em' },
    h3: { fontFamily: display, fontWeight: 700, letterSpacing: '-0.015em' },
    h4: { fontFamily: display, fontWeight: 650, fontSize: '1.9rem', letterSpacing: '-0.01em' },
    h5: { fontFamily: display, fontWeight: 650 },
    h6: { fontFamily: display, fontWeight: 600, fontSize: '1.1rem' },
    button: { textTransform: 'none', fontWeight: 600 },
  },
  components: {
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiPaper: {
      defaultProps: { elevation: 0 },
      styleOverrides: { outlined: { borderColor: colors.line } },
    },
    MuiTableCell: {
      styleOverrides: {
        head: { color: colors.muted, fontWeight: 600, fontSize: '0.8rem', background: '#FAFCFC' },
        root: { borderColor: colors.line },
      },
    },
    MuiTab: { styleOverrides: { root: { textTransform: 'none', fontWeight: 600, minHeight: 44 } } },
    MuiTooltip: { styleOverrides: { tooltip: { backgroundColor: colors.ink, fontSize: '0.8rem' } } },
  },
})
