import { apiClient } from './http'
import type { Notification } from './types'

export async function listNotifications(unreadOnly = false): Promise<Notification[]> {
  const { data } = await apiClient.get<Notification[]>('/notifications', {
    params: { unread_only: unreadOnly },
  })
  return data
}

export async function markNotificationRead(id: number): Promise<Notification> {
  const { data } = await apiClient.patch<Notification>(`/notifications/${id}/read`)
  return data
}
