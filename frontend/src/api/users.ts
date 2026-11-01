import { apiClient } from './http'
import type {
  AdminUserCreateInput,
  ListUsersParams,
  User,
  UserUpdateInput,
} from './types'

export async function listUsers(
  params: ListUsersParams = {},
): Promise<User[]> {
  const { data } = await apiClient.get<User[]>('/users', { params })
  return data
}

export async function getUser(userId: number): Promise<User> {
  const { data } = await apiClient.get<User>(`/users/${userId}`)
  return data
}

export async function createUser(
  payload: AdminUserCreateInput,
): Promise<User> {
  const { data } = await apiClient.post<User>('/users', payload)
  return data
}

export async function updateUser(
  userId: number,
  payload: UserUpdateInput,
): Promise<User> {
  const { data } = await apiClient.patch<User>(`/users/${userId}`, payload)
  return data
}

export async function deleteUser(userId: number): Promise<void> {
  await apiClient.delete(`/users/${userId}`)
}
