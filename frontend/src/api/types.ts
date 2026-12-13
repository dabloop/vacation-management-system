// Mirrors backend/app/schemas.py. Dates are ISO strings: "YYYY-MM-DD" for
// calendar days, full ISO timestamps for created_at / decided_at.

export type Role = 'employee' | 'manager'
export type RequestStatus = 'pending' | 'approved' | 'rejected'

export interface User {
  id: number
  full_name: string
  email: string
  role: Role
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  user: User
}

export interface VacationRequest {
  id: number
  employee_id: number
  employee_name: string
  start_date: string
  end_date: string
  notes: string | null
  status: RequestStatus
  decided_by_name: string | null
  decided_at: string | null
  created_at: string
  days: number
}

export interface NewVacationRequest {
  start_date: string
  end_date: string
  notes: string | null
}

export interface AppNotification {
  id: number
  vacation_request_id: number
  message: string
  created_at: string
  read_at: string | null
}
