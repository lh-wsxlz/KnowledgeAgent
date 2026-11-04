import { apiClient } from './http'
import type { AdminJob, AdminOverview } from './types'

export async function getAdminOverview(): Promise<AdminOverview> {
  const { data } = await apiClient.get<AdminOverview>('/admin/overview')
  return data
}

export async function listAdminJobs(): Promise<AdminJob[]> {
  const { data } = await apiClient.get<AdminJob[]>('/admin/jobs')
  return data
}
