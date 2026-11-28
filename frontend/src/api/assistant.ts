import { ApiError, apiClient } from './http'
import type {
  ChatSession,
  AgentAction,
  ChatSessionDetail,
  QuizAnswerResult,
  QuizQuestion,
  WrongQuestion,
} from './types'

export async function createChatSession(
  mode: 'retrieval' | 'quiz' | 'agent',
  title?: string,
): Promise<ChatSession> {
  const { data } = await apiClient.post<ChatSession>('/assistant/sessions', { mode, title })
  return data
}

export async function sendAgentMessage(
  sessionId: number,
  content: string,
): Promise<import('./types').ChatMessage> {
  const { data } = await apiClient.post<import('./types').ChatMessage>(
    `/assistant/sessions/${sessionId}/agent`,
    { content },
  )
  return data
}

export async function confirmAgentAction(actionId: number): Promise<AgentAction> {
  const { data } = await apiClient.post<AgentAction>(
    `/assistant/actions/${actionId}/confirm`,
  )
  return data
}

export async function rejectAgentAction(actionId: number): Promise<AgentAction> {
  const { data } = await apiClient.post<AgentAction>(
    `/assistant/actions/${actionId}/reject`,
  )
  return data
}

export async function listPendingAgentActions(): Promise<AgentAction[]> {
  const { data } = await apiClient.get<AgentAction[]>('/assistant/actions/pending')
  return data
}

export async function listChatSessions(): Promise<ChatSession[]> {
  const { data } = await apiClient.get<ChatSession[]>('/assistant/sessions')
  return data
}

export async function renameChatSession(
  sessionId: number,
  title: string,
): Promise<ChatSession> {
  const { data } = await apiClient.patch<ChatSession>(
    `/assistant/sessions/${sessionId}`,
    { title },
  )
  return data
}

export async function deleteChatSession(sessionId: number): Promise<void> {
  await apiClient.delete(`/assistant/sessions/${sessionId}`)
}

export async function getChatSession(sessionId: number): Promise<ChatSessionDetail> {
  const { data } = await apiClient.get<ChatSessionDetail>(`/assistant/sessions/${sessionId}`)
  return data
}

export async function nextQuizQuestion(sessionId: number): Promise<QuizQuestion> {
  const { data } = await apiClient.post<QuizQuestion>(
    `/assistant/sessions/${sessionId}/quiz/next`,
  )
  return data
}

export async function answerQuizQuestion(
  questionId: number,
  answer: string,
): Promise<QuizAnswerResult> {
  const { data } = await apiClient.post<QuizAnswerResult>(
    `/assistant/questions/${questionId}/answer`,
    { answer },
  )
  return data
}

export async function getQuestionExplanation(questionId: number): Promise<string> {
  const { data } = await apiClient.post<{ explanation: string }>(
    `/assistant/questions/${questionId}/explanation`,
  )
  return data.explanation
}

export async function listWrongQuestions(): Promise<WrongQuestion[]> {
  const { data } = await apiClient.get<WrongQuestion[]>('/assistant/wrong-questions')
  return data
}

export async function updateWrongQuestion(
  id: number,
  payload: { note?: string; tags?: string[]; difficulty?: string },
): Promise<WrongQuestion> {
  const { data } = await apiClient.patch<WrongQuestion>(
    `/assistant/wrong-questions/${id}`,
    payload,
  )
  return data
}

export async function deleteWrongQuestion(id: number): Promise<void> {
  await apiClient.delete(`/assistant/wrong-questions/${id}`)
}

export async function streamRetrievalMessage(
  sessionId: number,
  content: string,
  onEvent: (event: string, data: Record<string, unknown>) => void,
): Promise<void> {
  const response = await fetch(`/api/assistant/sessions/${sessionId}/messages/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content }),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new ApiError(
      (data as { detail?: string } | null)?.detail ?? '回答生成失败',
      response.status,
      data,
    )
  }
  if (!response.body) {
    throw new ApiError('浏览器不支持流式响应', response.status)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      let event = 'message'
      const dataLines: string[] = []
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
      }
      if (dataLines.length) {
        onEvent(event, JSON.parse(dataLines.join('\n')) as Record<string, unknown>)
      }
    }
  }
}
