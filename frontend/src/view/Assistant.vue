<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, type RouteLocationRaw } from 'vue-router'

import QuizMessage from '@/components/QuizMessage.vue'
import {
  ApiError,
  confirmAgentAction,
  createChatSession,
  deleteChatSession,
  getChatSession,
  listChatSessions,
  listPendingAgentActions,
  rejectAgentAction,
  renameChatSession,
  streamAgentMessage,
  type AgentAction,
  type ChatMessage,
  type ChatSession,
} from '@/api'

const route = useRoute()
const sessions = ref<ChatSession[]>([])
const activeSession = ref<ChatSession | null>(null)
const messages = ref<ChatMessage[]>([])
const pendingActions = ref<AgentAction[]>([])
const loading = ref(false)
const streaming = ref(false)
const elapsedSeconds = ref(0)
const errorMessage = ref('')
const input = ref('')
const messageList = ref<HTMLElement | null>(null)
const consumedPrompt = ref('')

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function attachmentSummary(message: ChatMessage) {
  const attachment = message.extra?.attachment as
    | { characters?: number }
    | undefined
  return attachment?.characters ? `已附加文本 · ${attachment.characters} 字` : ''
}

function isKeywordFallback(message: ChatMessage) {
  return message.citations?.some(
    (citation) => citation.retrieval_mode === 'keyword_fallback',
  )
}

function notifyReviewStatusChanged(actionType: string) {
  if (actionType === 'approve_review' || actionType === 'reject_review') {
    window.dispatchEvent(new Event('review-status-changed'))
  }
}

async function scrollToBottom() {
  await nextTick()
  if (messageList.value) {
    messageList.value.scrollTop = messageList.value.scrollHeight
  }
}

async function loadSession(session: ChatSession) {
  activeSession.value = session
  loading.value = true
  errorMessage.value = ''
  try {
    const detail = await getChatSession(session.id)
    messages.value = detail.messages
    await scrollToBottom()
  } catch (error) {
    errorMessage.value = errorText(error, '会话加载失败')
  } finally {
    loading.value = false
  }
}

async function startSession() {
  const session = await createChatSession('agent')
  sessions.value = [session, ...sessions.value]
  messages.value = []
  activeSession.value = session
}

async function loadSessions() {
  try {
    sessions.value = await listChatSessions()
    const session = sessions.value[0]
    if (session) await loadSession(session)
    else await startSession()
  } catch (error) {
    errorMessage.value = errorText(error, '会话列表加载失败')
  }
}

async function renameSession(session: ChatSession) {
  const title = window.prompt('输入新的会话名称', session.title)?.trim().slice(0, 100)
  if (!title || title === session.title) return
  try {
    Object.assign(session, await renameChatSession(session.id, title))
    if (activeSession.value?.id === session.id) activeSession.value = session
  } catch (error) {
    errorMessage.value = errorText(error, '会话改名失败')
  }
}

async function removeSession(session: ChatSession) {
  if (!window.confirm(`确定删除会话“${session.title}”吗？`)) return
  const wasActive = activeSession.value?.id === session.id
  try {
    await deleteChatSession(session.id)
    sessions.value = sessions.value.filter((item) => item.id !== session.id)
    await loadPendingActions()
    if (!wasActive) return
    const next = sessions.value[0]
    if (next) await loadSession(next)
    else await startSession()
  } catch (error) {
    errorMessage.value = errorText(error, '会话删除失败')
  }
}

async function loadPendingActions() {
  try {
    pendingActions.value = await listPendingAgentActions()
  } catch (error) {
    errorMessage.value = errorText(error, '待确认操作加载失败')
  }
}

async function reloadActiveSession() {
  if (!activeSession.value) return
  try {
    messages.value = (await getChatSession(activeSession.value.id)).messages
    await scrollToBottom()
  } catch (error) {
    errorMessage.value = errorText(error, '会话刷新失败')
  }
}

async function sendMessage() {
  const content = input.value.trim()
  if (!content || !activeSession.value || streaming.value) return
  input.value = ''
  streaming.value = true
  errorMessage.value = ''
  const temporaryUser: ChatMessage = {
    id: -Date.now(),
    role: 'user',
    content,
    citations: null,
    extra: null,
    created_at: new Date().toISOString(),
  }
  const temporaryAssistant: ChatMessage = {
    id: -Date.now() - 1,
    role: 'assistant',
    content: '已接收请求，正在分析 · 0 秒',
    citations: null,
    extra: null,
    created_at: new Date().toISOString(),
  }
  messages.value.push(temporaryUser, temporaryAssistant)
  await scrollToBottom()

  const startedAt = Date.now()
  elapsedSeconds.value = 0
  let currentStatus = '已接收请求，正在分析'
  let answerStarted = false
  const updateElapsed = () => {
    if (answerStarted) return
    temporaryAssistant.content = `${currentStatus} · ${elapsedSeconds.value} 秒`
  }
  const elapsedTimer = window.setInterval(() => {
    elapsedSeconds.value = Math.floor((Date.now() - startedAt) / 1000)
    updateElapsed()
  }, 1000)
  try {
    await streamAgentMessage(activeSession.value.id, content, (event, data) => {
      if (event === 'status' && typeof data.message === 'string') {
        currentStatus = data.message
        updateElapsed()
      }
      if (event === 'token' && typeof data.text === 'string') {
        if (!answerStarted) {
          answerStarted = true
          temporaryAssistant.content = ''
        }
        temporaryAssistant.content += data.text
        void scrollToBottom()
      }
      if (event === 'result') {
        currentStatus = '处理完成，正在加载结果'
        updateElapsed()
      }
      if (event === 'error') {
        currentStatus = String(data.message ?? '助手操作失败')
        if (answerStarted) temporaryAssistant.content += `\n\n${currentStatus}`
        else updateElapsed()
      }
    })
    await reloadActiveSession()
    await loadPendingActions()
  } catch (error) {
    errorMessage.value = errorText(error, '助手操作失败')
    await reloadActiveSession()
  } finally {
    window.clearInterval(elapsedTimer)
    streaming.value = false
  }
}

function quizQuestion(message: ChatMessage) {
  const extra = message.extra || {}
  if (extra.result_type === 'quiz_question') {
    return {
      id: Number(extra.question_id),
      question_type: String(extra.question_type || 'short_answer'),
      question: String(extra.question || message.content),
      options: Array.isArray(extra.options) ? extra.options.map(String) : null,
      hint: String(extra.hint || '先回忆相关知识点'),
      difficulty: String(extra.difficulty || 'medium'),
    }
  }
  if (extra.kind === 'quiz' && extra.question_id) {
    return {
      id: Number(extra.question_id),
      question_type: String(extra.question_type || 'short_answer'),
      question: message.content,
      options: Array.isArray(extra.options) ? extra.options.map(String) : null,
      hint: '可以输入“给出提示”让助手提供提示。',
      difficulty: String(extra.difficulty || 'medium'),
    }
  }
  return null
}

function questionAnswered(questionId: number) {
  return messages.value.some((message) => {
    const extra = message.extra || {}
    return (
      message.role === 'assistant' &&
      Number(extra.question_id) === questionId &&
      (extra.kind === 'quiz_result' || extra.result_type === 'quiz_answer')
    )
  })
}

function agentAction(message: ChatMessage): AgentAction | null {
  const extra = message.extra
  if (!extra || extra.kind !== 'agent' || extra.result_type !== 'pending_action') {
    return null
  }
  return (extra.action as AgentAction | null) || null
}

function actionSummary(message: ChatMessage) {
  return agentAction(message)?.summary || ''
}

function actionStatus(message: ChatMessage) {
  return agentAction(message)?.status || ''
}

async function confirmAction(message: ChatMessage) {
  const action = agentAction(message)
  if (!action) return
  try {
    const result = await confirmAgentAction(action.id)
    action.status = result.status
    action.result = result.result
    notifyReviewStatusChanged(action.action_type)
    await loadPendingActions()
    await reloadActiveSession()
  } catch (error) {
    errorMessage.value = errorText(error, '执行确认操作失败')
  }
}

async function rejectAction(message: ChatMessage) {
  const action = agentAction(message)
  if (!action) return
  try {
    const result = await rejectAgentAction(action.id)
    action.status = result.status
    await loadPendingActions()
    await reloadActiveSession()
  } catch (error) {
    errorMessage.value = errorText(error, '取消确认操作失败')
  }
}

async function confirmPendingAction(action: AgentAction) {
  try {
    const result = await confirmAgentAction(action.id)
    action.status = result.status
    action.result = result.result
    notifyReviewStatusChanged(action.action_type)
    await loadPendingActions()
    if (activeSession.value?.id === action.session_id) await reloadActiveSession()
  } catch (error) {
    errorMessage.value = errorText(error, '执行确认操作失败')
  }
}

async function rejectPendingAction(action: AgentAction) {
  try {
    const result = await rejectAgentAction(action.id)
    action.status = result.status
    await loadPendingActions()
  } catch (error) {
    errorMessage.value = errorText(error, '取消确认操作失败')
  }
}

async function openActionSession(action: AgentAction) {
  if (!action.session_id) return
  const session =
    sessions.value.find((item) => item.id === action.session_id) ||
    (await listChatSessions()).find((item) => item.id === action.session_id)
  if (session) await loadSession(session)
}

function actionPage(action: AgentAction): RouteLocationRaw {
  if (action.action_type.includes('type')) return { name: 'types' }
  if (action.action_type === 'delete_wrong_question') return { name: 'wrong-questions' }
  if (['approve_review', 'reject_review'].includes(action.action_type)) {
    return { name: 'review' }
  }
  if (['update_knowledge', 'delete_knowledge'].includes(action.action_type)) {
    const entryId = Number(action.payload.entry_id)
    return entryId
      ? { name: 'knowledge', query: { detailId: String(entryId) } }
      : { name: 'knowledge' }
  }
  return { name: 'knowledge' }
}

function resultLink(message: ChatMessage): RouteLocationRaw | null {
  const extra = message.extra || {}
  if (extra.result_type === 'types') return { name: 'types' }
  if (extra.result_type === 'reviews') return { name: 'review' }
  if (extra.result_type === 'wrong_questions') return { name: 'wrong-questions' }
  if (extra.result_type === 'dashboard') return { name: 'home' }
  if (extra.result_type === 'knowledge_detail') {
    const knowledge = extra.knowledge as { id?: number } | undefined
    return knowledge?.id
      ? { name: 'knowledge', query: { detailId: String(knowledge.id) } }
      : { name: 'knowledge' }
  }
  if (extra.result_type === 'job_detail' || extra.result_type === 'job_started') {
    return { name: 'ingest' }
  }
  return null
}

function resultLabel(message: ChatMessage) {
  const type = message.extra?.result_type
  if (type === 'types') return '打开类型管理'
  if (type === 'reviews') return '打开审核中心'
  if (type === 'wrong_questions') return '打开错题本'
  if (type === 'dashboard') return '返回主页'
  if (type === 'knowledge_detail') return '打开知识详情'
  return '查看任务'
}

async function handleRoutePrompt() {
  const raw = route.query.prompt
  const prompt = typeof raw === 'string' ? raw.trim() : ''
  if (!prompt || prompt === consumedPrompt.value) return
  consumedPrompt.value = prompt
  input.value = prompt
  await sendMessage()
}

onMounted(async () => {
  await loadPendingActions()
  await loadSessions()
  await handleRoutePrompt()
})

watch(() => route.query.prompt, handleRoutePrompt)
</script>

<template>
  <section class="assistant-page">
    <aside class="session-panel">
      <div>
        <p class="eyebrow">会话列表</p>
        <h2>智能助手</h2>
      </div>
      <button class="button button-primary button-small" @click="startSession">
        新建会话
      </button>

      <section v-if="pendingActions.length" class="pending-action-list">
        <div>
          <strong>待确认操作</strong>
          <span>{{ pendingActions.length }}</span>
        </div>
        <article v-for="action in pendingActions" :key="action.id">
          <p>{{ action.summary }}</p>
          <div>
            <button class="text-button" @click="openActionSession(action)">打开会话</button>
            <RouterLink class="text-button" :to="actionPage(action)">手动处理</RouterLink>
            <button class="text-button" @click="rejectPendingAction(action)">取消</button>
            <button class="text-button text-danger" @click="confirmPendingAction(action)">
              确认
            </button>
          </div>
        </article>
      </section>

      <div class="session-list">
        <article
          v-for="session in sessions"
          :key="session.id"
          :class="{ active: session.id === activeSession?.id }"
        >
          <button class="session-select" @click="loadSession(session)">
            <strong>{{ session.title }}</strong>
            <span>{{ new Date(session.updated_at).toLocaleDateString('zh-CN') }}</span>
          </button>
          <div class="session-actions">
            <button @click="renameSession(session)">改名</button>
            <button class="text-danger" @click="removeSession(session)">删除</button>
          </div>
        </article>
      </div>
      <RouterLink class="wrong-link" :to="{ name: 'wrong-questions' }">
        打开错题本
      </RouterLink>
    </aside>

    <main class="chat-panel">
      <header class="chat-heading">
        <div>
          <p class="eyebrow">智能对话</p>
          <h1>{{ activeSession?.title || '智能助手' }}</h1>
          <p>查询、录入、整理、出题和管理都可以直接在对话中完成。</p>
        </div>
      </header>

      <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>
      <div ref="messageList" class="message-list" aria-live="polite">
        <div v-if="loading" class="chat-empty">正在加载会话…</div>
        <div v-else-if="messages.length === 0" class="chat-empty">
          直接告诉助手你要做什么，它会自行选择检索、整理、出题或管理工具。
        </div>
        <article
          v-for="message in messages"
          :key="message.id"
          :class="['message-bubble', message.role]"
        >
          <p>{{ message.content }}</p>
          <span v-if="attachmentSummary(message)" class="message-attachment">
            {{ attachmentSummary(message) }}
          </span>
          <div v-if="message.citations?.length" class="citations">
            <span v-for="citation in message.citations" :key="citation.id">
              知识#{{ citation.id }} · {{ citation.title }}
            </span>
          </div>
          <p v-if="isKeywordFallback(message)" class="retrieval-notice">
            Embedding 服务不可用，本次使用关键词降级检索
          </p>

          <QuizMessage
            v-if="quizQuestion(message)"
            :question="quizQuestion(message)!"
            :answered="questionAnswered(quizQuestion(message)!.id)"
            @updated="reloadActiveSession"
          />

          <div
            v-if="message.extra?.kind === 'agent' && message.extra?.result_type === 'pending_action'"
            class="agent-action"
          >
            <strong>需要确认</strong>
            <p>{{ actionSummary(message) }}</p>
            <div v-if="actionStatus(message) === 'pending_confirmation'">
              <button class="button button-primary button-small" @click="confirmAction(message)">
                确认执行
              </button>
              <button class="button button-quiet button-small" @click="rejectAction(message)">
                取消
              </button>
              <RouterLink
                v-if="agentAction(message)"
                class="button button-quiet button-small"
                :to="actionPage(agentAction(message)!)"
              >
                手动处理
              </RouterLink>
            </div>
            <span v-else>状态：{{ actionStatus(message) }}</span>
          </div>
          <div v-if="resultLink(message)" class="agent-result-actions">
            <RouterLink class="button button-quiet button-small" :to="resultLink(message)!">
              {{ resultLabel(message) }}
            </RouterLink>
          </div>
        </article>
      </div>

      <form class="chat-composer" @submit.prevent="sendMessage">
        <textarea
          v-model="input"
          class="control textarea"
          rows="2"
          placeholder="例如：解释 MVCC、录入这段笔记、出一道选择题，或者我选 B"
          @keydown.enter.exact.prevent="sendMessage"
        ></textarea>
        <button class="button button-primary" :disabled="streaming || !input.trim()">
          {{ streaming ? `处理中 ${elapsedSeconds} 秒` : '发送' }}
        </button>
      </form>
    </main>
  </section>
</template>

<style scoped>
.assistant-page {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  width: min(1320px, calc(100% - 40px));
  min-height: calc(100dvh - 110px);
  gap: 16px;
  margin: 0 auto;
  padding: 28px 0;
}

.session-panel,
.chat-panel {
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.session-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px;
}

.session-panel h2 {
  margin: 4px 0 0;
  font-size: 25px;
}

.pending-action-list {
  display: grid;
  gap: 8px;
  padding: 10px;
  border: 1px solid #e5d3a8;
  border-radius: 2px;
  background: #fffaf0;
}

.pending-action-list > div:first-child,
.pending-action-list article > div {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.pending-action-list > div:first-child {
  justify-content: space-between;
  color: #775a20;
  font-size: 12px;
}

.pending-action-list article {
  display: grid;
  gap: 6px;
}

.pending-action-list p {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  font-size: 11px;
  line-height: 1.45;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

.session-list {
  display: grid;
  align-content: start;
  gap: 5px;
  overflow-y: auto;
}

.session-list article {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  border-radius: 2px;
}

.session-list article:hover,
.session-list article.active {
  background: var(--accent-soft);
}

.session-select {
  display: grid;
  flex: 1;
  gap: 4px;
  min-width: 0;
  padding: 6px;
  border: 0;
  background: transparent;
  color: var(--ink);
  text-align: left;
}

.session-actions {
  display: flex;
  gap: 3px;
}

.session-actions button {
  padding: 4px;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 10px;
}

.session-list strong {
  overflow: hidden;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-list span {
  color: var(--muted);
  font-size: 10px;
}

.wrong-link {
  margin-top: auto;
  font-size: 12px;
  font-weight: 700;
  text-decoration: none;
}

.chat-panel {
  display: flex;
  min-height: 680px;
  flex-direction: column;
  padding: 22px;
}

.chat-heading {
  display: flex;
  justify-content: space-between;
  gap: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--line);
}

.chat-heading h1 {
  margin: 4px 0 5px;
  font-size: clamp(25px, 4vw, 38px);
  letter-spacing: -0.04em;
}

.chat-heading > div > p:last-child {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.message-list {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 12px;
  overflow-y: auto;
  padding: 20px 2px;
}

.chat-empty {
  display: grid;
  flex: 1;
  min-height: 300px;
  place-items: center;
  color: var(--muted);
  text-align: center;
}

.message-bubble {
  max-width: min(760px, 90%);
  padding: 12px 15px;
  border-radius: 3px;
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
}

.message-bubble > p {
  margin: 0;
}

.message-bubble.user {
  align-self: flex-end;
  background: var(--accent-strong);
  color: #fff;
}

.message-bubble.assistant {
  align-self: flex-start;
  border: 1px solid var(--line);
  background: #fff;
}

.message-attachment {
  display: inline-block;
  margin-top: 8px;
  padding: 3px 7px;
  border: 1px solid rgb(255 255 255 / 36%);
  border-radius: 2px;
  font-size: 10px;
  opacity: 0.84;
}

.citations {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 9px;
}

.citations span {
  padding: 4px 7px;
  border-radius: 2px;
  background: var(--accent-soft);
  color: var(--accent-strong);
  font-size: 10px;
}

.retrieval-notice {
  margin: 8px 0 0;
  color: #8a6422;
  font-size: 10px;
}

.agent-action {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  padding: 12px;
  border: 1px solid #e2ca94;
  border-radius: 2px;
  background: #fff8e9;
  color: #6d5528;
  font-size: 12px;
}

.agent-action > div {
  display: flex;
  gap: 7px;
}

.agent-result-actions {
  margin-top: 9px;
}

.chat-composer {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.chat-composer textarea {
  flex: 1;
  resize: vertical;
}

@media (max-width: 860px) {
  .assistant-page {
    grid-template-columns: 1fr;
    width: min(100% - 28px, 1320px);
  }

  .session-panel {
    max-height: 280px;
  }

  .chat-panel {
    min-height: 620px;
  }
}
</style>
