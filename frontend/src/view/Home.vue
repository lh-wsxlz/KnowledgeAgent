<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  ApiError,
  getIngestJob,
  getKnowledgeDashboard,
  type IngestJob,
  type KnowledgeDashboard,
  type KnowledgeItem,
} from '@/api'
import { useAuthStore } from '@/stores'

const auth = useAuthStore()
const dashboard = ref<KnowledgeDashboard | null>(null)
const activeJob = ref<IngestJob | null>(null)
const activeMessage = ref('')
const loading = ref(false)
const errorMessage = ref('')

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 11) return '早上好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

function knowledgeLabel(item: KnowledgeItem) {
  return item.title || item.query_links[0]?.question_text || `知识 ${item.id}`
}

async function load() {
  loading.value = true
  try {
    dashboard.value = await getKnowledgeDashboard()
    const current = dashboard.value.active_batch_list[0]
    if (current) {
      const detail = await getIngestJob(current.id)
      activeJob.value = detail.job
      activeMessage.value =
        detail.events.at(-1)?.message || detail.job.stage || 'AI 正在处理'
    }
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '工作台加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="home-page">
    <header class="home-hero">
      <div>
        <p class="eyebrow">Workspace</p>
        <h1>{{ greeting }}，{{ auth.user?.username }}</h1>
        <p>从一问一答、笔记或长文档开始，AI 会先审核，再由你决定是否入库。</p>
      </div>
      <div class="hero-actions">
        <RouterLink class="button button-primary" :to="{ name: 'knowledge', query: { new: '1' } }">
          录入知识
        </RouterLink>
        <RouterLink class="button button-quiet" :to="{ name: 'assistant', query: { mode: 'agent' } }">
          开始 AI 对话
        </RouterLink>
      </div>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>
    <div v-if="loading" class="empty-state">正在加载工作台…</div>

    <template v-else-if="dashboard">
      <div class="stats-grid">
        <article>
          <span>已入库知识</span>
          <strong>{{ dashboard.total_knowledge }}</strong>
        </article>
        <article>
          <span>待审核批次</span>
          <strong>{{ dashboard.pending_review }}</strong>
        </article>
        <article>
          <span>AI 正在处理</span>
          <strong>{{ dashboard.active_jobs }}</strong>
        </article>
        <article>
          <span>关联问题</span>
          <strong>{{ dashboard.question_count }}</strong>
        </article>
      </div>

      <div class="dashboard-grid">
        <section class="panel active-panel">
          <div class="panel-heading">
            <div>
              <p class="eyebrow">AI activity</p>
              <h2>AI 正在做什么</h2>
            </div>
            <RouterLink :to="{ name: 'knowledge' }">查看进度</RouterLink>
          </div>
          <div v-if="activeJob" class="active-job">
            <div>
              <strong>{{ activeMessage }}</strong>
              <span>{{ activeJob.progress }}%</span>
            </div>
            <div class="progress-track">
              <span :style="{ width: `${activeJob.progress}%` }"></span>
            </div>
            <small>{{ activeJob.stage }}</small>
          </div>
          <div v-else class="muted-state">当前没有正在执行的 AI 任务。</div>
        </section>

        <section class="panel review-panel">
          <div class="panel-heading">
            <div>
              <p class="eyebrow">Needs review</p>
              <h2>等待你确认</h2>
            </div>
            <RouterLink :to="{ name: 'review' }">全部待审核</RouterLink>
          </div>
          <div v-if="dashboard.pending_batches.length" class="batch-list">
            <RouterLink
              v-for="job in dashboard.pending_batches.slice(0, 4)"
              :key="job.id"
              :to="{ name: 'knowledge', query: { reviewJob: String(job.id) } }"
            >
              <strong>{{ job.original_name || '直接输入的知识' }}</strong>
              <span>{{ job.draft_count }} 个草稿</span>
            </RouterLink>
          </div>
          <div v-else class="muted-state">没有等待审核的内容。</div>
        </section>
      </div>

      <section class="panel recent-panel">
        <div class="panel-heading">
          <div>
            <p class="eyebrow">Recently updated</p>
            <h2>最近知识</h2>
          </div>
          <RouterLink :to="{ name: 'knowledge' }">进入知识库</RouterLink>
        </div>
        <div v-if="dashboard.recent_knowledge.length" class="recent-list">
          <RouterLink
            v-for="item in dashboard.recent_knowledge"
            :key="item.id"
            :to="{ name: 'knowledge' }"
          >
            <span>{{ item.type_path || '类型待确认' }}</span>
            <strong>{{ knowledgeLabel(item) }}</strong>
            <p>{{ item.content }}</p>
          </RouterLink>
        </div>
        <div v-else class="muted-state">知识库还是空的，先录入第一条知识。</div>
      </section>
    </template>
  </section>
</template>

<style scoped>
.home-page {
  width: min(1240px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(32px, 6vw, 72px) 0;
}

.home-hero,
.panel-heading,
.active-job > div:first-child {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}

.home-hero {
  margin-bottom: 28px;
}

.home-hero h1 {
  margin: 6px 0 8px;
  font-size: clamp(38px, 5vw, 66px);
  letter-spacing: -0.06em;
}

.home-hero p:last-child {
  max-width: 650px;
  margin: 0;
  color: var(--muted);
  line-height: 1.7;
}

.hero-actions {
  display: flex;
  gap: 9px;
  flex-wrap: wrap;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.stats-grid article {
  display: grid;
  gap: 9px;
  padding: 20px;
  border: 1px solid var(--line);
  border-radius: 17px;
  background: var(--surface);
}

.stats-grid span {
  color: var(--muted);
  font-size: 11px;
}

.stats-grid strong {
  font-size: 34px;
  letter-spacing: -0.05em;
}

.dashboard-grid {
  display: grid;
  grid-template-columns: 1.1fr 0.9fr;
  gap: 16px;
}

.panel {
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 19px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.panel-heading {
  margin-bottom: 18px;
}

.panel-heading h2 {
  margin: 4px 0 0;
  font-size: 24px;
}

.panel-heading a {
  font-size: 12px;
  font-weight: 700;
  text-decoration: none;
}

.active-job {
  display: grid;
  gap: 10px;
}

.active-job > div:first-child {
  font-size: 13px;
}

.progress-track {
  height: 7px;
  overflow: hidden;
  border-radius: 999px;
  background: #edf0eb;
}

.progress-track span {
  display: block;
  height: 100%;
  background: var(--accent);
}

.active-job small {
  color: var(--muted);
}

.batch-list,
.recent-list {
  display: grid;
  gap: 9px;
}

.batch-list a,
.recent-list a {
  display: grid;
  gap: 5px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  color: var(--ink);
  text-decoration: none;
}

.batch-list a {
  grid-template-columns: 1fr auto;
}

.batch-list span,
.recent-list span {
  color: var(--muted);
  font-size: 11px;
}

.recent-list a:hover,
.batch-list a:hover {
  border-color: #aec7bd;
  background: #fbfdf9;
}

.recent-list p {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.55;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.recent-panel {
  margin-top: 16px;
}

.muted-state,
.empty-state {
  display: grid;
  min-height: 130px;
  place-items: center;
  color: var(--muted);
  font-size: 13px;
}

.empty-state {
  min-height: 400px;
  border: 1px dashed var(--line);
  border-radius: 20px;
}

@media (max-width: 900px) {
  .home-page {
    width: min(100% - 28px, 1240px);
  }

  .home-hero {
    align-items: flex-start;
    flex-direction: column;
  }

  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .dashboard-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 520px) {
  .stats-grid {
    grid-template-columns: 1fr;
  }
}
</style>
