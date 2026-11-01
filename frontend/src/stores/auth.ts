import { ref } from 'vue'
import { defineStore } from 'pinia'

import {
  ApiError,
  getCurrentUser,
  login as loginRequest,
  logout as logoutRequest,
} from '@/api'
import type { LoginInput, User } from '@/api'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const initialized = ref(false)

  async function initialize(): Promise<void> {
    if (initialized.value) {
      return
    }

    try {
      user.value = await getCurrentUser()
      initialized.value = true
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        user.value = null
        initialized.value = true
        return
      }
      throw error
    }
  }

  async function login(input: LoginInput): Promise<User> {
    const nextUser = await loginRequest(input)
    user.value = nextUser
    initialized.value = true
    return nextUser
  }

  async function logout(): Promise<void> {
    try {
      await logoutRequest()
    } finally {
      user.value = null
      initialized.value = true
    }
  }

  return {
    user,
    initialized,
    initialize,
    login,
    logout,
  }
})
