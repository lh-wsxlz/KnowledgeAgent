import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios'

const API_BASE_URL = '/api'
const AUTH_ENDPOINTS_WITHOUT_RETRY = [
  '/auth/login',
  '/auth/register',
  '/auth/refresh',
]

type RetryableRequestConfig = InternalAxiosRequestConfig & {
  _retry?: boolean
}

export class ApiError extends Error {
  readonly status?: number
  readonly details?: unknown

  constructor(message: string, status?: number, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
  timeout: 10_000,
  headers: {
    Accept: 'application/json',
  },
})

let refreshPromise: Promise<void> | null = null

function getErrorMessage(error: AxiosError): string {
  const data = error.response?.data
  if (typeof data === 'object' && data !== null && 'detail' in data) {
    const detail = (data as { detail: unknown }).detail
    if (typeof detail === 'string') {
      return detail
    }
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (
            typeof item === 'object' &&
            item !== null &&
            'msg' in item &&
            typeof item.msg === 'string'
          ) {
            return item.msg
          }
          return String(item)
        })
        .join('; ')
    }
  }
  return error.message || '请求失败'
}

function toApiError(error: AxiosError): ApiError {
  return new ApiError(
    getErrorMessage(error),
    error.response?.status,
    error.response?.data,
  )
}

function shouldSkipRefresh(error: AxiosError): boolean {
  const url = error.config?.url ?? ''
  return AUTH_ENDPOINTS_WITHOUT_RETRY.some((path) => url.includes(path))
}

function refreshAuthentication(): Promise<void> {
  if (!refreshPromise) {
    refreshPromise = axios
      .post(
        `${API_BASE_URL}/auth/refresh`,
        undefined,
        { withCredentials: true, timeout: 10_000 },
      )
      .then(() => undefined)
      .finally(() => {
        refreshPromise = null
      })
  }
  return refreshPromise
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error: unknown) => {
    if (!axios.isAxiosError(error)) {
      return Promise.reject(error)
    }

    const config = error.config as RetryableRequestConfig | undefined
    if (
      !config ||
      error.response?.status !== 401 ||
      config._retry ||
      shouldSkipRefresh(error)
    ) {
      return Promise.reject(toApiError(error))
    }

    config._retry = true
    try {
      await refreshAuthentication()
      return await apiClient(config)
    } catch {
      return Promise.reject(toApiError(error))
    }
  },
)
