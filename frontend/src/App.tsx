import { Navigate, Route, Routes } from 'react-router'

import { HomeRedirect, RequireAuth, RequireRole } from './auth/guards'
import { AppLayout } from './components/AppLayout'
import { CalendarPage } from './pages/CalendarPage'
import { DeductionsPage } from './pages/DeductionsPage'
import { LoginPage } from './pages/LoginPage'
import { ManageRequestsPage } from './pages/ManageRequestsPage'
import { MyRequestsPage } from './pages/MyRequestsPage'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route index element={<HomeRedirect />} />
          <Route element={<RequireRole role="employee" />}>
            <Route path="/my-requests" element={<MyRequestsPage />} />
          </Route>
          <Route element={<RequireRole role="manager" />}>
            <Route path="/requests" element={<ManageRequestsPage />} />
            <Route path="/calendar" element={<CalendarPage />} />
            <Route path="/deductions" element={<DeductionsPage />} />
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
