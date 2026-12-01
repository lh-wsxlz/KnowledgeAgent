<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { ApiError, listReviewBatches, type IngestJob } from '@/api'

const router = useRouter()
const jobs = ref<IngestJob[]>([])
const loading = ref(false)
const errorMessage = ref('')

async function load() {
  loading.value = true
  try {
    jobs.value = await listReviewBatches()
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '待审核批次加载失败'
  } finally {
    loading.value = false
  }
}

function openBatch(job: IngestJob) {
  void router.push({ name: 'ingest', query: { reviewJob: String(job.id) } })
}

function stageLabel(stage: string) {
  return (
    {
      pending_review: '等待审核',
      reviewing: '审核中',
      queued_for_revision: '等待 AI 修改',
      ai_revision: 'AI 修改中',
    }[stage] || stage
  )
}

onMounted(load)
</script>

<template>
  <section class="review-page">
    <header class="page-heading">
      <div>
        <h1>待审核</h1>
        <p>AI 已经整理完成的知识草稿，需要确认后才会进入知识库。</p>
      </div>
      <RouterLink class="button button-quiet" :to="{ name: 'knowledge' }">
        返回知识库
      </RouterLink>
    </header>

    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>
    <div v-if="loading" class="empty-state">正在加载审核批次…</div>
    <div v-else-if="jobs.length === 0" class="empty-state">
      当前没有待审核内容。
    </div>
    <div v-else class="review-grid">
      <button
        v-for="job in jobs"
        :key="job.id"
        class="review-card"
        @click="openBatch(job)"
      >
        <span class="eyebrow">批次 #{{ job.id }}</span>
        <strong>{{ job.original_name || '直接输入的知识' }}</strong>
        <span>{{ job.draft_count }} 个草稿 · {{ stageLabel(job.stage) }}</span>
        <time>{{ new Date(job.created_at).toLocaleString('zh-CN') }}</time>
        <span class="enter">进入整批审核 →</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.review-page {
  width: min(1100px, calc(100% - 40px));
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

.review-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.review-card {
  display: grid;
  gap: 9px;
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface);
  color: var(--ink);
  text-align: left;
  box-shadow: var(--shadow-soft);
}

.review-card:hover {
  border-color: #9fc2b2;
  transform: translateY(-2px);
}

.review-card strong {
  font-size: 20px;
}

.review-card span,
.review-card time {
  color: var(--muted);
  font-size: 12px;
}

.review-card .enter {
  margin-top: 8px;
  color: var(--accent-strong);
  font-weight: 700;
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
  .review-page {
    width: min(100% - 28px, 1100px);
  }

  .page-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .review-grid {
    grid-template-columns: 1fr;
  }
}
</style>
