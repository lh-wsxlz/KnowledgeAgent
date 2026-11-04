<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  ApiError,
  approveIngestJob,
  createCategory,
  createKnowledgeType,
  deleteKnowledge,
  getIngestJob,
  getKnowledge,
  ingestFile,
  ingestText,
  listCategories,
  listActiveIngestJobs,
  listKnowledge,
  listKnowledgeTypes,
  listRelatedKnowledge,
  reviseIngestDrafts,
  updateKnowledge,
  watchIngestJob,
  type Category,
  type IngestJob,
  type IngestJobEvent,
  type KnowledgeItem,
  type KnowledgeType,
} from '@/api'

const route = useRoute()
const router = useRouter()

const items = ref<KnowledgeItem[]>([])
const total = ref(0)
const offset = ref(0)
const limit = 12
const categories = ref<Category[]>([])
const types = ref<KnowledgeType[]>([])
const loading = ref(false)
const errorMessage = ref('')

const filters = reactive({
  category_id: null as number | null,
  date_from: '',
  date_to: '',
  title_keyword: '',
  content_keyword: '',
})

const ingestMode = ref<'text' | 'file'>('text')
const ingestForm = reactive({
  content: '',
  title: '',
  category_id: null as number | null,
  instruction: '',
})
const pendingFile = ref<File | null>(null)
const ingestBusy = ref(false)
const activeJob = ref<IngestJob | null>(null)
const jobEvents = ref<IngestJobEvent[]>([])
const reviewOpen = ref(false)
const drafts = ref<KnowledgeItem[]>([])
const revisionInstruction = ref('')
const jobError = ref('')
let jobSource: EventSource | null = null

const detail = ref<KnowledgeItem | null>(null)
const related = ref<KnowledgeItem[]>([])
const detailEdit = reactive({
  title: '',
  content: '',
  category_id: null as number | null,
  type_id: null as number | null,
})

const page = computed(() => Math.floor(offset.value / limit) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit)))
const categoryNames = computed(
  () => new Map(categories.value.map((item) => [item.id, item.name])),
)
const typeNames = computed(() => new Map(types.value.map((item) => [item.id, item.name])))
const latestJobMessage = computed(
  () => jobEvents.value.at(-1)?.message || activeJob.value?.stage || '等待处理',
)
const visibleJobEvents = computed(() => jobEvents.value.slice(-8))

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

async function loadMeta() {
  ;[categories.value, types.value] = await Promise.all([
    listCategories(),
    listKnowledgeTypes(),
  ])
}

async function loadItems() {
  loading.value = true
  errorMessage.value = ''
  try {
    const result = await listKnowledge({
      category_id: filters.category_id ?? undefined,
      date_from: filters.date_from || undefined,
      date_to: filters.date_to || undefined,
      title_keyword: filters.title_keyword || undefined,
      content_keyword: filters.content_keyword || undefined,
      offset: offset.value,
      limit,
    })
    items.value = result.items
    total.value = result.total
  } catch (error) {
    errorMessage.value = errorText(error, '知识列表加载失败')
  } finally {
    loading.value = false
  }
}

async function applyFilters() {
  offset.value = 0
  await loadItems()
}

async function addCategory() {
  const name = window.prompt('输入新的知识类别名称')
  if (!name?.trim()) return
  try {
    await createCategory(name.trim())
    await loadMeta()
  } catch (error) {
    errorMessage.value = errorText(error, '创建类别失败')
  }
}

async function addType() {
  const name = window.prompt('输入新的知识类型名称')
  if (!name?.trim()) return
  try {
    await createKnowledgeType(name.trim())
    await loadMeta()
  } catch (error) {
    errorMessage.value = errorText(error, '创建类型失败')
  }
}

function selectFile(event: Event) {
  pendingFile.value = (event.target as HTMLInputElement).files?.[0] ?? null
}

function closeJobSource() {
  jobSource?.close()
  jobSource = null
}

function lastEventId() {
  return jobEvents.value.at(-1)?.id ?? 0
}

function appendJobEvent(event: string, data: Record<string, unknown>) {
  const id = Number(data.event_id ?? 0)
  if (!id || jobEvents.value.some((item) => item.id === id)) {
    return
  }
  jobEvents.value.push({
    id,
    event,
    message: String(data.message ?? event),
    data,
    created_at: new Date().toISOString(),
  })
}

function watchJob(jobId: number, afterEventId = 0) {
  closeJobSource()
  jobError.value = ''
  jobSource = watchIngestJob(jobId, afterEventId, async (event, data) => {
    appendJobEvent(event, data)
    if (activeJob.value) {
      activeJob.value = {
        ...activeJob.value,
        status: String(data.status ?? activeJob.value.status),
        stage: String(data.stage ?? activeJob.value.stage),
        progress: Number(data.progress ?? activeJob.value.progress),
      }
    }
    if (event === 'completed') {
      closeJobSource()
      await openReview(jobId)
      await loadItems()
    }
    if (event === 'failed') {
      closeJobSource()
      jobError.value = String(data.message ?? '处理失败')
    }
  })
}

async function startIngest() {
  errorMessage.value = ''
  if (ingestMode.value === 'text' && !ingestForm.content.trim()) {
    errorMessage.value = '请输入知识内容'
    return
  }
  if (ingestMode.value === 'file' && !pendingFile.value) {
    errorMessage.value = '请选择一个文件'
    return
  }

  ingestBusy.value = true
  try {
    const job =
      ingestMode.value === 'file' && pendingFile.value
        ? await ingestFile({
            file: pendingFile.value,
            title: ingestForm.title || undefined,
            categoryId: ingestForm.category_id ?? undefined,
            instruction: ingestForm.instruction || undefined,
          })
        : await ingestText({
            content: ingestForm.content,
            title: ingestForm.title || undefined,
            category_id: ingestForm.category_id ?? undefined,
            instruction: ingestForm.instruction || undefined,
          })
    activeJob.value = job
    jobEvents.value = []
    watchJob(job.id)
    ingestForm.content = ''
    ingestForm.title = ''
    pendingFile.value = null
  } catch (error) {
    errorMessage.value = errorText(error, '提交失败')
  } finally {
    ingestBusy.value = false
  }
}

async function openReview(jobId: number) {
  try {
    const result = await getIngestJob(jobId)
    activeJob.value = result.job
    drafts.value = result.drafts
    jobEvents.value = result.events
    reviewOpen.value = true
  } catch (error) {
    errorMessage.value = errorText(error, '审核内容加载失败')
  }
}

async function saveDraft(draft: KnowledgeItem) {
  try {
    const updated = await updateKnowledge(draft.id, {
      title: draft.title,
      content: draft.content,
      category_id: draft.category_id,
      type_id: draft.type_id,
    })
    Object.assign(draft, updated)
  } catch (error) {
    errorMessage.value = errorText(error, '草稿保存失败')
  }
}

async function modifyWithAi() {
  if (!activeJob.value || !revisionInstruction.value.trim()) return
  try {
    await reviseIngestDrafts(
      activeJob.value.id,
      revisionInstruction.value.trim(),
      drafts.value.map((item) => item.id),
    )
    reviewOpen.value = false
    watchJob(activeJob.value.id, lastEventId())
  } catch (error) {
    errorMessage.value = errorText(error, 'AI 修改提交失败')
  }
}

async function approveAll() {
  if (!activeJob.value) return
  try {
    await Promise.all(drafts.value.map((draft) => saveDraft(draft)))
    await approveIngestJob(activeJob.value.id)
    reviewOpen.value = false
    activeJob.value = null
    jobEvents.value = []
    drafts.value = []
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '审核入库失败')
  }
}

async function openDetail(item: KnowledgeItem) {
  try {
    detail.value = await getKnowledge(item.id)
    detailEdit.title = detail.value.title
    detailEdit.content = detail.value.content
    detailEdit.category_id = detail.value.category_id
    detailEdit.type_id = detail.value.type_id
    related.value = await listRelatedKnowledge(item.id)
  } catch (error) {
    errorMessage.value = errorText(error, '知识详情加载失败')
  }
}

async function saveDetail() {
  if (!detail.value) return
  try {
    detail.value = await updateKnowledge(detail.value.id, {
      title: detailEdit.title,
      content: detailEdit.content,
      category_id: detailEdit.category_id,
      type_id: detailEdit.type_id,
    })
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '知识修改失败')
  }
}

async function removeDetail() {
  if (!detail.value || !window.confirm(`确定删除“${detail.value.title}”吗？`)) return
  try {
    await deleteKnowledge(detail.value.id)
    detail.value = null
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '知识删除失败')
  }
}

async function handleRouteJob() {
  const raw = route.query.reviewJob
  const jobId = typeof raw === 'string' ? Number(raw) : 0
  if (jobId > 0) {
    await openReview(jobId)
  }
}

async function recoverActiveJob() {
  try {
    const jobs = await listActiveIngestJobs()
    const latest = jobs[0]
    if (!latest) return
    const result = await getIngestJob(latest.id)
    activeJob.value = result.job
    jobEvents.value = result.events
    drafts.value = result.drafts
    if (result.job.status === 'pending_review') {
      reviewOpen.value = true
    } else {
      watchJob(result.job.id, lastEventId())
    }
  } catch (error) {
    errorMessage.value = errorText(error, '正在处理的任务恢复失败')
  }
}

function goPage(nextOffset: number) {
  offset.value = nextOffset
  void loadItems()
}

onMounted(async () => {
  try {
    await loadMeta()
    await loadItems()
    const raw = route.query.reviewJob
    if (typeof raw === 'string' && Number(raw) > 0) {
      await handleRouteJob()
    } else {
      await recoverActiveJob()
    }
  } catch (error) {
    errorMessage.value = errorText(error, '页面初始化失败')
  }
})

watch(
  () => route.query.reviewJob,
  () => {
    void handleRouteJob()
  },
)

onBeforeUnmount(closeJobSource)
</script>

<template>
  <section class="knowledge-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Knowledge library</p>
        <h1>知识库</h1>
        <p class="page-description">
          上传材料后由 AI 切块审核，确认草稿后才会进入正式知识库。
        </p>
      </div>
      <div class="heading-actions">
        <button class="button button-quiet button-small" @click="addCategory">
          新建类别
        </button>
        <button class="button button-quiet button-small" @click="addType">
          新建类型
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

    <div class="knowledge-layout">
      <aside class="panel ingest-panel">
        <p class="eyebrow">New material</p>
        <h2>录入知识</h2>
        <div class="segmented">
          <button
            :class="{ active: ingestMode === 'text' }"
            type="button"
            @click="ingestMode = 'text'"
          >
            粘贴文本
          </button>
          <button
            :class="{ active: ingestMode === 'file' }"
            type="button"
            @click="ingestMode = 'file'"
          >
            PDF / DOCX / TXT
          </button>
        </div>
        <form class="form-stack" @submit.prevent="startIngest">
          <textarea
            v-if="ingestMode === 'text'"
            v-model="ingestForm.content"
            class="control textarea"
            rows="10"
            placeholder="粘贴需要整理的文本"
          ></textarea>
          <label v-else class="upload-box">
            <input
              class="sr-only"
              type="file"
              accept=".pdf,.docx,.txt"
              @change="selectFile"
            />
            <strong>{{ pendingFile?.name || '选择单个文件' }}</strong>
            <span>支持 PDF、DOCX、TXT，最大 20 MB</span>
          </label>
          <label class="field">
            <span class="field-label">标题（可选，留空由 AI 生成）</span>
            <input v-model="ingestForm.title" class="control" type="text" />
          </label>
          <label class="field">
            <span class="field-label">类别</span>
            <select v-model="ingestForm.category_id" class="control">
              <option :value="null">暂不分类</option>
              <option v-for="category in categories" :key="category.id" :value="category.id">
                {{ category.name }}
              </option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">整理要求（可选）</span>
            <textarea
              v-model="ingestForm.instruction"
              class="control textarea"
              rows="3"
              placeholder="例如：保留公式，按操作步骤整理"
            ></textarea>
          </label>
          <button class="button button-primary button-block" :disabled="ingestBusy">
            {{ ingestBusy ? '正在提交…' : '提交 AI 审核' }}
          </button>
        </form>

        <div v-if="activeJob" class="job-progress">
          <div>
            <strong>{{ latestJobMessage }}</strong>
            <span>{{ activeJob.progress }}%</span>
          </div>
          <div class="progress-track">
            <span :style="{ width: `${activeJob.progress}%` }"></span>
          </div>
          <ol v-if="visibleJobEvents.length" class="job-event-log">
            <li v-for="event in visibleJobEvents" :key="event.id">
              <time>{{ new Date(event.created_at).toLocaleTimeString('zh-CN') }}</time>
              <span>{{ event.message }}</span>
            </li>
          </ol>
          <p v-if="jobError" class="message message-error">{{ jobError }}</p>
        </div>
      </aside>

      <div class="knowledge-main">
        <form class="panel filters" @submit.prevent="applyFilters">
          <input
            v-model="filters.title_keyword"
            class="control"
            placeholder="标题关键词"
          />
          <input
            v-model="filters.content_keyword"
            class="control"
            placeholder="内容关键词"
          />
          <select v-model="filters.category_id" class="control">
            <option :value="null">全部类别</option>
            <option v-for="category in categories" :key="category.id" :value="category.id">
              {{ category.name }}
            </option>
          </select>
          <input v-model="filters.date_from" class="control" type="date" />
          <input v-model="filters.date_to" class="control" type="date" />
          <button class="button button-primary">查询</button>
        </form>

        <div v-if="loading" class="empty-state">正在加载知识…</div>
        <div v-else-if="items.length === 0" class="empty-state">
          还没有已入库的知识，先上传一份材料吧。
        </div>
        <div v-else class="knowledge-grid">
          <button
            v-for="item in items"
            :key="item.id"
            class="knowledge-card"
            type="button"
            @click="openDetail(item)"
          >
            <span class="card-meta">
              {{ categories.find((category) => category.id === item.category_id)?.name || '未分类' }}
              ·
              {{ types.find((type) => type.id === item.type_id)?.name || '未分类类型' }}
            </span>
            <strong>{{ item.title }}</strong>
            <p>{{ item.content }}</p>
            <span class="card-date">{{ new Date(item.created_at).toLocaleDateString('zh-CN') }}</span>
          </button>
        </div>

        <div class="pagination">
          <button
            class="button button-quiet button-small"
            :disabled="offset === 0"
            @click="goPage(Math.max(0, offset - limit))"
          >
            上一页
          </button>
          <span>第 {{ page }} / {{ pageCount }} 页，共 {{ total }} 条</span>
          <button
            class="button button-quiet button-small"
            :disabled="offset + limit >= total"
            @click="goPage(offset + limit)"
          >
            下一页
          </button>
        </div>
      </div>
    </div>

    <div v-if="reviewOpen && activeJob" class="modal-backdrop">
      <section class="modal review-modal">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">Review batch</p>
            <h2>审核 AI 知识草稿</h2>
            <p>整批确认后才会入库。可直接修改每个片段，也可以让 AI 按你的要求统一重写。</p>
          </div>
          <button class="text-button" type="button" @click="reviewOpen = false">关闭</button>
        </div>
        <div class="revision-row">
          <input
            v-model="revisionInstruction"
            class="control"
            placeholder="告诉 AI 如何修改，例如：更简洁，类型改为方法"
          />
          <button class="button button-quiet" @click="modifyWithAi">AI 修改</button>
        </div>
        <div class="draft-list">
          <article v-for="draft in drafts" :key="draft.id" class="draft-card">
            <input v-model="draft.title" class="control" />
            <textarea v-model="draft.content" class="control textarea" rows="6"></textarea>
            <div class="draft-grid">
              <select v-model="draft.category_id" class="control">
                <option :value="null">未分类</option>
                <option v-for="category in categories" :key="category.id" :value="category.id">
                  {{ category.name }}
                </option>
              </select>
              <select v-model="draft.type_id" class="control">
                <option :value="null">未分类类型</option>
                <option v-for="type in types" :key="type.id" :value="type.id">
                  {{ type.name }}
                </option>
              </select>
              <button class="button button-quiet button-small" @click="saveDraft(draft)">
                保存此条
              </button>
            </div>
            <ul v-if="draft.ai_notes?.length" class="notes">
              <li v-for="(note, index) in draft.ai_notes" :key="index">
                {{ note.kind }}：{{ note.message }}
              </li>
            </ul>
          </article>
        </div>
        <div class="modal-actions">
          <button class="button button-quiet" @click="reviewOpen = false">稍后审核</button>
          <button class="button button-primary" @click="approveAll">
            整批通过并入库
          </button>
        </div>
      </section>
    </div>

    <div v-if="detail" class="modal-backdrop">
      <section class="modal detail-modal">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">Knowledge detail</p>
            <h2>知识详情</h2>
          </div>
          <button class="text-button" type="button" @click="detail = null">关闭</button>
        </div>
        <input v-model="detailEdit.title" class="control" />
        <textarea v-model="detailEdit.content" class="control textarea" rows="14"></textarea>
        <div class="draft-grid">
          <select v-model="detailEdit.category_id" class="control">
            <option :value="null">未分类</option>
            <option v-for="category in categories" :key="category.id" :value="category.id">
              {{ category.name }}
            </option>
          </select>
          <select v-model="detailEdit.type_id" class="control">
            <option :value="null">未分类类型</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
        </div>
        <div v-if="related.length" class="related-list">
          <span class="field-label">相关条目</span>
          <button
            v-for="entry in related"
            :key="entry.id"
            class="related-item"
            @click="openDetail(entry)"
          >
            {{ entry.title }}
          </button>
        </div>
        <div class="modal-actions">
          <button class="button button-quiet" @click="removeDetail">删除</button>
          <button class="button button-primary" @click="saveDetail">保存修改</button>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.knowledge-page {
  width: min(1320px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(30px, 5vw, 64px) 0;
}

.page-heading,
.heading-actions,
.pagination,
.modal-heading,
.modal-actions,
.revision-row,
.draft-grid {
  display: flex;
  align-items: center;
}

.page-heading {
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 26px;
}

.page-heading h1 {
  margin: 5px 0 8px;
  font-size: clamp(38px, 5vw, 64px);
  letter-spacing: -0.055em;
}

.page-description,
.modal-heading p {
  margin: 0;
  color: var(--muted);
  line-height: 1.6;
}

.heading-actions {
  gap: 8px;
}

.knowledge-layout {
  display: grid;
  grid-template-columns: 330px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.panel {
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 20px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.ingest-panel {
  position: sticky;
  top: 94px;
}

.ingest-panel h2 {
  margin: 5px 0 18px;
  font-size: 25px;
}

.segmented {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  margin-bottom: 16px;
  padding: 4px;
  border-radius: 11px;
  background: #f0efe9;
}

.segmented button {
  padding: 8px 6px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  font-size: 11px;
}

.segmented button.active {
  background: #fff;
  color: var(--ink);
  box-shadow: 0 3px 10px rgb(30 41 38 / 8%);
}

.textarea {
  padding-block: 11px;
  resize: vertical;
}

.upload-box {
  display: grid;
  min-height: 130px;
  place-content: center;
  gap: 7px;
  padding: 20px;
  border: 1px dashed #b6c3bd;
  border-radius: 14px;
  background: #fbfcf8;
  text-align: center;
  cursor: pointer;
}

.upload-box span {
  color: var(--muted);
  font-size: 11px;
}

.job-progress {
  display: grid;
  gap: 8px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}

.job-progress > div:first-child {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
}

.progress-track {
  height: 6px;
  overflow: hidden;
  border-radius: 999px;
  background: #edf0eb;
}

.progress-track span {
  display: block;
  height: 100%;
  background: var(--accent);
  transition: width 240ms ease;
}

.job-event-log {
  display: grid;
  gap: 7px;
  max-height: 190px;
  margin: 4px 0 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}

.job-event-log li {
  display: grid;
  grid-template-columns: 52px 1fr;
  gap: 7px;
  padding: 7px 8px;
  border-radius: 8px;
  background: #f7f8f4;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.5;
}

.job-event-log time {
  color: #9aa29e;
}

.knowledge-main {
  display: grid;
  gap: 18px;
}

.filters {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr)) auto;
  gap: 9px;
  padding: 14px;
}

.filters .control {
  min-height: 40px;
  font-size: 12px;
}

.knowledge-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.knowledge-card {
  display: grid;
  min-height: 190px;
  gap: 10px;
  padding: 20px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: var(--surface);
  color: var(--ink);
  text-align: left;
}

.knowledge-card:hover {
  border-color: #a9c6ba;
  transform: translateY(-2px);
}

.knowledge-card strong {
  font-size: 18px;
  letter-spacing: -0.02em;
}

.knowledge-card p {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

.card-meta,
.card-date {
  color: #8b9691;
  font-size: 10px;
}

.card-date {
  margin-top: auto;
}

.pagination {
  justify-content: space-between;
  color: var(--muted);
  font-size: 12px;
}

.empty-state {
  display: grid;
  min-height: 300px;
  place-items: center;
  border: 1px dashed var(--line);
  border-radius: 20px;
  color: var(--muted);
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: grid;
  padding: 20px;
  overflow-y: auto;
  place-items: center;
  background: rgb(23 30 27 / 42%);
  backdrop-filter: blur(5px);
}

.modal {
  display: grid;
  width: min(900px, 100%);
  max-height: calc(100vh - 40px);
  gap: 16px;
  overflow-y: auto;
  padding: 26px;
  border-radius: 22px;
  background: var(--surface);
  box-shadow: 0 30px 90px rgb(14 31 24 / 25%);
}

.modal-heading {
  justify-content: space-between;
  gap: 20px;
}

.modal-heading h2 {
  margin: 4px 0 6px;
  font-size: 28px;
}

.revision-row {
  gap: 8px;
}

.revision-row .control {
  flex: 1;
}

.draft-list {
  display: grid;
  gap: 14px;
}

.draft-card {
  display: grid;
  gap: 10px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 15px;
  background: #fff;
}

.draft-grid {
  grid-template-columns: 1fr 1fr auto;
  gap: 8px;
}

.notes {
  margin: 0;
  padding: 10px 12px 10px 28px;
  border-radius: 10px;
  background: #f8f4e9;
  color: #74613b;
  font-size: 12px;
  line-height: 1.55;
}

.modal-actions {
  justify-content: flex-end;
  gap: 9px;
}

.related-list {
  display: grid;
  gap: 6px;
  padding-top: 8px;
}

.related-item {
  padding: 9px 11px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #fff;
  color: var(--accent-strong);
  text-align: left;
  font-size: 12px;
}

@media (max-width: 1080px) {
  .knowledge-layout {
    grid-template-columns: 1fr;
  }

  .ingest-panel {
    position: static;
  }

  .filters {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .knowledge-page {
    width: min(100% - 28px, 1320px);
  }

  .page-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .knowledge-grid,
  .filters,
  .draft-grid {
    grid-template-columns: 1fr;
  }

  .revision-row {
    align-items: stretch;
    flex-direction: column;
  }
}
</style>
