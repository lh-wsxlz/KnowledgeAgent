<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'

import {
  ApiError,
  createKnowledgeType,
  deleteKnowledge,
  deleteKnowledgeQueryLink,
  getKnowledge,
  listRelatedKnowledge,
  updateKnowledge,
  type KnowledgeItem,
  type KnowledgeType,
} from '@/api'

const props = defineProps<{
  item: KnowledgeItem
  types: KnowledgeType[]
}>()

const emit = defineEmits<{
  close: []
  saved: [item: KnowledgeItem]
  deleted: [id: number]
  typesChanged: []
}>()

const current = ref<KnowledgeItem>(props.item)
const related = ref<KnowledgeItem[]>([])
const saving = ref(false)
const errorMessage = ref('')
const edit = reactive({
  title: '',
  tags: '',
  content: '',
  summary: '',
  type_id: null as number | null,
})

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function knowledgeLabel(item: KnowledgeItem) {
  return item.title || item.query_links[0]?.question_text || `知识 ${item.id}`
}

function reset(item: KnowledgeItem) {
  current.value = item
  edit.title = item.title || ''
  edit.tags = item.tags.join('\n')
  edit.content = item.content
  edit.summary = item.summary || ''
  edit.type_id = item.type_id
  errorMessage.value = ''
}

async function loadRelated(id: number) {
  related.value = await listRelatedKnowledge(id)
}

function selectRelated(item: KnowledgeItem) {
  emit('saved', item)
}

async function open(item: KnowledgeItem) {
  const next = await getKnowledge(item.id)
  reset(next)
  await loadRelated(next.id)
}

async function save() {
  if (!current.value || saving.value) return
  saving.value = true
  errorMessage.value = ''
  try {
    const updated = await updateKnowledge(current.value.id, {
      title: edit.title || null,
      tags: edit.tags
        .split(/[\n,，]+/)
        .map((value) => value.trim())
        .filter(Boolean),
      content: edit.content,
      summary: edit.summary || null,
      type_id: edit.type_id,
    })
    reset(updated)
    emit('saved', updated)
  } catch (error) {
    errorMessage.value = errorText(error, '保存知识失败')
  } finally {
    saving.value = false
  }
}

async function createType() {
  const name = window.prompt('输入新类型名称，例如 MySQL')
  if (!name?.trim()) return
  try {
    const kind = await createKnowledgeType({ name: name.trim() })
    edit.type_id = kind.id
    emit('typesChanged')
  } catch (error) {
    errorMessage.value = errorText(error, '创建类型失败')
  }
}

async function removeLink(linkId: number) {
  try {
    await deleteKnowledgeQueryLink(linkId)
    current.value = await getKnowledge(current.value.id)
    reset(current.value)
  } catch (error) {
    errorMessage.value = errorText(error, '删除关联问题失败')
  }
}

async function remove() {
  if (!window.confirm(`确定删除“${knowledgeLabel(current.value)}”吗？`)) return
  try {
    await deleteKnowledge(current.value.id)
    emit('deleted', current.value.id)
  } catch (error) {
    errorMessage.value = errorText(error, '删除知识失败')
  }
}

watch(
  () => props.item.id,
  () => {
    void open(props.item).catch((error) => {
      errorMessage.value = errorText(error, '知识预览加载失败')
    })
  },
  { immediate: true },
)

onMounted(() => {
  reset(props.item)
})
</script>

<template>
  <article class="preview-content">
    <header class="preview-heading">
      <div>
        <span class="preview-label">知识预览</span>
        <h2>{{ knowledgeLabel(current) }}</h2>
      </div>
      <div class="preview-actions">
        <button class="button button-quiet button-small" @click="emit('close')">
          返回
        </button>
        <button
          class="button button-primary button-small"
          :disabled="saving"
          @click="save"
        >
          {{ saving ? '保存中…' : '保存修改' }}
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

    <div class="preview-meta">
      <select v-model="edit.type_id" class="control">
        <option :value="null">未分类</option>
        <option v-for="type in types" :key="type.id" :value="type.id">
          {{ type.name }}
        </option>
      </select>
      <button class="text-button" @click="createType">新建类型</button>
    </div>

    <label class="field">
      <span class="field-label">标题</span>
      <input v-model="edit.title" class="control" />
    </label>

    <label class="field">
      <span class="field-label">标签</span>
      <textarea v-model="edit.tags" class="control textarea" rows="2"></textarea>
    </label>

    <label class="field preview-body">
      <span class="field-label">内容</span>
      <textarea v-model="edit.content" class="control textarea"></textarea>
    </label>

    <label class="field">
      <span class="field-label">摘要</span>
      <textarea v-model="edit.summary" class="control textarea" rows="3"></textarea>
    </label>

    <section v-if="current.query_links.length" class="related-block">
      <span class="field-label">关联问题</span>
      <div
        v-for="link in current.query_links"
        :key="link.id"
        class="related-row"
      >
        <span>{{ link.question_text }}</span>
        <button class="text-button text-danger" @click="removeLink(link.id)">
          删除
        </button>
      </div>
    </section>

    <section v-if="related.length" class="related-block">
      <span class="field-label">相关知识</span>
      <button
        v-for="entry in related"
        :key="entry.id"
        class="related-row related-link"
        @click="selectRelated(entry)"
      >
        {{ knowledgeLabel(entry) }}
      </button>
    </section>

    <footer class="preview-footer">
      <button class="text-button text-danger" @click="remove">
        删除这条知识
      </button>
    </footer>
  </article>
</template>

<style scoped>
.preview-content {
  display: grid;
  gap: 18px;
  min-width: 0;
  padding: 24px;
}

.preview-heading,
.preview-actions,
.preview-meta,
.related-row,
.preview-footer {
  display: flex;
  align-items: center;
}

.preview-heading {
  justify-content: space-between;
  gap: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--line);
}

.preview-heading h2 {
  margin: 5px 0 0;
  font-size: clamp(22px, 3vw, 32px);
  line-height: 1.3;
}

.preview-label {
  color: var(--muted);
  font-size: 12px;
  font-weight: 700;
}

.preview-actions {
  flex-shrink: 0;
  gap: 7px;
}

.preview-meta {
  gap: 16px;
}

.preview-meta .control {
  max-width: 260px;
  min-height: 38px;
}

.textarea {
  resize: vertical;
}

.preview-body .textarea {
  min-height: 320px;
  line-height: 1.75;
}

.related-block {
  display: grid;
  gap: 7px;
}

.related-row {
  justify-content: space-between;
  gap: 14px;
  padding: 9px 11px;
  border: 1px solid var(--line);
  border-radius: 2px;
  background: #f9f8f3;
  color: var(--muted);
  font-size: 12px;
}

.related-link {
  width: 100%;
  text-align: left;
}

.related-link:hover {
  border-color: #9eb9ae;
  color: var(--accent-strong);
}

.preview-footer {
  justify-content: flex-end;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

@media (max-width: 720px) {
  .preview-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .preview-actions {
    width: 100%;
  }

  .preview-actions .button {
    flex: 1;
  }
}
</style>

