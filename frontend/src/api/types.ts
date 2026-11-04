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

export interface Category {
  id: number
  name: string
  created_at: string
}

export interface KnowledgeType {
  id: number
  name: string
  created_by_ai: boolean
  created_at: string
}

export interface IngestJob {
  id: number
  kind: string
  original_name: string | null
  status: string
  stage: string
  progress: number
  error: string | null
  draft_count: number
  created_at: string
  completed_at: string | null
}

export interface IngestJobEvent {
  id: number
  event: string
  message: string
  data: Record<string, unknown>
  created_at: string
}

export interface KnowledgeItem {
  id: number
  source_job_id: number | null
  category_id: number | null
  type_id: number | null
  title: string
  content: string
  status: string
  ai_notes: Array<{ kind?: string; message?: string }> | null
  created_at: string
  updated_at: string
}

export interface KnowledgeList {
  items: KnowledgeItem[]
  total: number
  offset: number
  limit: number
}

export interface JobDetail {
  job: IngestJob
  drafts: KnowledgeItem[]
  events: IngestJobEvent[]
}

export interface KnowledgeListParams {
  category_id?: number
  date_from?: string
  date_to?: string
  title_keyword?: string
  content_keyword?: string
  offset?: number
  limit?: number
}

export interface Notification {
  id: number
  kind: string
  title: string
  message: string
  related_id: number | null
  is_read: boolean
  created_at: string
}

export interface ChatSession {
  id: number
  mode: 'retrieval' | 'quiz'
  title: string
  summary: string | null
  created_at: string
  updated_at: string
}

export interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  citations: Array<{ id: number; title: string; kind: string }> | null
  extra: Record<string, unknown> | null
  created_at: string
}

export interface ChatSessionDetail {
  session: ChatSession
  messages: ChatMessage[]
}

export interface QuizQuestion {
  id: number
  question_type: 'mcq' | 'fill_blank' | 'short_answer'
  question: string
  options: string[] | null
  hint: string
  difficulty: string
}

export interface QuizAnswerResult {
  attempt_id: number
  is_correct: boolean
  score: number
  feedback: string
  correct_answer: string
}

export interface WrongQuestion {
  id: number
  question_id: number
  user_answer: string
  feedback: string
  note: string
  tags: string[]
  difficulty: string
  question: string
  question_type: string
  options: string[] | null
  answer: string
  explanation: string | null
  created_at: string
  updated_at: string
}

export interface AdminOverview {
  users: number
  active_users: number
  approved_knowledge: number
  pending_jobs: number
}

export interface AdminJob {
  id: number
  user_id: number
  kind: string
  original_name: string | null
  status: string
  stage: string
  progress: number
  created_at: string
  completed_at: string | null
}
