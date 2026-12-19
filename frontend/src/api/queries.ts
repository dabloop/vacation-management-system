// Server state via TanStack Query: caching, loading/error flags, refetching
// and invalidation, instead of hand-rolled useEffect + useState per call.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type {
  AppNotification,
  Deduction,
  DeductionStatus,
  DeductionSummary,
  NewVacationRequest,
  VacationRequest,
} from './types'

export const keys = {
  myRequests: ['requests', 'mine'] as const,
  allRequests: ['requests', 'all'] as const,
  calendar: (from: string, to: string) => ['calendar', from, to] as const,
  notifications: ['notifications'] as const,
  deductions: ['deductions'] as const,
}

export function useMyRequests() {
  return useQuery({
    queryKey: keys.myRequests,
    queryFn: () => api<VacationRequest[]>('/requests/mine'),
  })
}

export function useAllRequests() {
  return useQuery({
    queryKey: keys.allRequests,
    queryFn: () => api<VacationRequest[]>('/requests'),
    refetchInterval: 30_000, // new requests show up without a manual refresh
  })
}

export function useCalendar(from: string, to: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.calendar(from, to),
    queryFn: () => api<VacationRequest[]>(`/calendar?from=${from}&to=${to}`),
    enabled,
    placeholderData: (previous) => previous, // keep the old grid while the new range loads
  })
}

export function useNotifications(enabled: boolean) {
  return useQuery({
    queryKey: keys.notifications,
    queryFn: () => api<AppNotification[]>('/notifications'),
    enabled,
    refetchInterval: 15_000, // the worker writes these asynchronously
  })
}

export function useCreateRequest() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: NewVacationRequest) =>
      api<VacationRequest>('/requests', { method: 'POST', body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['requests'] }),
  })
}

export function useDecideRequest() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, decision }: { id: number; decision: 'approve' | 'reject' }) =>
      api<VacationRequest>(`/requests/${id}/${decision}`, { method: 'POST' }),
    // Refetch on success AND on error: a 409 means someone else decided it,
    // so our list is stale either way.
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['requests'] })
      qc.invalidateQueries({ queryKey: ['calendar'] })
    },
  })
}

export function useMarkNotificationsRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api<void>('/notifications/read-all', { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.notifications }),
  })
}

export function useDeductionSummary() {
  return useQuery({
    queryKey: [...keys.deductions, 'summary'],
    queryFn: () => api<DeductionSummary>('/ops/people-deductions/summary'),
    refetchInterval: 15_000, // the worker changes these in the background
  })
}

export function useDeductions(status: DeductionStatus) {
  return useQuery({
    queryKey: [...keys.deductions, 'list', status],
    queryFn: () => api<Deduction[]>(`/ops/people-deductions?status=${status}`),
    refetchInterval: 15_000,
  })
}

export function useRequeueDeduction() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, reason }: { id: number; reason: string }) =>
      api<Deduction>(`/ops/people-deductions/${id}/requeue`, {
        method: 'POST',
        // The dialog makes the manager confirm that the cause was fixed.
        body: { reason, acknowledge_business_rejection: true },
      }),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.deductions }),
  })
}
