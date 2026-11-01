import { apiClient } from './http'
import type { LoginInput, RegisterInput, User } from './types'

export async function registerUser(payload: RegisterInput): Promise<User> {
  const { data } = await apiClient.post<User>('/auth/register', payload)
  return data
}

export async function login(payload: LoginInput): Promise<User> {
  const { data } = await apiClient.post<User>('/auth/login', payload)
  return data
}

export async function refreshSession(): Promise<User> {
  const { data } = await apiClient.post<User>('/auth/refresh')
  return data
}

export async function logout(): Promise<void> {
  await apiClient.post('/auth/logout')
}

export async function getCurrentUser(): Promise<User> {
  const { data } = await apiClient.get<User>('/auth/me')
  return data
}
