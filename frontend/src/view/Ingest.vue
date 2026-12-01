<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import ReviewBatchModal from '@/components/ReviewBatchModal.vue'
import {
  ApiError,
  getIngestJob,
  ingestFile,
  ingestText,
  listActiveIngestJobs,
  watchIngestJob,
  type IngestJob,
  type IngestJobEvent,
  type KnowledgeItem,
} from '@/api'

const route = useRoute()
const mode = ref<'text' | 'file'>('text')
const form = reactive({
  content: '',
  title: '',
  tags: '',
  instruction: '',
})
const pendingFile = ref<File | null>(null)
const busy = ref(false)
const errorMessage = ref('')
const activeJob = ref<IngestJob | null>(null)
const jobEvents = ref<IngestJobEvent[]>([])
const jobError = ref('')
const reviewJob = ref<IngestJob | null>(null)
const reviewDrafts = ref<KnowledgeItem[]>([])
const reviewOpen = ref(false)
let jobSource: EventSource | null = null

const latestMessage = computed(
  () => jobEvents.value.at(-1)?.message || activeJob.value?.stage || '等待开始',
)
const visibleEvents = computed(() => jobEvents.value.slice(-10))

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function parseTags(value: string) {
  return value
    .split(/[\n,，]+/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function notifyReviewChanged() {
  window.dispatchEvent(new Event('review-status-changed'))
}

function closeSource() {
  jobSource?.close()
  jobSource = null
}

function appendEvent(event: string, data: Record<string, unknown>) {
  const id = Number(data.event_id ?? 0)
  if (!id || jobEvents.value.some((item) => item.id === id)) return
  jobEvents.value.push({
    id,
    event,
    message: String(data.message ?? event),
    data,
    created_at: new Date().toISOString(),
  })
}

async function openReview(jobId: number) {
  const detail = await getIngestJob(jobId)
  activeJob.value = detail.job
  jobEvents.value = detail.events
  reviewJob.value = detail.job
  reviewDrafts.value = detail.drafts
  reviewOpen.value = detail.drafts.length > 0
}

function watchJob(jobId: number, afterEventId = 0) {
  closeSource()
  jobError.value = ''
  jobSource = watchIngestJob(jobId, afterEventId, async (event, data) => {
    appendEvent(event, data)
    if (activeJob.value) {
      activeJob.value = {
        ...activeJob.value,
        status: String(data.status ?? activeJob.value.status),
        stage: String(data.stage ?? activeJob.value.stage),
        progress: Number(data.progress ?? activeJob.value.progress),
      }
    }
    if (event === 'completed') {
      closeSource()
      notifyReviewChanged()
      await openReview(jobId)
    }
    if (event === 'failed') {
      closeSource()
      jobError.value = String(data.message ?? '处理失败')
    }
  })
}

async function submit() {
  if (mode.value === 'text' && !form.content.trim()) {
    errorMessage.value = '请输入知识内容'
    return
  }
  if (mode.value === 'file' && !pendingFile.value) {
    errorMessage.value = '请选择文件'
    return
  }
  busy.value = true
  errorMessage.value = ''
  try {
    const job =
      mode.value === 'file' && pendingFile.value
        ? await ingestFile({
            file: pendingFile.value,
            title: form.title || undefined,
            tags: parseTags(form.tags),
            instruction: form.instruction || undefined,
          })
        : await ingestText({
            content: form.content,
            title: form.title || undefined,
            tags: parseTags(form.tags),
            instruction: form.instruction || undefined,
          })
    activeJob.value = job
    jobEvents.value = []
    watchJob(job.id)
    form.content = ''
    form.title = ''
    form.tags = ''
    pendingFile.value = null
  } catch (error) {
    errorMessage.value = errorText(error, '提交知识失败')
  } finally {
    busy.value = false
  }
}

function selectFile(event: Event) {
  pendingFile.value = (event.target as HTMLInputElement).files?.[0] ?? null
}

async function recoverJob() {
  const jobs = await listActiveIngestJobs()
  const latest = jobs[0]
  if (!latest) return
  const detail = await getIngestJob(latest.id)
  activeJob.value = detail.job
  jobEvents.value = detail.events
  if (detail.job.status === 'pending_review' && detail.drafts.length) {
    reviewJob.value = detail.job
    reviewDrafts.value = detail.drafts
    reviewOpen.value = true
  } else {
    watchJob(detail.job.id, detail.events.at(-1)?.id ?? 0)
  }
}

function handleReviewChanged(job: IngestJob, drafts: KnowledgeItem[]) {
  activeJob.value = job
  reviewJob.value = job
  reviewDrafts.value = drafts
  reviewOpen.value = drafts.length > 0
  notifyReviewChanged()
}

function handleReviewCompleted(job: IngestJob) {
  reviewOpen.value = false
  reviewJob.value = null
  reviewDrafts.value = []
  activeJob.value = job
  notifyReviewChanged()
}

function handleRevision(job: IngestJob, eventId: number) {
  reviewOpen.value = false
  activeJob.value = job
  watchJob(job.id, eventId)
}

async function handleRouteJob() {
  const raw = route.query.reviewJob
  const jobId = typeof raw === 'string' ? Number(raw) : 0
  if (jobId > 0) {
    try {
      await openReview(jobId)
    } catch (error) {
      errorMessage.value = errorText(error, '待审核批次加载失败')
    }
  }
}

onMounted(async () => {
  try {
    await handleRouteJob()
    if (!reviewOpen.value) await recoverJob()
  } catch (error) {
    errorMessage.value = errorText(error, '录入页面初始化失败')
  }
})

watch(
  () => route.query.reviewJob,
  () => void handleRouteJob(),
)

onBeforeUnmount(closeSource)
</script>

<template>
  <section class="ingest-page">
    <header class="page-heading">
      <div>
        <h1>录入知识</h1>
        <p>文本或文件会先经过 AI 整理，确认后才会进入知识库。</p>
      </div>
      <RouterLink class="button button-quiet" :to="{ name: 'knowledge' }">
        返回知识库
      </RouterLink>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

    <div class="ingest-layout">
      <section class="entry-panel">
        <div class="mode-switch">
          <button :class="{ active: mode === 'text' }" @click="mode = 'text'">
            粘贴文本
          </button>
          <button :class="{ active: mode === 'file' }" @click="mode = 'file'">
            上传文件
          </button>
        </div>

        <form class="entry-form" @submit.prevent="submit">
          <textarea
            v-if="mode === 'text'"
            v-model="form.content"
            class="control textarea main-input"
            placeholder="输入知识点、问答、笔记或长文本"
          ></textarea>
          <label v-else class="file-drop">
            <input
              class="sr-only"
              type="file"
              accept=".pdf,.docx,.txt"
              @change="selectFile"
            />
            <strong>{{ pendingFile?.name || '选择 PDF、DOCX 或 TXT 文件' }}</strong>
            <span>单个文件最大 20 MB</span>
          </label>

          <div class="form-grid">
            <label class="field">
              <span class="field-label">标题</span>
              <input
                v-model="form.title"
                class="control"
                placeholder="可选，留空由 AI 生成"
              />
            </label>
            <label class="field">
              <span class="field-label">标签</span>
              <input
                v-model="form.tags"
                class="control"
                placeholder="MySQL, 索引, 面试"
              />
            </label>
          </div>

          <label class="field">
            <span class="field-label">整理要求</span>
            <textarea
              v-model="form.instruction"
              class="control textarea"
              rows="3"
              placeholder="例如：保留问答关系，合并重复内容"
            ></textarea>
          </label>

          <div class="submit-row">
            <span>提交后会持续处理，切换页面不会中断任务。</span>
            <button class="button button-primary" :disabled="busy">
              {{ busy ? '正在提交…' : '提交 AI 审核' }}
            </button>
          </div>
        </form>
      </section>

      <aside class="status-panel">
        <span class="section-label">处理状态</span>
        <template v-if="activeJob">
          <div class="status-heading">
            <h2>{{ latestMessage }}</h2>
            <strong>{{ activeJob.progress }}%</strong>
          </div>
          <div class="progress-track">
            <span :style="{ width: `${activeJob.progress}%` }"></span>
          </div>
          <ol v-if="visibleEvents.length" class="event-list">
            <li v-for="event in visibleEvents" :key="event.id">
              <time>{{ new Date(event.created_at).toLocaleTimeString('zh-CN') }}</time>
              <span>{{ event.message }}</span>
            </li>
          </ol>
          <p v-if="jobError" class="message message-error">{{ jobError }}</p>
          <button
            v-if="reviewJob && reviewDrafts.length"
            class="button button-quiet button-block"
            @click="reviewOpen = true"
          >
            打开待审核知识 {{ reviewDrafts.length }} 条
          </button>
        </template>
        <p v-else class="status-idle">提交内容后，这里会显示 AI 当前步骤、耗时和 Token 使用情况。</p>
      </aside>
    </div>

    <ReviewBatchModal
      v-if="reviewOpen && reviewJob"
      :job="reviewJob"
      :drafts="reviewDrafts"
      :last-event-id="jobEvents.at(-1)?.id ?? 0"
      @close="reviewOpen = false"
      @changed="handleReviewChanged"
      @completed="handleReviewCompleted"
      @revision="handleRevision"
    />
  </section>
</template>

<style scoped>
.ingest-page {
  width: min(1180px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(32px, 5vw, 64px) 0 72px;
}

.page-heading,
.submit-row,
.status-heading,
.mode-switch,
.form-grid {
  display: flex;
  align-items: center;
}

.page-heading {
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 28px;
}

.page-heading h1 {
  margin: 0 0 8px;
  font-size: clamp(38px, 5vw, 64px);
  line-height: 1;
  letter-spacing: -0.055em;
}

.page-heading p {
  margin: 0;
  color: var(--muted);
}

.ingest-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(300px, 0.75fr);
  gap: 20px;
  align-items: start;
}

.entry-panel,
.status-panel {
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.entry-panel {
  padding: 24px;
}

.mode-switch {
  width: fit-content;
  gap: 3px;
  margin-bottom: 20px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 2px;
  background: #f2f1eb;
}

.mode-switch button {
  min-height: 34px;
  padding: 0 14px;
  border: 0;
  border-radius: 1px;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
}

.mode-switch button.active {
  background: #fff;
  color: var(--ink);
  box-shadow: 0 2px 8px rgb(30 41 38 / 8%);
}

.entry-form {
  display: grid;
  gap: 18px;
}

.main-input {
  min-height: 260px;
  padding-block: 14px;
  line-height: 1.75;
  resize: vertical;
}

.textarea {
  resize: vertical;
}

.file-drop {
  display: grid;
  min-height: 260px;
  place-content: center;
  gap: 7px;
  padding: 24px;
  border: 1px dashed #aab9b2;
  border-radius: 2px;
  background: #faf9f4;
  text-align: center;
  cursor: pointer;
}

.file-drop span {
  color: var(--muted);
  font-size: 12px;
}

.form-grid {
  gap: 14px;
}

.form-grid .field {
  flex: 1;
}

.submit-row {
  justify-content: space-between;
  gap: 20px;
  padding-top: 6px;
}

.submit-row span {
  max-width: 42ch;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.55;
}

.status-panel {
  position: sticky;
  top: 96px;
  display: grid;
  gap: 15px;
  padding: 22px;
}

.section-label {
  color: var(--muted);
  font-size: 11px;
  font-weight: 750;
}

.status-heading {
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.status-heading h2 {
  margin: 0;
  font-size: 18px;
  line-height: 1.45;
}

.status-heading strong {
  font-variant-numeric: tabular-nums;
  color: var(--accent-strong);
}

.progress-track {
  height: 4px;
  overflow: hidden;
  background: #ebece7;
}

.progress-track span {
  display: block;
  height: 100%;
  background: var(--accent);
  transition: width 220ms ease;
}

.event-list {
  display: grid;
  gap: 8px;
  max-height: 380px;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}

.event-list li {
  display: grid;
  grid-template-columns: 54px 1fr;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px solid #ecebe5;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.5;
}

.event-list time {
  font-variant-numeric: tabular-nums;
}

.status-idle {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.75;
}

@media (max-width: 900px) {
  .ingest-layout {
    grid-template-columns: 1fr;
  }

  .status-panel {
    position: static;
  }
}

@media (max-width: 640px) {
  .ingest-page {
    width: min(100% - 28px, 1180px);
  }

  .page-heading,
  .submit-row,
  .form-grid {
    align-items: stretch;
    flex-direction: column;
  }

  .entry-panel {
    padding: 18px;
  }
}
</style>

