<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import {
  ApiError,
  approveIngestJob,
  approveReviewDrafts,
  batchUpdateKnowledge,
  createKnowledgeType,
  deleteKnowledge,
  deleteReviewDraft,
  deleteReviewDrafts,
  getIngestJob,
  getKnowledge,
  ingestFile,
  ingestText,
  listActiveIngestJobs,
  listKnowledge,
  listKnowledgeTypes,
  deleteKnowledgeQueryLink,
  listRelatedKnowledge,
  mergeKnowledgeTypes,
  reviseIngestDrafts,
  setReviewDraftsType,
  updateKnowledge,
  watchIngestJob,
  type IngestJob,
  type IngestJobEvent,
  type KnowledgeItem,
  type KnowledgeType,
} from '@/api'

const route = useRoute()

const items = ref<KnowledgeItem[]>([])
const total = ref(0)
const offset = ref(0)
const limit = 12
const types = ref<KnowledgeType[]>([])
const loading = ref(false)
const errorMessage = ref('')

const filters = reactive({
  query: '',
  type_id: null as number | null,
  date_from: '',
  date_to: '',
})

const ingestMode = ref<'text' | 'file'>('text')
const ingestForm = reactive({
  content: '',
  title: '',
  tags: '',
  instruction: '',
})
const pendingFile = ref<File | null>(null)
const ingestBusy = ref(false)
const activeJob = ref<IngestJob | null>(null)
const jobEvents = ref<IngestJobEvent[]>([])
const jobError = ref('')
let jobSource: EventSource | null = null

const reviewOpen = ref(false)
const drafts = ref<KnowledgeItem[]>([])
const draftTags = ref<Record<number, string>>({})
const deletingDraftId = ref<number | null>(null)
const revisionInstruction = ref('')
const selectedDraftIds = ref<number[]>([])
const reviewBatchTypeId = ref<number | null>(null)
const bulkBusy = ref(false)

const detail = ref<KnowledgeItem | null>(null)
const savingDetail = ref(false)
const related = ref<KnowledgeItem[]>([])
const detailEdit = reactive({
  title: '',
  tags: '',
  content: '',
  summary: '',
  type_id: null as number | null,
  content_format: 'mixed',
})
const selectedItemIds = ref<number[]>([])
const knowledgeBatchTypeId = ref<number | null>(null)

const page = computed(() => Math.floor(offset.value / limit) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit)))
const latestJobMessage = computed(
  () => jobEvents.value.at(-1)?.message || activeJob.value?.stage || '等待处理',
)
const visibleJobEvents = computed(() => jobEvents.value.slice(-8))
const selectedDrafts = computed(() =>
  drafts.value.filter((item) => selectedDraftIds.value.includes(item.id)),
)
const allDraftsSelected = computed(
  () => drafts.value.length > 0 && selectedDrafts.value.length === drafts.value.length,
)
const allItemsSelected = computed(
  () => items.value.length > 0 && selectedItemIds.value.length === items.value.length,
)
function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function notifyReviewStatusChanged() {
  window.dispatchEvent(new Event('review-status-changed'))
}

function toggleDraftSelection(id: number, checked: boolean) {
  selectedDraftIds.value = checked
    ? [...new Set([...selectedDraftIds.value, id])]
    : selectedDraftIds.value.filter((item) => item !== id)
}

function toggleAllDrafts() {
  selectedDraftIds.value = allDraftsSelected.value
    ? []
    : drafts.value.map((item) => item.id)
}

function toggleItemSelection(id: number, checked: boolean) {
  selectedItemIds.value = checked
    ? [...new Set([...selectedItemIds.value, id])]
    : selectedItemIds.value.filter((item) => item !== id)
}

function toggleAllItems() {
  selectedItemIds.value = allItemsSelected.value
    ? []
    : items.value.map((item) => item.id)
}

function parseAliases(value: string): string[] {
  return value
    .split(/[\n,，]+/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function knowledgeLabel(item: KnowledgeItem): string {
  return item.title || item.query_links[0]?.question_text || `知识 ${item.id}`
}

function listText(values: string[]): string {
  return values.join('\n')
}

function confidenceText(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) && value > 0
    ? `置信度 ${Math.round(value * 100)}%`
    : ''
}

async function loadMeta() {
  types.value = await listKnowledgeTypes()
}

async function loadItems() {
  loading.value = true
  errorMessage.value = ''
  try {
    const result = await listKnowledge({
      type_id: filters.type_id ?? undefined,
      date_from: filters.date_from || undefined,
      date_to: filters.date_to || undefined,
      query: filters.query || undefined,
      offset: offset.value,
      limit,
    })
    items.value = result.items
    total.value = result.total
    selectedItemIds.value = []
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

async function createTypePath(promptText = '输入类型名称，例如 MySQL') {
  const input = window.prompt(promptText)
  if (!input?.trim()) return null
  try {
    const created = await createKnowledgeType({
      name: input.trim(),
    })
    await loadMeta()
    return created
  } catch (error) {
    errorMessage.value = errorText(error, '创建类型失败')
    return null
  }
}

async function mergeType() {
  const source = window.prompt('输入要合并的源类型名称')
  if (!source) return
  const target = window.prompt('输入目标类型名称')
  if (!target) return
  const sourceType = types.value.find((item) => item.name === source.trim())
  const targetType = types.value.find((item) => item.name === target.trim())
  if (!sourceType || !targetType) {
    errorMessage.value = '源类型或目标类型不存在'
    return
  }
  try {
    await mergeKnowledgeTypes(sourceType.id, targetType.id)
    await Promise.all([loadMeta(), loadItems()])
  } catch (error) {
    errorMessage.value = errorText(error, '合并类型失败')
  }
}

function selectFile(event: Event) {
  pendingFile.value = (event.target as HTMLInputElement).files?.[0] ?? null
}

function closeJobSource() {
  jobSource?.close()
  jobSource = null
}

function appendJobEvent(event: string, data: Record<string, unknown>) {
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
  if (ingestMode.value === 'text' && !ingestForm.content.trim()) {
    errorMessage.value = '请输入知识内容'
    return
  }
  if (ingestMode.value === 'file' && !pendingFile.value) {
    errorMessage.value = '请选择一个文件'
    return
  }
  ingestBusy.value = true
  errorMessage.value = ''
  const tags = parseAliases(ingestForm.tags)
  try {
    const job =
      ingestMode.value === 'file' && pendingFile.value
        ? await ingestFile({
            file: pendingFile.value,
            title: ingestForm.title || undefined,
            tags,
            instruction: ingestForm.instruction || undefined,
          })
        : await ingestText({
            content: ingestForm.content,
            title: ingestForm.title || undefined,
            tags,
            instruction: ingestForm.instruction || undefined,
          })
    activeJob.value = job
    jobEvents.value = []
    watchJob(job.id)
    ingestForm.content = ''
    ingestForm.title = ''
    ingestForm.tags = ''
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
    jobEvents.value = result.events
    drafts.value = result.drafts
    selectedDraftIds.value = []
    reviewBatchTypeId.value = null
    draftTags.value = Object.fromEntries(
      result.drafts.map((draft) => [draft.id, listText(draft.tags)]),
    )
    reviewOpen.value = true
  } catch (error) {
    errorMessage.value = errorText(error, '审核内容加载失败')
  }
}

async function saveDraft(draft: KnowledgeItem): Promise<boolean> {
  try {
    const updated = await updateKnowledge(draft.id, {
      title: draft.title || null,
      tags: parseAliases(draftTags.value[draft.id] || ''),
      content: draft.content,
      type_id: draft.type_id,
      content_format: draft.content_format,
      summary: draft.summary,
    })
    Object.assign(draft, updated)
    draftTags.value[draft.id] = listText(updated.tags)
    return true
  } catch (error) {
    errorMessage.value = errorText(error, '草稿保存失败')
    return false
  }
}

async function removeDraft(draft: KnowledgeItem) {
  if (!activeJob.value) return
  if (!window.confirm(`确定删除待审核条目“${knowledgeLabel(draft)}”吗？`)) return
  deletingDraftId.value = draft.id
  try {
    const job = await deleteReviewDraft(activeJob.value.id, draft.id)
    drafts.value = drafts.value.filter((item) => item.id !== draft.id)
    selectedDraftIds.value = selectedDraftIds.value.filter((item) => item !== draft.id)
    delete draftTags.value[draft.id]
    activeJob.value = job
    if (!drafts.value.length) {
      reviewOpen.value = false
      activeJob.value = null
      jobEvents.value = []
      notifyReviewStatusChanged()
    }
  } catch (error) {
    errorMessage.value = errorText(error, '待审核条目删除失败')
  } finally {
    deletingDraftId.value = null
  }
}

async function createTypeForDraft(draft: KnowledgeItem) {
  const created = await createTypePath('输入新类型名称，例如 MySQL')
  if (created) draft.type_id = created.id
}

async function modifyWithAi() {
  if (!activeJob.value || !revisionInstruction.value.trim()) return
  try {
    const targetIds = selectedDraftIds.value.length
      ? selectedDraftIds.value
      : drafts.value.map((item) => item.id)
    await reviseIngestDrafts(
      activeJob.value.id,
      revisionInstruction.value.trim(),
      targetIds,
    )
    reviewOpen.value = false
    watchJob(activeJob.value.id, jobEvents.value.at(-1)?.id ?? 0)
  } catch (error) {
    errorMessage.value = errorText(error, 'AI 修改提交失败')
  }
}

async function batchSetDraftType() {
  if (!activeJob.value || !selectedDrafts.value.length) return
  bulkBusy.value = true
  try {
    const updated = await setReviewDraftsType(
      activeJob.value.id,
      selectedDrafts.value.map((item) => item.id),
      reviewBatchTypeId.value,
    )
    const byId = new Map(updated.map((item) => [item.id, item]))
    for (const draft of drafts.value) {
      const next = byId.get(draft.id)
      if (!next) continue
      draft.type_id = next.type_id
      draft.type_name = next.type_name
      draft.suggested_type_name = next.suggested_type_name
      draft.type_confidence = next.type_confidence
      draft.type_reason = next.type_reason
    }
  } catch (error) {
    errorMessage.value = errorText(error, '批量修改类型失败')
  } finally {
    bulkBusy.value = false
  }
}

async function removeSelectedDrafts() {
  if (!activeJob.value || !selectedDrafts.value.length) return
  if (!window.confirm(`确定删除选中的 ${selectedDrafts.value.length} 条草稿吗？`)) {
    return
  }
  bulkBusy.value = true
  try {
    const ids = new Set(selectedDraftIds.value)
    const job = await deleteReviewDrafts(activeJob.value.id, [...ids])
    drafts.value = drafts.value.filter((item) => !ids.has(item.id))
    selectedDraftIds.value = []
    activeJob.value = job
    if (!drafts.value.length) {
      reviewOpen.value = false
      activeJob.value = null
      jobEvents.value = []
      notifyReviewStatusChanged()
    }
  } catch (error) {
    errorMessage.value = errorText(error, '批量删除草稿失败')
  } finally {
    bulkBusy.value = false
  }
}

async function approveSelectedDrafts() {
  if (!activeJob.value || !selectedDrafts.value.length) return
  bulkBusy.value = true
  try {
    const selectedIds = selectedDrafts.value.map((item) => item.id)
    const saved = await Promise.all(selectedDrafts.value.map(saveDraft))
    if (!saved.every(Boolean)) return
    const job = await approveReviewDrafts(activeJob.value.id, selectedIds)
    const approved = new Set(selectedIds)
    drafts.value = drafts.value.filter((item) => !approved.has(item.id))
    selectedDraftIds.value = []
    activeJob.value = job
    notifyReviewStatusChanged()
    if (job.status === 'completed') {
      reviewOpen.value = false
      activeJob.value = null
      jobEvents.value = []
    }
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '批量入库失败')
  } finally {
    bulkBusy.value = false
  }
}

async function approveAll() {
  if (!activeJob.value) return
  try {
    const saved = await Promise.all(drafts.value.map((draft) => saveDraft(draft)))
    if (!saved.every(Boolean)) return
    await approveIngestJob(activeJob.value.id)
    reviewOpen.value = false
    activeJob.value = null
    drafts.value = []
    jobEvents.value = []
    await loadItems()
    notifyReviewStatusChanged()
  } catch (error) {
    errorMessage.value = errorText(error, '审核入库失败')
  }
}

async function openDetail(item: KnowledgeItem) {
  try {
    detail.value = await getKnowledge(item.id)
    detailEdit.title = detail.value.title || ''
    detailEdit.tags = listText(detail.value.tags)
    detailEdit.content = detail.value.content
    detailEdit.summary = detail.value.summary || ''
    detailEdit.type_id = detail.value.type_id
    detailEdit.content_format = detail.value.content_format
    related.value = await listRelatedKnowledge(item.id)
  } catch (error) {
    errorMessage.value = errorText(error, '知识详情加载失败')
  }
}

async function saveDetail() {
  if (!detail.value) return
  savingDetail.value = true
  try {
    detail.value = await updateKnowledge(detail.value.id, {
      title: detailEdit.title || null,
      tags: parseAliases(detailEdit.tags),
      content: detailEdit.content,
      summary: detailEdit.summary || null,
      type_id: detailEdit.type_id,
      content_format: detailEdit.content_format,
    })
    detailEdit.title = detail.value.title || ''
    detailEdit.tags = listText(detail.value.tags)
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '知识修改失败')
  } finally {
    savingDetail.value = false
  }
}

async function removeQueryLink(linkId: number) {
  try {
    await deleteKnowledgeQueryLink(linkId)
    if (detail.value) {
      detail.value = await getKnowledge(detail.value.id)
    }
  } catch (error) {
    errorMessage.value = errorText(error, '删除关联问题失败')
  }
}

async function removeDetail() {
  if (!detail.value || !window.confirm(`确定删除“${knowledgeLabel(detail.value)}”吗？`)) return
  try {
    await deleteKnowledge(detail.value.id)
    detail.value = null
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '知识删除失败')
  }
}

async function removeSelectedItems() {
  if (!selectedItemIds.value.length) return
  if (!window.confirm(`确定删除选中的 ${selectedItemIds.value.length} 条知识吗？`)) {
    return
  }
  bulkBusy.value = true
  try {
    await batchUpdateKnowledge({
      knowledge_ids: selectedItemIds.value,
      action: 'delete',
    })
    selectedItemIds.value = []
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '批量删除知识失败')
  } finally {
    bulkBusy.value = false
  }
}

async function setSelectedItemsType() {
  if (!selectedItemIds.value.length) return
  bulkBusy.value = true
  try {
    await batchUpdateKnowledge({
      knowledge_ids: selectedItemIds.value,
      action: 'set_type',
      type_id: knowledgeBatchTypeId.value,
    })
    selectedItemIds.value = []
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '批量修改知识类型失败')
  } finally {
    bulkBusy.value = false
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
      watchJob(result.job.id, jobEvents.value.at(-1)?.id ?? 0)
    }
  } catch (error) {
    errorMessage.value = errorText(error, '正在处理的任务恢复失败')
  }
}

async function handleRouteJob() {
  const raw = route.query.reviewJob
  const jobId = typeof raw === 'string' ? Number(raw) : 0
  if (jobId > 0) await openReview(jobId)
}

async function handleRouteDetail() {
  const raw = route.query.detailId
  const detailId = typeof raw === 'string' ? Number(raw) : 0
  if (detailId <= 0 || !Number.isFinite(detailId)) return
  try {
    await openDetail(await getKnowledge(detailId))
  } catch (error) {
    errorMessage.value = errorText(error, '知识详情加载失败')
  }
}

function goPage(nextOffset: number) {
  offset.value = nextOffset
  void loadItems()
}

onMounted(async () => {
  try {
    await Promise.all([loadMeta(), loadItems()])
    const raw = route.query.reviewJob
    if (typeof raw === 'string' && Number(raw) > 0) {
      await handleRouteJob()
    } else if (route.query.detailId) {
      await handleRouteDetail()
    } else {
      await recoverActiveJob()
    }
  } catch (error) {
    errorMessage.value = errorText(error, '页面初始化失败')
  }
})

watch(
  () => route.query.reviewJob,
  () => void handleRouteJob(),
)

watch(
  () => route.query.detailId,
  () => void handleRouteDetail(),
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
          一个内容可以绑定多个问题、标题和关键词。AI 只提议类型，整批审核后才入库。
        </p>
      </div>
      <div class="heading-actions">
        <button class="button button-quiet button-small" @click="createTypePath()">
          新建类型
        </button>
        <button class="button button-quiet button-small" @click="mergeType">
          合并类型
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

    <div class="knowledge-layout">
      <aside class="panel ingest-panel">
        <p class="eyebrow">New entry</p>
        <h2>录入知识</h2>
        <div class="segmented">
          <button :class="{ active: ingestMode === 'text' }" @click="ingestMode = 'text'">
            直接输入
          </button>
          <button :class="{ active: ingestMode === 'file' }" @click="ingestMode = 'file'">
            上传文件
          </button>
        </div>
        <form class="form-stack" @submit.prevent="startIngest">
          <textarea
            v-if="ingestMode === 'text'"
            v-model="ingestForm.content"
            class="control textarea"
            rows="9"
            placeholder="输入任意知识内容，也可以是一问一答"
          ></textarea>
          <label v-else class="upload-box">
            <input
              class="sr-only"
              type="file"
              accept=".pdf,.docx,.txt"
              @change="selectFile"
            />
            <strong>{{ pendingFile?.name || '选择单个文件' }}</strong>
            <span>PDF、DOCX、TXT，最大 20 MB</span>
          </label>
          <label class="field">
            <span class="field-label">标题（可选）</span>
            <input
              v-model="ingestForm.title"
              class="control"
              placeholder="留空可由 AI 生成"
            />
          </label>
          <label class="field">
            <span class="field-label">标签（可选，逗号或换行分隔）</span>
            <textarea
              v-model="ingestForm.tags"
              class="control textarea"
              rows="2"
              placeholder="MySQL, 索引, 面试"
            ></textarea>
          </label>
          <label class="field">
            <span class="field-label">整理要求（可选）</span>
            <textarea
              v-model="ingestForm.instruction"
              class="control textarea"
              rows="3"
              placeholder="例如：保留一问一答，不擅自概括"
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
            v-model="filters.query"
            class="control"
            placeholder="搜索标题、问题、标签或内容"
          />
          <select v-model="filters.type_id" class="control">
            <option :value="null">全部类型</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
          <input v-model="filters.date_from" class="control" type="date" />
          <input v-model="filters.date_to" class="control" type="date" />
          <button class="button button-primary">查询</button>
        </form>

        <div v-if="items.length" class="batch-toolbar">
          <label class="select-control">
            <input
              type="checkbox"
              :checked="allItemsSelected"
              @change="toggleAllItems"
            />
            全选本页
          </label>
          <span class="selection-count">
            已选 {{ selectedItemIds.length }} / {{ items.length }}
          </span>
          <select v-model="knowledgeBatchTypeId" class="control">
            <option :value="null">设为未分类</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
          <button
            class="button button-quiet button-small"
            :disabled="!selectedItemIds.length || bulkBusy"
            @click="setSelectedItemsType"
          >
            批量改类型
          </button>
          <button
            class="button button-quiet button-small text-danger"
            :disabled="!selectedItemIds.length || bulkBusy"
            @click="removeSelectedItems"
          >
            批量删除
          </button>
        </div>

        <div v-if="loading" class="empty-state">正在加载知识…</div>
        <div v-else-if="items.length === 0" class="empty-state">
          还没有已入库的知识。
        </div>
        <div v-else class="knowledge-grid">
          <article
            v-for="item in items"
            :key="item.id"
            class="knowledge-card"
            :class="{ selected: selectedItemIds.includes(item.id) }"
          >
            <label class="card-select" @click.stop>
              <input
                type="checkbox"
                :checked="selectedItemIds.includes(item.id)"
                @change="
                  toggleItemSelection(
                    item.id,
                    ($event.target as HTMLInputElement).checked,
                  )
                "
              />
            </label>
            <button class="card-body" type="button" @click="openDetail(item)">
              <span class="card-meta">{{ item.type_name || '类型待确认' }}</span>
              <strong>{{ knowledgeLabel(item) }}</strong>
              <p>{{ item.content }}</p>
              <span class="entry-meta">
                {{ item.query_links.length }} 个 Agent关联 · {{ item.tags.length }} 个标签
              </span>
            </button>
          </article>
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
            <h2>审核知识草稿</h2>
            <p>可以修改标题、问题、标签、内容与类型，确认整批后才会入库。</p>
          </div>
          <span class="review-progress-label">
            剩余 {{ drafts.length }} 条
          </span>
        </div>
        <div class="revision-row">
          <input
            v-model="revisionInstruction"
            class="control"
            placeholder="告诉 AI 如何修改，例如：保留问答结构，只修正错误"
          />
          <button class="button button-quiet" @click="modifyWithAi">
            {{
              selectedDraftIds.length
                ? `AI 修改已选 ${selectedDraftIds.length} 条`
                : 'AI 修改全部'
            }}
          </button>
        </div>
        <div class="review-batch-toolbar">
          <label class="select-control">
            <input
              type="checkbox"
              :checked="allDraftsSelected"
              @change="toggleAllDrafts"
            />
            全选
          </label>
          <span class="selection-count">
            已选 {{ selectedDraftIds.length }} / {{ drafts.length }}
          </span>
          <select v-model="reviewBatchTypeId" class="control">
            <option :value="null">设为未分类</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
          <button
            class="button button-quiet button-small"
            :disabled="!selectedDraftIds.length || bulkBusy"
            @click="batchSetDraftType"
          >
            设置类型
          </button>
          <button
            class="button button-quiet button-small text-danger"
            :disabled="!selectedDraftIds.length || bulkBusy"
            @click="removeSelectedDrafts"
          >
            删除所选
          </button>
          <button
            class="button button-primary button-small"
            :disabled="!selectedDraftIds.length || bulkBusy"
            @click="approveSelectedDrafts"
          >
            通过所选
          </button>
        </div>
        <div class="draft-list">
          <article
            v-for="draft in drafts"
            :key="draft.id"
            class="draft-card"
            :class="{ selected: selectedDraftIds.includes(draft.id) }"
          >
            <label class="draft-select">
              <input
                type="checkbox"
                :checked="selectedDraftIds.includes(draft.id)"
                @change="
                  toggleDraftSelection(
                    draft.id,
                    ($event.target as HTMLInputElement).checked,
                  )
                "
              />
              选择此知识点
            </label>
            <input
              v-model="draft.title"
              class="control"
              placeholder="标题，可留空"
            />
            <label class="field">
              <span class="field-label">标签（每行一个）</span>
              <textarea
                v-model="draftTags[draft.id]"
                class="control textarea"
                rows="2"
              ></textarea>
            </label>
            <textarea v-model="draft.content" class="control textarea" rows="7"></textarea>
            <div
              v-if="!draft.type_id && draft.suggested_type_name"
              class="type-suggestion"
            >
              建议类型：{{ draft.suggested_type_name }}
              <span v-if="confidenceText(draft.type_confidence)">
                {{ confidenceText(draft.type_confidence) }}
              </span>
              <small v-if="draft.type_reason">{{ draft.type_reason }}</small>
            </div>
            <div class="draft-grid">
              <select v-model="draft.type_id" class="control">
                <option :value="null">类型待确认</option>
                <option v-for="type in types" :key="type.id" :value="type.id">
                  {{ type.name }}
                </option>
              </select>
              <button class="button button-quiet button-small" @click="createTypeForDraft(draft)">
                新建类型
              </button>
              <button class="button button-quiet button-small" @click="saveDraft(draft)">
                保存此条
              </button>
              <button
                class="text-button text-danger"
                :disabled="deletingDraftId === draft.id"
                @click="removeDraft(draft)"
              >
                {{ deletingDraftId === draft.id ? '删除中…' : '删除' }}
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
          <button
            class="button button-primary"
            :disabled="bulkBusy || !drafts.length"
            @click="approveAll"
          >
            全部通过并入库
          </button>
        </div>
      </section>
    </div>

    <div v-if="detail" class="modal-backdrop">
      <section class="modal detail-modal">
        <div class="modal-heading">
          <div>
            <p class="eyebrow">Knowledge editor</p>
            <h2>{{ knowledgeLabel(detail) }}</h2>
          </div>
          <div class="detail-heading-actions">
            <button class="button button-quiet button-small" @click="detail = null">
              返回
            </button>
            <button
              class="button button-primary button-small"
              :disabled="savingDetail"
              @click="saveDetail"
            >
              {{ savingDetail ? '保存中…' : '保存修改' }}
            </button>
          </div>
        </div>
        <label class="field">
          <span class="field-label">标题</span>
          <input v-model="detailEdit.title" class="control" />
        </label>
        <label class="field">
          <span class="field-label">标签（每行一个）</span>
          <textarea v-model="detailEdit.tags" class="control textarea" rows="3"></textarea>
        </label>
        <div v-if="detail.query_links.length" class="query-links">
          <span class="field-label">Agent 关联问题</span>
          <div v-for="link in detail.query_links" :key="link.id">
            <span>{{ link.question_text }}</span>
            <button class="text-button text-danger" @click="removeQueryLink(link.id)">
              删除
            </button>
          </div>
        </div>
        <textarea v-model="detailEdit.content" class="control textarea" rows="14"></textarea>
        <label class="field">
          <span class="field-label">短摘要（可选）</span>
          <textarea v-model="detailEdit.summary" class="control textarea" rows="3"></textarea>
        </label>
        <div class="draft-grid">
          <select v-model="detailEdit.type_id" class="control">
            <option :value="null">类型待确认</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
          <button class="button button-quiet button-small" @click="createTypePath()">
            新建类型
          </button>
        </div>
        <div v-if="related.length" class="related-list">
          <span class="field-label">相关条目</span>
          <button
            v-for="entry in related"
            :key="entry.id"
            class="related-item"
            @click="openDetail(entry)"
          >
            {{ knowledgeLabel(entry) }}
          </button>
        </div>
        <div class="detail-danger-actions">
          <button class="text-button text-danger" @click="removeDetail">删除这条知识</button>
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

.heading-actions,
.modal-actions,
.row-actions {
  gap: 8px;
}

.knowledge-layout {
  display: grid;
  grid-template-columns: 340px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.panel {
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 8px;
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
  border-radius: 4px;
  background: #f0efe9;
}

.segmented button {
  padding: 8px;
  border: 0;
  border-radius: 4px;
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
  padding-block: 10px;
  resize: vertical;
}

.upload-box {
  display: grid;
  min-height: 130px;
  place-content: center;
  gap: 7px;
  padding: 20px;
  border: 1px dashed #b6c3bd;
  border-radius: 6px;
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
  gap: 9px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}

.job-progress > div:first-child {
  display: flex;
  justify-content: space-between;
  gap: 10px;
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
  border-radius: 4px;
  background: #f7f8f4;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.5;
}

.knowledge-main {
  display: grid;
  gap: 18px;
}

.filters {
  display: grid;
  grid-template-columns: minmax(220px, 2fr) minmax(150px, 1fr) 140px 140px auto;
  gap: 9px;
  padding: 14px;
}

.filters .control {
  min-height: 40px;
  font-size: 12px;
}

.batch-toolbar,
.review-batch-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 9px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: #fffdf8;
}

.review-batch-toolbar {
  position: sticky;
  top: -26px;
  z-index: 3;
  box-shadow: 0 10px 24px rgb(31 46 41 / 8%);
}

.select-control,
.draft-select {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--ink);
  font-size: 12px;
  font-weight: 650;
}

.select-control input,
.draft-select input,
.card-select input {
  width: 16px;
  height: 16px;
  accent-color: var(--accent-strong);
}

.selection-count {
  min-width: 72px;
  color: var(--muted);
  font-size: 11px;
}

.batch-toolbar .control,
.review-batch-toolbar .control {
  width: min(180px, 100%);
  min-height: 34px;
  padding-block: 5px;
  font-size: 11px;
}

.knowledge-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.knowledge-card {
  position: relative;
  min-height: 185px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface);
  color: var(--ink);
  transition:
    border-color 160ms ease,
    background 160ms ease,
    transform 160ms ease;
}

.knowledge-card:hover,
.knowledge-card.selected {
  border-color: #a9c6ba;
  transform: translateY(-2px);
}

.knowledge-card.selected {
  background: #f5faf7;
  box-shadow: inset 3px 0 0 var(--accent);
}

.card-select {
  position: absolute;
  top: 14px;
  right: 14px;
  z-index: 1;
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: #fff;
}

.card-body {
  display: grid;
  width: 100%;
  min-height: 185px;
  gap: 9px;
  padding: 20px 50px 20px 20px;
  border: 0;
  background: transparent;
  color: var(--ink);
  text-align: left;
  cursor: pointer;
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
.entry-meta {
  color: #8b9691;
  font-size: 10px;
}

.entry-meta {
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
  border-radius: 8px;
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
  border-radius: 8px;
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

.review-progress-label {
  padding: 6px 9px;
  border-radius: 4px;
  background: var(--accent-soft);
  color: var(--accent-strong);
  font-size: 11px;
  font-weight: 700;
}

.detail-modal .modal-heading {
  position: sticky;
  top: -26px;
  z-index: 2;
  padding: 14px 0 12px;
  background: var(--surface);
}

.detail-heading-actions {
  display: flex;
  gap: 8px;
}

.detail-danger-actions {
  display: flex;
  justify-content: flex-end;
  padding-top: 4px;
  border-top: 1px solid var(--line);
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
  border-radius: 6px;
  background: #fff;
}

.draft-card.selected {
  border-color: #95bba9;
  background: #f7fbf8;
  box-shadow: inset 3px 0 0 var(--accent);
}

.draft-select {
  width: fit-content;
  color: var(--muted);
}

.draft-grid {
  grid-template-columns: minmax(0, 1fr) auto auto auto;
  gap: 8px;
}

.notes {
  margin: 0;
  padding: 10px 12px 10px 28px;
  border-radius: 4px;
  background: #f8f4e9;
  color: #74613b;
  font-size: 12px;
  line-height: 1.55;
}

.type-suggestion {
  display: grid;
  gap: 3px;
  padding: 10px 12px;
  border-radius: 4px;
  background: #edf4ff;
  color: #405b88;
  font-size: 12px;
}

.type-suggestion span {
  font-weight: 700;
}

.type-suggestion small {
  color: #667b9d;
}

.modal-actions {
  justify-content: flex-end;
}

.related-list {
  display: grid;
  gap: 6px;
  padding-top: 8px;
}

.query-links {
  display: grid;
  gap: 6px;
}

.query-links > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 11px;
  border-radius: 4px;
  background: #f2f5f3;
  color: #43534d;
  font-size: 12px;
}

.related-item {
  padding: 9px 11px;
  border: 1px solid var(--line);
  border-radius: 4px;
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

  .review-batch-toolbar {
    position: static;
  }

  .batch-toolbar .control,
  .review-batch-toolbar .control {
    width: 100%;
  }
}
</style>
