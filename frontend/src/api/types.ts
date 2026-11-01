export interface User {
  id: number
  email: string
  username: string
  is_admin: boolean
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface LoginInput {
  email: string
  password: string
}

export interface RegisterInput {
  email: string
  username: string
  password: string
}

export interface AdminUserCreateInput extends RegisterInput {
  is_admin?: boolean
}

export interface UserUpdateInput {
  email?: string
  username?: string
  password?: string
  is_admin?: boolean
  is_active?: boolean
}

export interface ListUsersParams {
  offset?: number 
  limit?: number
}
