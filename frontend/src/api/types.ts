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

export type DeductionStatus = 'pending' | 'processing' | 'completed' | 'failed'

/** Delivery of one approved vacation to the People system. */
export interface Deduction {
  id: number
  vacation_request_id: number
  employee_id: number
  employee_name: string
  start_date: string
  end_date: string
  days: number
  status: DeductionStatus
  attempts: number
  last_error_code: string | null
  last_error: string | null
  next_attempt_at: string
  processed_at: string | null
  created_at: string
}

export interface DeductionSummary extends Record<DeductionStatus, number> {
  oldest_pending_age_seconds: number | null
  retrying: number
  max_attempts: number
  worker_last_seen_seconds_ago: number | null
}
