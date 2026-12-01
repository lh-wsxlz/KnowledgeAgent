<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  ApiError,
  approveIngestJob,
  approveReviewDrafts,
  createKnowledgeType,
  deleteReviewDraft,
  deleteReviewDrafts,
  listKnowledgeTypes,
  reviseIngestDrafts,
  setReviewDraftsType,
  updateKnowledge,
  type IngestJob,
  type KnowledgeItem,
  type KnowledgeType,
} from '@/api'

const props = defineProps<{
  job: IngestJob
  drafts: KnowledgeItem[]
  lastEventId: number
}>()

const emit = defineEmits<{
  close: []
  changed: [job: IngestJob, drafts: KnowledgeItem[]]
  completed: [job: IngestJob]
  revision: [job: IngestJob, eventId: number]
}>()

const job = ref(props.job)
const drafts = ref(
  props.drafts.map((item) => ({
    ...item,
    tags: [...item.tags],
    query_links: [...item.query_links],
  })),
)
const draftTags = ref<Record<number, string>>(
  Object.fromEntries(drafts.value.map((draft) => [draft.id, draft.tags.join('\n')])),
)
const types = ref<KnowledgeType[]>([])
const selectedIds = ref<number[]>([])
const batchTypeId = ref<number | null>(null)
const revisionInstruction = ref('')
const busy = ref(false)
const errorMessage = ref('')

const selectedDrafts = computed(() =>
  drafts.value.filter((draft) => selectedIds.value.includes(draft.id)),
)
const allSelected = computed(
  () => drafts.value.length > 0 && selectedDrafts.value.length === drafts.value.length,
)

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function pointLabel(draft: KnowledgeItem) {
  return draft.title || `知识点 ${draft.id}`
}

function toggleSelection(id: number, checked: boolean) {
  selectedIds.value = checked
    ? [...new Set([...selectedIds.value, id])]
    : selectedIds.value.filter((item) => item !== id)
}

function toggleAll() {
  selectedIds.value = allSelected.value
    ? []
    : drafts.value.map((draft) => draft.id)
}

function publishChange() {
  emit('changed', job.value, drafts.value)
  if (job.value.status === 'completed') {
    emit('completed', job.value)
  }
}

async function saveDraft(draft: KnowledgeItem) {
  const updated = await updateKnowledge(draft.id, {
    title: draft.title || null,
    tags: (draftTags.value[draft.id] || '')
      .split(/[\n,，]+/)
      .map((value) => value.trim())
      .filter(Boolean),
    content: draft.content,
    type_id: draft.type_id,
    content_format: draft.content_format,
    summary: draft.summary,
  })
  Object.assign(draft, updated)
  draftTags.value[draft.id] = updated.tags.join('\n')
}

async function saveOne(draft: KnowledgeItem) {
  busy.value = true
  errorMessage.value = ''
  try {
    await saveDraft(draft)
  } catch (error) {
    errorMessage.value = errorText(error, '草稿保存失败')
  } finally {
    busy.value = false
  }
}

async function createType(draft: KnowledgeItem) {
  const name = window.prompt('输入新类型名称，例如 MySQL')
  if (!name?.trim()) return
  try {
    const kind = await createKnowledgeType({ name: name.trim() })
    types.value = [...types.value, kind]
    draft.type_id = kind.id
  } catch (error) {
    errorMessage.value = errorText(error, '创建类型失败')
  }
}

async function removeDraft(draft: KnowledgeItem) {
  if (!window.confirm(`确定删除待审核条目“${pointLabel(draft)}”吗？`)) return
  busy.value = true
  try {
    job.value = await deleteReviewDraft(job.value.id, draft.id)
    drafts.value = drafts.value.filter((item) => item.id !== draft.id)
    selectedIds.value = selectedIds.value.filter((item) => item !== draft.id)
    delete draftTags.value[draft.id]
    publishChange()
  } catch (error) {
    errorMessage.value = errorText(error, '删除草稿失败')
  } finally {
    busy.value = false
  }
}

async function setSelectedType() {
  if (!selectedDrafts.value.length) return
  busy.value = true
  try {
    const updated = await setReviewDraftsType(
      job.value.id,
      selectedDrafts.value.map((item) => item.id),
      batchTypeId.value,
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
    busy.value = false
  }
}

async function removeSelected() {
  if (!selectedDrafts.value.length) return
  if (!window.confirm(`确定删除选中的 ${selectedDrafts.value.length} 条草稿吗？`)) {
    return
  }
  busy.value = true
  try {
    const ids = new Set(selectedIds.value)
    job.value = await deleteReviewDrafts(job.value.id, [...ids])
    drafts.value = drafts.value.filter((item) => !ids.has(item.id))
    selectedIds.value = []
    publishChange()
  } catch (error) {
    errorMessage.value = errorText(error, '批量删除草稿失败')
  } finally {
    busy.value = false
  }
}

async function approveSelection() {
  if (!selectedDrafts.value.length) return
  busy.value = true
  try {
    await Promise.all(selectedDrafts.value.map(saveDraft))
    const ids = new Set(selectedIds.value)
    job.value = await approveReviewDrafts(job.value.id, [...ids])
    drafts.value = drafts.value.filter((item) => !ids.has(item.id))
    selectedIds.value = []
    publishChange()
  } catch (error) {
    errorMessage.value = errorText(error, '批量入库失败')
  } finally {
    busy.value = false
  }
}

async function approveAll() {
  busy.value = true
  try {
    await Promise.all(drafts.value.map(saveDraft))
    job.value = await approveIngestJob(job.value.id)
    drafts.value = []
    selectedIds.value = []
    publishChange()
  } catch (error) {
    errorMessage.value = errorText(error, '审核入库失败')
  } finally {
    busy.value = false
  }
}

async function reviseWithAi() {
  if (!revisionInstruction.value.trim()) return
  busy.value = true
  try {
    const targetIds = selectedIds.value.length
      ? selectedIds.value
      : drafts.value.map((item) => item.id)
    job.value = await reviseIngestDrafts(
      job.value.id,
      revisionInstruction.value.trim(),
      targetIds,
    )
    emit('revision', job.value, props.lastEventId)
  } catch (error) {
    errorMessage.value = errorText(error, 'AI 修改提交失败')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  try {
    types.value = await listKnowledgeTypes()
  } catch (error) {
    errorMessage.value = errorText(error, '类型列表加载失败')
  }
})
</script>

<template>
  <div class="modal-backdrop">
    <section class="review-modal" role="dialog" aria-modal="true">
      <header class="review-heading">
        <div>
          <span class="section-label">待审核草稿</span>
          <h2>审核知识</h2>
          <p>修改后确认入库，未确认的内容不会进入知识库。</p>
        </div>
        <span class="remaining">剩余 {{ drafts.length }} 条</span>
      </header>

      <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

      <div class="revision-row">
        <input
          v-model="revisionInstruction"
          class="control"
          placeholder="告诉 AI 如何修改，例如：保留问答结构，只修正错误"
        />
        <button class="button button-quiet" :disabled="busy" @click="reviseWithAi">
          {{
            selectedIds.length
              ? `AI 修改已选 ${selectedIds.length} 条`
              : 'AI 修改全部'
          }}
        </button>
      </div>

      <div class="batch-toolbar">
        <label class="select-control">
          <input type="checkbox" :checked="allSelected" @change="toggleAll" />
          全选
        </label>
        <span class="selection-count">
          已选 {{ selectedIds.length }} / {{ drafts.length }}
        </span>
        <select v-model="batchTypeId" class="control">
          <option :value="null">设为未分类</option>
          <option v-for="type in types" :key="type.id" :value="type.id">
            {{ type.name }}
          </option>
        </select>
        <button
          class="button button-quiet button-small"
          :disabled="!selectedIds.length || busy"
          @click="setSelectedType"
        >
          设置类型
        </button>
        <button
          class="button button-quiet button-small text-danger"
          :disabled="!selectedIds.length || busy"
          @click="removeSelected"
        >
          删除所选
        </button>
        <button
          class="button button-primary button-small"
          :disabled="!selectedIds.length || busy"
          @click="approveSelection"
        >
          通过所选
        </button>
      </div>

      <div class="draft-list">
        <article
          v-for="draft in drafts"
          :key="draft.id"
          class="draft-card"
          :class="{ selected: selectedIds.includes(draft.id) }"
        >
          <label class="draft-select">
            <input
              type="checkbox"
              :checked="selectedIds.includes(draft.id)"
              @change="
                toggleSelection(
                  draft.id,
                  ($event.target as HTMLInputElement).checked,
                )
              "
            />
            选择此知识点
          </label>

          <input v-model="draft.title" class="control" placeholder="知识点标题" />

          <label class="field">
            <span class="field-label">标签</span>
            <textarea v-model="draftTags[draft.id]" class="control textarea" rows="2"></textarea>
          </label>

          <textarea v-model="draft.content" class="control textarea" rows="7"></textarea>

          <div v-if="!draft.type_id && draft.suggested_type_name" class="type-suggestion">
            <span>建议类型：{{ draft.suggested_type_name }}</span>
            <small v-if="draft.type_reason">{{ draft.type_reason }}</small>
          </div>

          <div class="draft-actions">
            <select v-model="draft.type_id" class="control">
              <option :value="null">类型待确认</option>
              <option v-for="type in types" :key="type.id" :value="type.id">
                {{ type.name }}
              </option>
            </select>
            <button class="button button-quiet button-small" @click="createType(draft)">
              新建类型
            </button>
            <button class="button button-quiet button-small" @click="saveOne(draft)">
              保存此条
            </button>
            <button
              class="text-button text-danger"
              :disabled="busy"
              @click="removeDraft(draft)"
            >
              删除
            </button>
          </div>

          <ul v-if="draft.ai_notes?.length" class="notes">
            <li v-for="(note, index) in draft.ai_notes" :key="index">
              {{ note.kind }}：{{ note.message }}
            </li>
          </ul>
        </article>
      </div>

      <footer class="review-footer">
        <button class="button button-quiet" @click="emit('close')">稍后审核</button>
        <button
          class="button button-primary"
          :disabled="busy || !drafts.length"
          @click="approveAll"
        >
          全部通过并入库
        </button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: grid;
  padding: 20px;
  overflow-y: auto;
  place-items: center;
  background: rgb(23 30 27 / 48%);
  backdrop-filter: blur(4px);
}

.review-modal {
  display: grid;
  width: min(960px, 100%);
  max-height: calc(100vh - 40px);
  gap: 16px;
  overflow-y: auto;
  padding: 26px;
  border-radius: 3px;
  background: var(--surface);
  box-shadow: 0 24px 70px rgb(14 31 24 / 25%);
}

.review-heading,
.revision-row,
.batch-toolbar,
.draft-actions,
.review-footer,
.select-control,
.draft-select {
  display: flex;
  align-items: center;
}

.review-heading {
  justify-content: space-between;
  gap: 20px;
}

.review-heading h2 {
  margin: 4px 0 5px;
  font-size: 30px;
}

.review-heading p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
}

.section-label {
  color: var(--muted);
  font-size: 11px;
  font-weight: 750;
}

.remaining {
  padding: 5px 8px;
  border: 1px solid #b9d3c8;
  border-radius: 2px;
  color: var(--accent-strong);
  font-size: 11px;
  font-weight: 700;
}

.revision-row {
  gap: 8px;
}

.revision-row .control {
  flex: 1;
}

.batch-toolbar {
  position: sticky;
  top: -26px;
  z-index: 3;
  flex-wrap: wrap;
  gap: 9px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 2px;
  background: #fffdf8;
}

.select-control,
.draft-select {
  gap: 7px;
  font-size: 12px;
  font-weight: 650;
}

.select-control input,
.draft-select input {
  accent-color: var(--accent-strong);
}

.selection-count {
  min-width: 72px;
  color: var(--muted);
  font-size: 11px;
}

.batch-toolbar .control,
.draft-actions .control {
  width: min(190px, 100%);
  min-height: 34px;
  padding-block: 5px;
  font-size: 11px;
}

.draft-list {
  display: grid;
  gap: 13px;
}

.draft-card {
  display: grid;
  gap: 10px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 3px;
  background: #fff;
}

.draft-card.selected {
  border-color: #8eb7a5;
  box-shadow: inset 3px 0 0 var(--accent);
}

.draft-select {
  width: fit-content;
  color: var(--muted);
}

.textarea {
  resize: vertical;
}

.draft-actions {
  flex-wrap: wrap;
  gap: 8px;
}

.type-suggestion,
.notes {
  margin: 0;
  padding: 10px 12px;
  border-radius: 2px;
  background: #f2f6f3;
  color: #49645a;
  font-size: 12px;
  line-height: 1.55;
}

.type-suggestion {
  display: grid;
  gap: 3px;
}

.notes {
  padding-left: 28px;
  background: #f8f3e8;
  color: #6f5c35;
}

.review-footer {
  justify-content: flex-end;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
}

@media (max-width: 720px) {
  .review-heading,
  .revision-row {
    align-items: stretch;
    flex-direction: column;
  }

  .batch-toolbar {
    position: static;
  }

  .batch-toolbar .control {
    width: 100%;
  }
}
</style>

