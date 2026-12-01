<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import KnowledgePreview from '@/components/KnowledgePreview.vue'
import {
  ApiError,
  batchUpdateKnowledge,
  getKnowledge,
  listKnowledge,
  listKnowledgeTypes,
  type KnowledgeItem,
  type KnowledgeType,
} from '@/api'

const route = useRoute()
const items = ref<KnowledgeItem[]>([])
const total = ref(0)
const offset = ref(0)
const limit = 15
const types = ref<KnowledgeType[]>([])
const loading = ref(false)
const errorMessage = ref('')
const selectedIds = ref<number[]>([])
const batchTypeId = ref<number | null>(null)
const bulkBusy = ref(false)
const detail = ref<KnowledgeItem | null>(null)
const detailLoading = ref(false)
const filters = reactive({
  query: '',
  type_id: null as number | null,
  date_from: '',
  date_to: '',
})

const page = computed(() => Math.floor(offset.value / limit) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit)))
const allSelected = computed(
  () => items.value.length > 0 && selectedIds.value.length === items.value.length,
)

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function knowledgeLabel(item: KnowledgeItem) {
  return item.title || item.query_links[0]?.question_text || `知识 ${item.id}`
}

function toggleSelection(id: number, checked: boolean) {
  selectedIds.value = checked
    ? [...new Set([...selectedIds.value, id])]
    : selectedIds.value.filter((item) => item !== id)
}

function toggleAll() {
  selectedIds.value = allSelected.value
    ? []
    : items.value.map((item) => item.id)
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
    selectedIds.value = []
  } catch (error) {
    errorMessage.value = errorText(error, '知识列表加载失败')
  } finally {
    loading.value = false
  }
}

async function applyFilters() {
  offset.value = 0
  detail.value = null
  await loadItems()
}

async function selectKnowledge(item: KnowledgeItem) {
  detailLoading.value = true
  errorMessage.value = ''
  try {
    detail.value = await getKnowledge(item.id)
  } catch (error) {
    errorMessage.value = errorText(error, '知识预览加载失败')
  } finally {
    detailLoading.value = false
  }
}

function closePreview() {
  detail.value = null
}

function handleSaved(item: KnowledgeItem) {
  detail.value = item
  const index = items.value.findIndex((entry) => entry.id === item.id)
  if (index >= 0) items.value[index] = item
}

function handleDeleted(id: number) {
  detail.value = null
  items.value = items.value.filter((item) => item.id !== id)
  selectedIds.value = selectedIds.value.filter((item) => item !== id)
  total.value = Math.max(0, total.value - 1)
}

async function handleTypesChanged() {
  await loadMeta()
  if (detail.value) {
    detail.value = await getKnowledge(detail.value.id)
  }
}

async function deleteSelected() {
  if (!selectedIds.value.length) return
  if (!window.confirm(`确定删除选中的 ${selectedIds.value.length} 条知识吗？`)) {
    return
  }
  bulkBusy.value = true
  try {
    await batchUpdateKnowledge({
      knowledge_ids: selectedIds.value,
      action: 'delete',
    })
    if (detail.value && selectedIds.value.includes(detail.value.id)) {
      detail.value = null
    }
    selectedIds.value = []
    await loadItems()
  } catch (error) {
    errorMessage.value = errorText(error, '批量删除知识失败')
  } finally {
    bulkBusy.value = false
  }
}

async function setSelectedType() {
  if (!selectedIds.value.length) return
  bulkBusy.value = true
  try {
    await batchUpdateKnowledge({
      knowledge_ids: selectedIds.value,
      action: 'set_type',
      type_id: batchTypeId.value,
    })
    selectedIds.value = []
    await loadItems()
    if (detail.value) {
      detail.value = await getKnowledge(detail.value.id)
    }
  } catch (error) {
    errorMessage.value = errorText(error, '批量修改知识类型失败')
  } finally {
    bulkBusy.value = false
  }
}

function goPage(nextOffset: number) {
  offset.value = nextOffset
  void loadItems()
}

async function openRouteDetail() {
  const raw = route.query.detailId
  const id = typeof raw === 'string' ? Number(raw) : 0
  if (id <= 0 || !Number.isFinite(id)) return
  try {
    detail.value = await getKnowledge(id)
  } catch (error) {
    errorMessage.value = errorText(error, '知识预览加载失败')
  }
}

onMounted(async () => {
  try {
    await Promise.all([loadMeta(), loadItems()])
    await openRouteDetail()
  } catch (error) {
    errorMessage.value = errorText(error, '知识库加载失败')
  }
})

watch(
  () => route.query.detailId,
  () => void openRouteDetail(),
)
</script>

<template>
  <section class="knowledge-page">
    <header class="page-heading">
      <div>
        <h1>知识库</h1>
        <p>按类型、日期或关键词查找知识，并在右侧直接查看和编辑。</p>
      </div>
      <div class="heading-actions">
        <RouterLink class="button button-quiet" :to="{ name: 'types' }">
          类型管理
        </RouterLink>
        <RouterLink class="button button-primary" :to="{ name: 'ingest' }">
          录入知识
        </RouterLink>
      </div>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

    <div class="knowledge-layout">
      <section class="library-panel">
        <form class="filters" @submit.prevent="applyFilters">
          <input
            v-model="filters.query"
            class="control"
            placeholder="搜索标题、问题、标签或正文"
          />
          <select v-model="filters.type_id" class="control">
            <option :value="null">全部类型</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
          <div class="date-range">
            <input v-model="filters.date_from" class="control" type="date" />
            <span>至</span>
            <input v-model="filters.date_to" class="control" type="date" />
          </div>
          <button class="button button-primary button-small">查询</button>
        </form>

        <div v-if="items.length" class="batch-toolbar">
          <label class="select-control">
            <input type="checkbox" :checked="allSelected" @change="toggleAll" />
            全选本页
          </label>
          <span class="selection-count">
            已选 {{ selectedIds.length }} / {{ items.length }}
          </span>
          <select v-model="batchTypeId" class="control">
            <option :value="null">设为未分类</option>
            <option v-for="type in types" :key="type.id" :value="type.id">
              {{ type.name }}
            </option>
          </select>
          <button
            class="button button-quiet button-small"
            :disabled="!selectedIds.length || bulkBusy"
            @click="setSelectedType"
          >
            修改类型
          </button>
          <button
            class="button button-quiet button-small text-danger"
            :disabled="!selectedIds.length || bulkBusy"
            @click="deleteSelected"
          >
            删除
          </button>
        </div>

        <div v-if="loading" class="state-panel">正在加载知识…</div>
        <div v-else-if="!items.length" class="state-panel">
          当前条件下没有知识条目。
        </div>
        <div v-else class="knowledge-list">
          <article
            v-for="item in items"
            :key="item.id"
            class="knowledge-row"
            :class="{
              selected: selectedIds.includes(item.id),
              active: detail?.id === item.id,
            }"
          >
            <label class="row-check" @click.stop>
              <input
                type="checkbox"
                :checked="selectedIds.includes(item.id)"
                @change="
                  toggleSelection(
                    item.id,
                    ($event.target as HTMLInputElement).checked,
                  )
                "
              />
            </label>
            <button class="row-main" @click="selectKnowledge(item)">
              <span class="row-meta">
                {{ item.type_name || '未分类' }}
                <time>{{ new Date(item.updated_at).toLocaleDateString('zh-CN') }}</time>
              </span>
              <strong>{{ knowledgeLabel(item) }}</strong>
              <p>{{ item.content }}</p>
              <span class="row-footer">
                {{ item.tags.length }} 个标签 ·
                {{ item.query_links.length }} 个关联问题
              </span>
            </button>
          </article>
        </div>

        <footer class="pagination">
          <button
            class="button button-quiet button-small"
            :disabled="offset === 0"
            @click="goPage(Math.max(0, offset - limit))"
          >
            上一页
          </button>
          <span>第 {{ page }} / {{ pageCount }} 页 · 共 {{ total }} 条</span>
          <button
            class="button button-quiet button-small"
            :disabled="offset + limit >= total"
            @click="goPage(offset + limit)"
          >
            下一页
          </button>
        </footer>
      </section>

      <aside class="preview-panel" :class="{ empty: !detail }">
        <div v-if="detailLoading" class="preview-loading">正在加载预览…</div>
        <KnowledgePreview
          v-else-if="detail"
          :item="detail"
          :types="types"
          @close="closePreview"
          @saved="handleSaved"
          @deleted="handleDeleted"
          @types-changed="handleTypesChanged"
        />
      </aside>
    </div>
  </section>
</template>

<style scoped>
.knowledge-page {
  width: min(1480px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(28px, 4vw, 52px) 0 64px;
}

.page-heading,
.heading-actions,
.filters,
.date-range,
.batch-toolbar,
.select-control,
.pagination,
.row-meta,
.row-footer {
  display: flex;
  align-items: center;
}

.page-heading {
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 24px;
}

.page-heading h1 {
  margin: 0 0 8px;
  font-size: clamp(38px, 5vw, 62px);
  line-height: 1;
  letter-spacing: -0.055em;
}

.page-heading p {
  margin: 0;
  color: var(--muted);
}

.heading-actions {
  gap: 8px;
}

.knowledge-layout {
  display: grid;
  grid-template-columns: minmax(360px, 0.78fr) minmax(480px, 1.22fr);
  gap: 16px;
  align-items: stretch;
  height: clamp(620px, calc(100dvh - 235px), 900px);
  min-height: 0;
}

.library-panel,
.preview-panel {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface);
}

.library-panel {
  display: flex;
  height: 100%;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
}

.filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 150px;
  gap: 8px;
  padding: 14px;
  border-bottom: 1px solid var(--line);
}

.filters .button {
  grid-column: 2;
}

.date-range {
  grid-column: 1 / -1;
  gap: 7px;
}

.date-range span {
  color: var(--muted);
  font-size: 11px;
}

.filters .control {
  min-height: 38px;
  font-size: 12px;
}

.batch-toolbar {
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--line);
  background: #fbfaf5;
}

.select-control {
  gap: 7px;
  font-size: 12px;
  font-weight: 650;
}

.select-control input,
.row-check input {
  accent-color: var(--accent-strong);
}

.selection-count {
  min-width: 72px;
  color: var(--muted);
  font-size: 11px;
}

.batch-toolbar .control {
  width: 150px;
  min-height: 32px;
  padding-block: 4px;
  font-size: 11px;
}

.knowledge-list {
  display: grid;
  flex: 1;
  align-content: start;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

.knowledge-row {
  position: relative;
  display: grid;
  grid-template-columns: 36px minmax(0, 1fr);
  border-bottom: 1px solid #ecebe5;
  background: transparent;
  transition: background 160ms ease;
}

.knowledge-row:hover,
.knowledge-row.active {
  background: #f5f9f6;
}

.knowledge-row.active {
  box-shadow: inset 3px 0 0 var(--accent);
}

.knowledge-row.selected {
  background: #edf5f1;
}

.row-check {
  display: grid;
  padding-top: 20px;
  place-items: start center;
}

.row-main {
  display: grid;
  min-width: 0;
  gap: 7px;
  padding: 16px 16px 16px 4px;
  border: 0;
  background: transparent;
  color: var(--ink);
  text-align: left;
}

.row-meta,
.row-footer {
  justify-content: space-between;
  gap: 12px;
  color: var(--muted);
  font-size: 10px;
}

.row-meta time,
.pagination span {
  font-variant-numeric: tabular-nums;
}

.row-main strong {
  font-size: 15px;
  line-height: 1.45;
  text-wrap: pretty;
}

.row-main p {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.pagination {
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11px;
}

.preview-panel {
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

.preview-panel.empty {
  background: #fbfaf6;
}

.preview-loading,
.state-panel {
  display: grid;
  min-height: 280px;
  place-items: center;
  color: var(--muted);
  font-size: 13px;
}

@media (max-width: 1080px) {
  .knowledge-layout {
    grid-template-columns: 1fr;
    height: auto;
  }

  .library-panel {
    height: min(70dvh, 620px);
    min-height: 520px;
  }

  .preview-panel {
    height: min(70dvh, 680px);
    min-height: 420px;
  }
}

@media (max-width: 640px) {
  .knowledge-page {
    width: min(100% - 28px, 1480px);
  }

  .page-heading {
    align-items: stretch;
    flex-direction: column;
  }

  .heading-actions .button {
    flex: 1;
  }

  .filters {
    grid-template-columns: 1fr;
  }

  .filters .button,
  .date-range {
    grid-column: 1;
  }

  .batch-toolbar .control {
    width: 100%;
  }
}
</style>
