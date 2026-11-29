<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, type RouteLocationRaw } from 'vue-router'

import {
  ApiError,
  answerQuizQuestion,
  confirmAgentAction,
  createChatSession,
  deleteChatSession,
  getChatSession,
  getQuestionExplanation,
  listChatSessions,
  listPendingAgentActions,
  nextQuizQuestion,
  rejectAgentAction,
  renameChatSession,
  sendAgentMessage,
  streamRetrievalMessage,
  type AgentAction,
  type ChatMessage,
  type ChatSession,
  type QuizAnswerResult,
  type QuizQuestion,
} from '@/api'

const sessions = ref<ChatSession[]>([])
const activeSession = ref<ChatSession | null>(null)
const messages = ref<ChatMessage[]>([])
const route = useRoute()
const loading = ref(false)
const errorMessage = ref('')
const input = ref('')
const streaming = ref(false)
const messageList = ref<HTMLElement | null>(null)
const pendingActions = ref<AgentAction[]>([])
const consumedPrompt = ref('')

const question = ref<QuizQuestion | null>(null)
const answerText = ref('')
const answerResult = ref<QuizAnswerResult | null>(null)
const hintVisible = ref(false)
const explanation = ref('')
const explanationLoading = ref(false)
const showMcqModal = ref(false)
const answering = ref(false)

const currentMode = computed(() => activeSession.value?.mode ?? 'retrieval')

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function attachmentSummary(message: ChatMessage) {
  const attachment = message.extra?.attachment as
    | { type?: string; characters?: number }
    | undefined
  if (!attachment?.characters) return ''
  return `已附加文本 · ${attachment.characters} 字`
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
    question.value = null
    answerResult.value = null
    explanation.value = ''
    await scrollToBottom()
  } catch (error) {
    errorMessage.value = errorText(error, '会话加载失败')
  } finally {
    loading.value = false
  }
}

async function loadSessions(preferredMode: 'retrieval' | 'quiz' | 'agent' = 'agent') {
  try {
    sessions.value = await listChatSessions()
    const session = sessions.value.find((item) => item.mode === preferredMode)
    if (session) {
      await loadSession(session)
    } else {
      await startSession(preferredMode)
    }
  } catch (error) {
    errorMessage.value = errorText(error, '会话列表加载失败')
  }
}

async function renameSession(session: ChatSession) {
  const title = window.prompt('输入新的会话名称', session.title)?.trim().slice(0, 100)
  if (!title || title === session.title) return
  try {
    Object.assign(session, await renameChatSession(session.id, title))
    if (activeSession.value?.id === session.id) {
      activeSession.value = session
    }
  } catch (error) {
    errorMessage.value = errorText(error, '会话改名失败')
  }
}

async function removeSession(session: ChatSession) {
  if (!window.confirm(`确定删除会话“${session.title}”吗？`)) return
  const mode = session.mode
  const wasActive = activeSession.value?.id === session.id
  try {
    await deleteChatSession(session.id)
    sessions.value = sessions.value.filter((item) => item.id !== session.id)
    await loadPendingActions()
    if (!wasActive) return
    const next = sessions.value.find((item) => item.mode === mode)
    if (next) {
      await loadSession(next)
    } else {
      activeSession.value = null
      messages.value = []
      question.value = null
      answerResult.value = null
      await startSession(mode)
    }
  } catch (error) {
    errorMessage.value = errorText(error, '会话删除失败')
  }
}

async function loadPendingActions() {
  try {
    pendingActions.value = await listPendingAgentActions()
  } catch (error) {
    errorMessage.value = errorText(error, 'Agent 待确认动作加载失败')
  }
}

async function startSession(mode: 'retrieval' | 'quiz' | 'agent') {
  try {
    const session = await createChatSession(mode)
    sessions.value = [session, ...sessions.value]
    messages.value = []
    question.value = null
    answerResult.value = null
    activeSession.value = session
  } catch (error) {
    errorMessage.value = errorText(error, '创建会话失败')
  }
}

async function switchMode(mode: 'retrieval' | 'quiz' | 'agent') {
  if (currentMode.value === mode && activeSession.value) return
  const existing = sessions.value.find((item) => item.mode === mode)
  if (existing) {
    await loadSession(existing)
  } else {
    await startSession(mode)
  }
}

async function sendAgent() {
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
    content: 'Agent 正在理解请求并选择工具…',
    citations: null,
    extra: null,
    created_at: new Date().toISOString(),
  }
  messages.value.push(temporaryUser, temporaryAssistant)
  await scrollToBottom()
  try {
    await sendAgentMessage(activeSession.value.id, content)
    const detail = await getChatSession(activeSession.value.id)
    messages.value = detail.messages
    await loadPendingActions()
    await scrollToBottom()
  } catch (error) {
    errorMessage.value = errorText(error, 'Agent 操作失败')
    if (activeSession.value) {
      try {
        messages.value = (await getChatSession(activeSession.value.id)).messages
      } catch {
        messages.value = messages.value.filter(
          (message) =>
            message.id !== temporaryUser.id && message.id !== temporaryAssistant.id,
        )
      }
    }
  } finally {
    streaming.value = false
  }
}

async function sendMessage() {
  if (currentMode.value === 'agent') {
    await sendAgent()
    return
  }
  const content = input.value.trim()
  if (!content || !activeSession.value || streaming.value) return
  errorMessage.value = ''
  input.value = ''
  streaming.value = true
  const temporaryAssistant: ChatMessage = {
    id: -Date.now(),
    role: 'assistant',
    content: '',
    citations: [],
    extra: null,
    created_at: new Date().toISOString(),
  }
  messages.value.push(
    {
      id: -Date.now() - 1,
      role: 'user',
      content,
      citations: null,
      extra: null,
      created_at: new Date().toISOString(),
    },
    temporaryAssistant,
  )
  await scrollToBottom()

  try {
    await streamRetrievalMessage(activeSession.value.id, content, (event, data) => {
      if (event === 'meta' && Array.isArray(data.citations)) {
        temporaryAssistant.citations = data.citations as ChatMessage['citations']
      }
      if (event === 'token' && typeof data.text === 'string') {
        temporaryAssistant.content += data.text
        void scrollToBottom()
      }
      if (event === 'error') {
        temporaryAssistant.content ||= String(data.message ?? '回答生成失败')
      }
    })
    if (activeSession.value) {
      const detail = await getChatSession(activeSession.value.id)
      messages.value = detail.messages
    }
  } catch (error) {
    messages.value = messages.value.filter((item) => item.id !== temporaryAssistant.id)
    errorMessage.value = errorText(error, '回答生成失败')
  } finally {
    streaming.value = false
    await scrollToBottom()
  }
}

function agentAction(message: ChatMessage): AgentAction | null {
  const extra = message.extra
  if (!extra || extra.kind !== 'agent' || extra.result_type !== 'pending_action') {
    return null
  }
  return (extra.action as AgentAction | null) || null
}

function actionSummary(message: ChatMessage): string {
  return agentAction(message)?.summary || ''
}

function actionStatus(message: ChatMessage): string {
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
  } catch (error) {
    errorMessage.value = errorText(error, '执行 Agent 动作失败')
    if (activeSession.value) {
      messages.value = (await getChatSession(activeSession.value.id)).messages
    }
  }
}

async function rejectAction(message: ChatMessage) {
  const action = agentAction(message)
  if (!action) return
  try {
    const result = await rejectAgentAction(action.id)
    action.status = result.status
    await loadPendingActions()
  } catch (error) {
    errorMessage.value = errorText(error, '取消 Agent 动作失败')
    if (activeSession.value) {
      messages.value = (await getChatSession(activeSession.value.id)).messages
    }
  }
}

async function confirmPendingAction(action: AgentAction) {
  try {
    const result = await confirmAgentAction(action.id)
    action.status = result.status
    action.result = result.result
    notifyReviewStatusChanged(action.action_type)
    await loadPendingActions()
    if (activeSession.value?.id === action.session_id) {
      messages.value = (await getChatSession(activeSession.value.id)).messages
    }
  } catch (error) {
    errorMessage.value = errorText(error, '执行 Agent 动作失败')
  }
}

async function rejectPendingAction(action: AgentAction) {
  try {
    const result = await rejectAgentAction(action.id)
    action.status = result.status
    await loadPendingActions()
  } catch (error) {
    errorMessage.value = errorText(error, '取消 Agent 动作失败')
  }
}

async function openActionSession(action: AgentAction) {
  if (!action.session_id) return
  const session = sessions.value.find((item) => item.id === action.session_id)
  if (session) {
    await loadSession(session)
  } else {
    await loadSessions()
    const refreshed = sessions.value.find((item) => item.id === action.session_id)
    if (refreshed) await loadSession(refreshed)
  }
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
    return { name: 'knowledge' }
  }
  return null
}

function resultLabel(message: ChatMessage): string {
  const type = message.extra?.result_type
  if (type === 'types') return '打开类型管理'
  if (type === 'reviews') return '打开审核中心'
  if (type === 'wrong_questions') return '打开错题本'
  if (type === 'dashboard') return '返回工作台'
  if (type === 'knowledge_detail') return '打开知识详情'
  return '查看任务'
}

async function loadNextQuestion() {
  if (!activeSession.value || loading.value) return
  errorMessage.value = ''
  answerText.value = ''
  answerResult.value = null
  hintVisible.value = false
  explanation.value = ''
  try {
    question.value = await nextQuizQuestion(activeSession.value.id)
    showMcqModal.value = question.value.question_type === 'mcq'
    const detail = await getChatSession(activeSession.value.id)
    messages.value = detail.messages
    await scrollToBottom()
  } catch (error) {
    errorMessage.value = errorText(error, '出题失败')
  }
}

async function submitAnswer(answer = answerText.value) {
  if (!question.value || !answer.trim() || answering.value) return
  answering.value = true
  errorMessage.value = ''
  try {
    answerResult.value = await answerQuizQuestion(question.value.id, answer.trim())
    showMcqModal.value = false
    if (activeSession.value) {
      const detail = await getChatSession(activeSession.value.id)
      messages.value = detail.messages
      await scrollToBottom()
    }
  } catch (error) {
    errorMessage.value = errorText(error, '答案提交失败')
  } finally {
    answering.value = false
  }
}

function chooseOption(option: string) {
  answerText.value = option.trim().slice(0, 1)
  void submitAnswer(answerText.value)
}

async function showExplanation() {
  if (!question.value || explanationLoading.value) return
  explanationLoading.value = true
  try {
    explanation.value = await getQuestionExplanation(question.value.id)
    if (activeSession.value) {
      const detail = await getChatSession(activeSession.value.id)
      messages.value = detail.messages
      await scrollToBottom()
    }
  } catch (error) {
    errorMessage.value = errorText(error, '详解生成失败')
  } finally {
    explanationLoading.value = false
  }
}

async function handleRoutePrompt() {
  const raw = route.query.prompt
  const prompt = typeof raw === 'string' ? raw.trim() : ''
  if (!prompt || prompt === consumedPrompt.value) return
  consumedPrompt.value = prompt
  await switchMode('agent')
  input.value = prompt
  await sendAgent()
}

async function handleRouteMode() {
  const mode = route.query.mode
  if (mode === 'retrieval' || mode === 'quiz' || mode === 'agent') {
    await switchMode(mode)
  }
}

onMounted(async () => {
  await loadPendingActions()
  const mode = route.query.mode
  const initialMode =
    mode === 'retrieval' || mode === 'quiz' || mode === 'agent' ? mode : 'agent'
  await loadSessions(initialMode)
  await handleRoutePrompt()
})

watch(() => route.query.prompt, handleRoutePrompt)
watch(() => route.query.mode, handleRouteMode)
</script>

<template>
  <section class="assistant-page">
    <aside class="session-panel">
      <div>
        <p class="eyebrow">Sessions</p>
        <h2>AI 助手</h2>
      </div>
      <button class="button button-primary button-small" @click="startSession(currentMode)">
        新建会话
      </button>
      <div class="mode-tabs">
        <button :class="{ active: currentMode === 'agent' }" @click="switchMode('agent')">
          Agent
        </button>
        <button
          :class="{ active: currentMode === 'retrieval' }"
          @click="switchMode('retrieval')"
        >
          检索模式
        </button>
        <button :class="{ active: currentMode === 'quiz' }" @click="switchMode('quiz')">
          提问模式
        </button>
      </div>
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
            <span>
              {{
                session.mode === 'agent'
                  ? 'Agent'
                  : session.mode === 'retrieval'
                    ? '检索'
                    : '答题'
              }}
            </span>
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
          <p class="eyebrow">
            {{
              currentMode === 'agent'
                ? 'Agent workspace'
                : currentMode === 'retrieval'
                  ? 'Retrieval mode'
                  : 'Quiz mode'
            }}
          </p>
          <h1>{{ activeSession?.title || 'AI 助手' }}</h1>
        </div>
        <span v-if="currentMode === 'quiz'" class="quiz-badge">一问一答</span>
      </header>

      <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>
      <div ref="messageList" class="message-list">
        <div v-if="loading" class="chat-empty">正在加载会话…</div>
        <div v-else-if="messages.length === 0 && !question" class="chat-empty">
          {{
            currentMode === 'agent'
              ? '直接告诉 Agent 要查、录入、整理或管理什么。'
              : currentMode === 'retrieval'
                ? '询问你的知识库，回答会尽量引用你的知识条目。'
                : '开始一道新题，AI 会从你的知识库中选择内容。'
          }}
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
          <div
            v-if="message.extra?.kind === 'agent' && message.extra?.result_type === 'pending_action'"
            class="agent-action"
          >
            <strong>需要确认</strong>
            <p>{{ actionSummary(message) }}</p>
            <div
              v-if="actionStatus(message) === 'pending_confirmation'"
            >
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
            <span v-else>
              状态：{{ actionStatus(message) }}
            </span>
          </div>
          <div v-if="resultLink(message)" class="agent-result-actions">
            <RouterLink
              class="button button-quiet button-small"
              :to="resultLink(message)!"
            >
              {{ resultLabel(message) }}
            </RouterLink>
          </div>
          <div v-if="message.extra?.result_type === 'navigate' && message.extra?.target === 'quiz'" class="agent-result-actions">
            <button class="button button-quiet button-small" @click="switchMode('quiz')">
              进入提问模式
            </button>
          </div>
        </article>

        <article v-if="question" class="question-card">
          <span class="question-type">
            {{
              question.question_type === 'mcq'
                ? '选择题'
                : question.question_type === 'fill_blank'
                  ? '填空题'
                  : '简答题'
            }}
            · {{ question.difficulty }}
          </span>
          <h3>{{ question.question }}</h3>

          <div v-if="question.question_type === 'mcq'" class="mcq-launch">
            <p>选择题会在独立窗口中选择答案。</p>
            <button class="button button-primary" @click="showMcqModal = true">
              打开答题窗口
            </button>
          </div>
          <form
            v-else
            class="answer-form"
            @submit.prevent="submitAnswer()"
          >
            <textarea
              v-model="answerText"
              class="control textarea"
              rows="3"
              :placeholder="
                question.question_type === 'fill_blank' ? '填写答案' : '写出你的回答'
              "
            ></textarea>
            <button class="button button-primary" :disabled="answering">提交答案</button>
          </form>

          <div class="question-actions">
            <button class="text-button" @click="hintVisible = true">查看提示</button>
            <button class="text-button" @click="showExplanation">
              {{ explanationLoading ? '生成详解中…' : '查看详解' }}
            </button>
          </div>
          <p v-if="hintVisible" class="hint-box">{{ question.hint }}</p>
          <p v-if="explanation" class="explanation-box">{{ explanation }}</p>
          <div
            v-if="answerResult"
            :class="['answer-result', answerResult.is_correct ? 'correct' : 'incorrect']"
          >
            <strong>{{ answerResult.is_correct ? '回答正确' : '回答错误' }} · {{ answerResult.score }} 分</strong>
            <p>{{ answerResult.feedback }}</p>
            <p>正确答案：{{ answerResult.correct_answer }}</p>
            <button class="button button-quiet button-small" @click="loadNextQuestion">
              下一题
            </button>
          </div>
        </article>
      </div>

      <form
        v-if="currentMode !== 'quiz'"
        class="chat-composer"
        @submit.prevent="sendMessage"
      >
        <textarea
          v-model="input"
          class="control textarea"
          rows="2"
          :placeholder="
            currentMode === 'agent'
              ? '告诉 Agent 你要做什么，例如：录入知识、查找相似内容、删除类型'
              : '向你的知识库提问'
          "
          @keydown.enter.exact.prevent="sendMessage"
        ></textarea>
        <button class="button button-primary" :disabled="streaming || !input.trim()">
          {{ streaming ? '处理中…' : currentMode === 'agent' ? '交给 Agent' : '发送' }}
        </button>
      </form>
      <div v-else class="chat-composer quiz-composer">
        <span>每完成一题，再进入下一题。</span>
        <button class="button button-primary" :disabled="!!question && !answerResult" @click="loadNextQuestion">
          {{ question ? '生成下一题' : '开始答题' }}
        </button>
      </div>
    </main>

    <div v-if="showMcqModal && question?.question_type === 'mcq'" class="modal-backdrop">
      <section class="mcq-modal">
        <p class="eyebrow">Multiple choice</p>
        <h2>{{ question.question }}</h2>
        <div class="option-list">
          <button
            v-for="option in question.options"
            :key="option"
            :disabled="answering"
            @click="chooseOption(option)"
          >
            {{ option }}
          </button>
        </div>
        <button class="text-button" @click="showMcqModal = false">暂时关闭</button>
      </section>
    </div>
  </section>
</template>

<style scoped>
.assistant-page {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  width: min(1320px, calc(100% - 40px));
  min-height: calc(100vh - 110px);
  gap: 20px;
  margin: 0 auto;
  padding: 28px 0;
}

.session-panel,
.chat-panel {
  border: 1px solid var(--line);
  border-radius: 8px;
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

.mode-tabs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
  padding: 4px;
  border-radius: 4px;
  background: #efefe9;
}

.mode-tabs button {
  padding: 8px 4px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--muted);
  font-size: 11px;
}

.mode-tabs button.active {
  background: #fff;
  color: var(--ink);
}

.pending-action-list {
  display: grid;
  gap: 8px;
  padding: 10px;
  border: 1px solid #e5d3a8;
  border-radius: 6px;
  background: #fffaf0;
}

.pending-action-list > div:first-child {
  display: flex;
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

.pending-action-list article > div {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.pending-action-list a {
  color: var(--accent-strong);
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
  border-radius: 4px;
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

.session-actions button:hover {
  color: var(--ink);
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
  min-height: 650px;
  flex-direction: column;
  padding: 22px;
}

.chat-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--line);
}

.chat-heading h1 {
  margin: 4px 0 0;
  font-size: clamp(25px, 4vw, 38px);
  letter-spacing: -0.04em;
}

.quiz-badge {
  padding: 6px 10px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent-strong);
  font-size: 11px;
  font-weight: 700;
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
  max-width: min(720px, 86%);
  padding: 12px 15px;
  border-radius: 6px;
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
}

.message-bubble p {
  margin: 0;
}

.message-attachment {
  display: inline-block;
  margin-top: 8px;
  padding: 3px 7px;
  border: 1px solid rgb(255 255 255 / 36%);
  border-radius: 4px;
  font-size: 10px;
  opacity: 0.84;
}

.message-bubble.user {
  align-self: flex-end;
  border-bottom-right-radius: 2px;
  background: var(--accent-strong);
  color: #fff;
}

.message-bubble.assistant {
  align-self: flex-start;
  border: 1px solid var(--line);
  border-bottom-left-radius: 2px;
  background: #fff;
}

.citations {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 9px;
}

.citations span {
  padding: 4px 7px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent-strong);
  font-size: 10px;
}

.agent-action {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  padding: 12px;
  border: 1px solid #e2ca94;
  border-radius: 4px;
  background: #fff8e9;
  color: #6d5528;
  font-size: 12px;
}

.agent-action p {
  margin: 0;
  color: #806b3f;
}

.agent-action > div {
  display: flex;
  gap: 7px;
}

.agent-result-actions {
  margin-top: 9px;
}

.question-card {
  align-self: flex-start;
  width: min(760px, 94%);
  padding: 18px;
  border: 1px solid #b8d1c6;
  border-radius: 8px;
  background: #fbfffc;
}

.question-card h3 {
  margin: 8px 0 14px;
  font-size: 18px;
  line-height: 1.55;
}

.question-type {
  color: var(--accent-strong);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

.mcq-launch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.mcq-launch p {
  color: var(--muted);
  font-size: 12px;
}

.answer-form {
  display: grid;
  gap: 10px;
}

.textarea {
  padding-block: 10px;
  resize: vertical;
}

.question-actions {
  display: flex;
  gap: 16px;
  margin-top: 12px;
}

.hint-box,
.explanation-box {
  margin: 12px 0 0;
  padding: 12px;
  border-radius: 4px;
  background: #f7f2e7;
  color: #665735;
  font-size: 12px;
  line-height: 1.65;
}

.explanation-box {
  background: #eef4f1;
  color: #355a4d;
}

.answer-result {
  display: grid;
  gap: 7px;
  margin-top: 14px;
  padding: 13px;
  border-radius: 6px;
  font-size: 12px;
}

.answer-result p {
  margin: 0;
}

.answer-result.correct {
  background: #e7f4ed;
  color: #28664f;
}

.answer-result.incorrect {
  background: #faeae6;
  color: #943f2f;
}

.answer-result .button {
  width: fit-content;
  margin-top: 4px;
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
}

.quiz-composer {
  justify-content: space-between;
  color: var(--muted);
  font-size: 12px;
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: grid;
  padding: 20px;
  place-items: center;
  background: rgb(20 31 27 / 48%);
  backdrop-filter: blur(6px);
}

.mcq-modal {
  width: min(680px, 100%);
  padding: 28px;
  border-radius: 8px;
  background: var(--surface);
  box-shadow: 0 30px 90px rgb(14 31 24 / 28%);
}

.mcq-modal h2 {
  margin: 8px 0 22px;
  font-size: 24px;
  line-height: 1.55;
}

.option-list {
  display: grid;
  gap: 10px;
  margin-bottom: 18px;
}

.option-list button {
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: #fff;
  color: var(--ink);
  text-align: left;
}

.option-list button:hover {
  border-color: #8bb5a4;
  background: var(--accent-soft);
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
