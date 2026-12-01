<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  ApiError,
  deleteWrongQuestion,
  listWrongQuestions,
  updateWrongQuestion,
  type WrongQuestion,
} from '@/api'

const items = ref<WrongQuestion[]>([])
const loading = ref(false)
const errorMessage = ref('')
const tagDrafts = ref<Record<number, string>>({})
const expanded = ref<Set<number>>(new Set())

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

function questionTypeLabel(type: string) {
  return (
    {
      mcq: '选择题',
      fill_blank: '填空题',
      short_answer: '简答题',
    }[type] || type
  )
}

function difficultyLabel(level: string) {
  return (
    {
      easy: '简单',
      medium: '中等',
      hard: '困难',
    }[level] || level
  )
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = await listWrongQuestions()
    tagDrafts.value = Object.fromEntries(
      items.value.map((item) => [item.id, item.tags.join(', ')]),
    )
  } catch (error) {
    errorMessage.value = errorText(error, '错题本加载失败')
  } finally {
    loading.value = false
  }
}

async function save(item: WrongQuestion) {
  try {
    const tags = (tagDrafts.value[item.id] || '')
      .split(',')
      .map((tag) => tag.trim())
      .filter(Boolean)
    Object.assign(
      item,
      await updateWrongQuestion(item.id, {
        note: item.note,
        tags,
        difficulty: item.difficulty,
      }),
    )
    tagDrafts.value[item.id] = item.tags.join(', ')
  } catch (error) {
    errorMessage.value = errorText(error, '错题保存失败')
  }
}

async function remove(item: WrongQuestion) {
  if (!window.confirm('确定从错题本删除这道题吗？')) return
  try {
    await deleteWrongQuestion(item.id)
    items.value = items.value.filter((entry) => entry.id !== item.id)
  } catch (error) {
    errorMessage.value = errorText(error, '错题删除失败')
  }
}

function toggle(id: number) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}

onMounted(load)
</script>

<template>
  <section class="wrong-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">错题整理</p>
        <h1>错题本</h1>
        <p>整理答错的题目，补充自己的笔记、标签和难度。</p>
      </div>
      <RouterLink class="button button-quiet" :to="{ name: 'home', query: { mode: 'quiz' } }">
        返回助手
      </RouterLink>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>
    <div v-if="loading" class="empty-state">正在加载错题…</div>
    <div v-else-if="items.length === 0" class="empty-state">
      还没有错题，去提问模式练习一下。
    </div>

    <div v-else class="wrong-grid">
      <article v-for="item in items" :key="item.id" class="wrong-card">
        <span class="eyebrow">
          {{ questionTypeLabel(item.question_type) }} · {{ difficultyLabel(item.difficulty) }}
        </span>
        <h2>{{ item.question }}</h2>
        <p class="answer-line"><strong>你的答案：</strong>{{ item.user_answer }}</p>
        <p class="answer-line"><strong>反馈：</strong>{{ item.feedback }}</p>

        <button class="text-button" @click="toggle(item.id)">
          {{ expanded.has(item.id) ? '收起标准答案' : '查看标准答案' }}
        </button>
        <div v-if="expanded.has(item.id)" class="answer-panel">
          <p>{{ item.answer }}</p>
          <p v-if="item.explanation">{{ item.explanation }}</p>
        </div>

        <label class="field">
          <span class="field-label">我的笔记</span>
          <textarea v-model="item.note" class="control textarea" rows="4"></textarea>
        </label>
        <label class="field">
          <span class="field-label">标签（逗号分隔）</span>
          <input v-model="tagDrafts[item.id]" class="control" />
        </label>
        <label class="field">
          <span class="field-label">难度</span>
          <select v-model="item.difficulty" class="control">
            <option value="easy">简单</option>
            <option value="medium">中等</option>
            <option value="hard">困难</option>
          </select>
        </label>
        <div class="actions">
          <button class="text-button text-danger" @click="remove(item)">删除</button>
          <button class="button button-primary button-small" @click="save(item)">
            保存
          </button>
        </div>
      </article>
    </div>
  </section>
</template>

<style scoped>
.wrong-page {
  width: min(1180px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(30px, 5vw, 64px) 0;
}

.page-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 28px;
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

.wrong-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.wrong-card {
  display: grid;
  gap: 12px;
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.wrong-card h2 {
  margin: 0;
  font-size: 18px;
  line-height: 1.55;
}

.answer-line {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}

.answer-panel {
  display: grid;
  gap: 8px;
  padding: 12px;
  border-radius: 4px;
  background: #eef4f1;
  color: #355a4d;
  font-size: 12px;
  line-height: 1.65;
}

.answer-panel p {
  margin: 0;
}

.textarea {
  padding-block: 9px;
  resize: vertical;
}

.actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 16px;
}

.empty-state {
  display: grid;
  min-height: 340px;
  place-items: center;
  border: 1px dashed var(--line);
  border-radius: 3px;
  color: var(--muted);
}

@media (max-width: 760px) {
  .wrong-page {
    width: min(100% - 28px, 1180px);
  }

  .page-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .wrong-grid {
    grid-template-columns: 1fr;
  }
}
</style>
