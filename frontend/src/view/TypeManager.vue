<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  ApiError,
  createKnowledgeType,
  deleteKnowledgeTypeWithStrategy,
  getKnowledgeTypeDeleteImpact,
  listKnowledgeTypes,
  mergeKnowledgeTypes,
  suggestKnowledgeTypeChanges,
  updateKnowledgeType,
  type KnowledgeType,
  type KnowledgeTypeDeleteImpact,
  type KnowledgeTypeSuggestion,
} from '@/api'

const types = ref<KnowledgeType[]>([])
const suggestions = ref<KnowledgeTypeSuggestion[]>([])
const deleteTarget = ref<KnowledgeType | null>(null)
const deleteImpact = ref<KnowledgeTypeDeleteImpact | null>(null)
const deleteTargetTypeId = ref<number | null>(null)
const loading = ref(false)
const suggesting = ref(false)
const errorMessage = ref('')

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

async function load() {
  loading.value = true
  try {
    types.value = await listKnowledgeTypes()
  } catch (error) {
    errorMessage.value = errorText(error, '类型加载失败')
  } finally {
    loading.value = false
  }
}

async function addType() {
  const name = window.prompt('输入类型名称，例如 MySQL')
  if (!name?.trim()) return
  try {
    await createKnowledgeType({ name: name.trim() })
    await load()
  } catch (error) {
    errorMessage.value = errorText(error, '创建类型失败')
  }
}

async function renameType(type: KnowledgeType) {
  const name = window.prompt('输入新的类型名称', type.name)
  if (!name?.trim()) return
  try {
    await updateKnowledgeType(type.id, { name: name.trim() })
    await load()
  } catch (error) {
    errorMessage.value = errorText(error, '重命名失败')
  }
}

async function mergeType(type: KnowledgeType) {
  const target = window.prompt('输入要合并到的目标类型名称')
  if (!target?.trim()) return
  const destination = types.value.find((item) => item.name === target.trim())
  if (!destination) {
    errorMessage.value = '目标类型不存在'
    return
  }
  if (!window.confirm(`把 ${type.name} 合并到 ${destination.name}？`)) return
  try {
    await mergeKnowledgeTypes(type.id, destination.id)
    await load()
  } catch (error) {
    errorMessage.value = errorText(error, '合并类型失败')
  }
}

async function removeType(type: KnowledgeType) {
  try {
    deleteImpact.value = await getKnowledgeTypeDeleteImpact(type.id)
    deleteTarget.value = type
    deleteTargetTypeId.value = null
  } catch (error) {
    errorMessage.value = errorText(error, '删除影响加载失败')
  }
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  const useTarget = deleteTargetTypeId.value !== null
  try {
    await deleteKnowledgeTypeWithStrategy(deleteTarget.value.id, {
      knowledge_action: useTarget ? 'move' : 'unclassify',
      target_type_id: useTarget ? deleteTargetTypeId.value ?? undefined : undefined,
    })
    deleteTarget.value = null
    deleteImpact.value = null
    await load()
  } catch (error) {
    errorMessage.value = errorText(error, '删除类型失败')
  }
}

async function askAi() {
  suggesting.value = true
  errorMessage.value = ''
  try {
    suggestions.value = await suggestKnowledgeTypeChanges()
  } catch (error) {
    errorMessage.value = errorText(error, 'AI 类型检查失败')
  } finally {
    suggesting.value = false
  }
}

function typePath(id: number | null) {
  return types.value.find((item) => item.id === id)?.name || '?'
}

async function applySuggestion(suggestion: KnowledgeTypeSuggestion) {
  if (suggestion.action === 'merge' && suggestion.target_id) {
    try {
      await mergeKnowledgeTypes(suggestion.source_id, suggestion.target_id)
    } catch (error) {
      errorMessage.value = errorText(error, '应用合并建议失败')
      return
    }
  } else if (suggestion.action === 'rename' && suggestion.new_name) {
    try {
      await updateKnowledgeType(suggestion.source_id, {
        name: suggestion.new_name,
      })
    } catch (error) {
      errorMessage.value = errorText(error, '应用重命名建议失败')
      return
    }
  }
  suggestions.value = suggestions.value.filter((item) => item !== suggestion)
  await load()
}

onMounted(load)
</script>

<template>
  <section class="type-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Taxonomy</p>
        <h1>类型管理</h1>
        <p>类型保持单级并列；重复或命名不清时由 AI 提出建议。</p>
      </div>
      <div class="actions">
        <button class="button button-quiet" :disabled="suggesting" @click="askAi">
          {{ suggesting ? 'AI 检查中…' : 'AI 检查重复类型' }}
        </button>
        <button class="button button-primary" @click="addType">新建类型</button>
      </div>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>

    <section v-if="suggestions.length" class="panel suggestions">
      <div class="panel-heading">
        <h2>AI 建议</h2>
        <button class="text-button" @click="suggestions = []">全部忽略</button>
      </div>
      <article v-for="suggestion in suggestions" :key="`${suggestion.source_id}-${suggestion.action}`">
        <strong>{{ typePath(suggestion.source_id) }}</strong>
        <span v-if="suggestion.action === 'merge'">
          → {{ typePath(suggestion.target_id) }}
        </span>
        <span v-else>→ 重命名为 {{ suggestion.new_name }}</span>
        <small>{{ suggestion.reason }}</small>
        <button class="button button-quiet button-small" @click="applySuggestion(suggestion)">
          确认执行
        </button>
      </article>
    </section>

    <div class="panel">
      <div v-if="loading" class="empty-state">正在加载类型…</div>
      <div v-else-if="types.length === 0" class="empty-state">还没有类型。</div>
      <div v-else class="type-list">
        <article
          v-for="type in types"
          :key="type.id"
        >
          <div>
            <strong>{{ type.name }}</strong>
            <small v-if="type.created_by_ai">AI 创建</small>
          </div>
          <div class="row-actions">
            <button class="text-button" @click="renameType(type)">重命名</button>
            <button class="text-button" @click="mergeType(type)">合并</button>
            <button class="text-button text-danger" @click="removeType(type)">删除</button>
          </div>
        </article>
      </div>
    </div>

    <div v-if="deleteTarget && deleteImpact" class="modal-backdrop">
      <section class="delete-modal">
        <p class="eyebrow">Delete type</p>
        <h2>删除 {{ deleteImpact.name }}</h2>
        <p>
          关联知识 {{ deleteImpact.knowledge_count }} 条。知识不会删除，可以设为未分类或移动到其他类型。
        </p>
        <ul v-if="deleteImpact.sample_titles.length">
          <li v-for="title in deleteImpact.sample_titles" :key="title">{{ title }}</li>
        </ul>
        <label class="field">
          <span class="field-label">关联知识去向</span>
          <select v-model="deleteTargetTypeId" class="control">
            <option :value="null">设为未分类</option>
            <option
              v-for="type in types.filter((item) => item.id !== deleteTarget?.id)"
              :key="type.id"
              :value="type.id"
            >
              移动到 {{ type.name }}
            </option>
          </select>
        </label>
        <div class="modal-actions">
          <button class="button button-quiet" @click="deleteTarget = null">
            取消
          </button>
          <button class="button button-primary" @click="confirmDelete">
            确认删除
          </button>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.type-page {
  width: min(1050px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(30px, 5vw, 64px) 0;
}

.page-heading,
.panel-heading,
.actions,
.row-actions {
  display: flex;
  align-items: center;
}

.page-heading {
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 24px;
}

.page-heading h1 {
  margin: 5px 0 8px;
  font-size: clamp(38px, 5vw, 64px);
  letter-spacing: -0.055em;
}

.page-heading p:last-child {
  margin: 0;
  color: var(--muted);
}

.actions,
.row-actions {
  gap: 9px;
}

.panel {
  padding: 20px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.panel-heading {
  justify-content: space-between;
  margin-bottom: 14px;
}

.panel-heading h2 {
  margin: 0;
}

.suggestions {
  display: grid;
  gap: 10px;
  margin-bottom: 16px;
}

.suggestions article {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 5px 12px;
  padding: 12px;
  border-radius: 4px;
  background: #f7f5ed;
}

.suggestions span,
.suggestions small {
  color: var(--muted);
  font-size: 11px;
}

.suggestions button {
  grid-column: 2;
  grid-row: 1 / span 3;
}

.type-list {
  display: grid;
}

.type-list article {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-block: 13px;
  border-bottom: 1px solid var(--line);
}

.type-list article:last-child {
  border-bottom: 0;
}

.type-list article > div:first-child {
  display: grid;
  gap: 3px;
}

.type-list span,
.type-list small {
  color: var(--muted);
  font-size: 10px;
}

.empty-state {
  display: grid;
  min-height: 260px;
  place-items: center;
  color: var(--muted);
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: grid;
  padding: 20px;
  place-items: center;
  background: rgb(20 31 27 / 45%);
  backdrop-filter: blur(5px);
}

.delete-modal {
  display: grid;
  width: min(520px, 100%);
  gap: 14px;
  padding: 26px;
  border-radius: 8px;
  background: var(--surface);
  box-shadow: 0 30px 90px rgb(14 31 24 / 25%);
}

.delete-modal h2 {
  margin: 0;
}

.delete-modal p,
.delete-modal ul {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.6;
}

.delete-modal ul {
  padding-left: 20px;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 9px;
}

@media (max-width: 760px) {
  .type-page {
    width: min(100% - 28px, 1050px);
  }

  .page-heading,
  .type-list article {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
