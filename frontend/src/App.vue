<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import NotificationCenter from '@/components/NotificationCenter.vue'
import { getKnowledgeDashboard } from '@/api'
import { useAuthStore } from '@/stores'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const reviewCount = ref(0)
const activeJobCount = ref(0)
let summaryTimer: number | undefined

function handleReviewStatusChanged() {
  void refreshSummary()
}

async function refreshSummary() {
  if (!auth.user) {
    reviewCount.value = 0
    activeJobCount.value = 0
    return
  }
  try {
    const dashboard = await getKnowledgeDashboard()
    reviewCount.value = dashboard.pending_review
    activeJobCount.value = dashboard.active_jobs
  } catch {
    reviewCount.value = 0
    activeJobCount.value = 0
  }
}

watch(() => [auth.user?.id, route.fullPath], refreshSummary, { immediate: true })
onMounted(() => {
  window.addEventListener('review-status-changed', handleReviewStatusChanged)
  summaryTimer = window.setInterval(refreshSummary, 8000)
})
onBeforeUnmount(() => {
  window.clearInterval(summaryTimer)
  window.removeEventListener('review-status-changed', handleReviewStatusChanged)
})

async function handleLogout() {
  try {
    await auth.logout()
  } finally {
    await router.replace({ name: 'login' })
  }
}
</script>

<template>
  <div class="app-shell">
    <header v-if="auth.user" class="app-header">
      <RouterLink class="app-brand" :to="{ name: 'home' }">
        <span class="app-brand-mark">知</span>
        <span>个人知识库</span>
      </RouterLink>

      <nav class="app-nav" aria-label="主导航">
        <RouterLink :to="{ name: 'home' }">主页</RouterLink>
        <RouterLink :to="{ name: 'knowledge' }">知识库</RouterLink>
        <RouterLink :to="{ name: 'ingest' }">录入知识</RouterLink>
        <RouterLink :to="{ name: 'types' }">类型</RouterLink>
        <RouterLink
          v-if="activeJobCount"
          class="ai-status"
          :to="{ name: 'ingest' }"
        >
          AI 处理中 {{ activeJobCount }}
        </RouterLink>
        <RouterLink :to="{ name: 'review' }">
          待审核
          <span v-if="reviewCount" class="nav-badge">{{ reviewCount }}</span>
        </RouterLink>
        <RouterLink :to="{ name: 'wrong-questions' }">错题本</RouterLink>
        <RouterLink v-if="auth.user.is_admin" :to="{ name: 'users' }">
          用户管理
        </RouterLink>
      </nav>

      <div class="app-account">
        <NotificationCenter />
        <span class="app-email">{{ auth.user.email }}</span>
        <button class="button button-quiet button-small" @click="handleLogout">
          退出
        </button>
      </div>
    </header>

    <main class="app-main">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
}

.app-header {
  position: sticky;
  top: 0;
  z-index: 20;
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
  gap: 24px;
  min-height: 76px;
  padding: 14px clamp(20px, 4vw, 56px);
  border-bottom: 1px solid var(--line);
  background: rgb(250 248 242 / 92%);
  backdrop-filter: blur(18px);
}

.app-brand,
.app-nav a {
  color: var(--ink);
  text-decoration: none;
}

.app-brand {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  width: fit-content;
  font-weight: 750;
  letter-spacing: -0.02em;
}

.app-brand-mark {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  border-radius: 4px;
  background: var(--ink);
  color: #fffdf8;
  font-size: 12px;
  letter-spacing: 0.08em;
}

.app-nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 8px;
}

.app-nav a {
  padding: 9px 14px;
  border-radius: 4px;
  color: var(--muted);
  font-size: 14px;
  font-weight: 650;
}

.app-nav a:hover,
.app-nav a.router-link-active {
  background: var(--accent-soft);
  color: var(--accent-strong);
}

.nav-badge {
  display: inline-grid;
  min-width: 17px;
  height: 17px;
  margin-left: 4px;
  padding: 0 4px;
  place-items: center;
  border-radius: 999px;
  background: var(--danger);
  color: #fff;
  font-size: 9px;
}

.app-nav a.ai-status {
  background: #f7efdc;
  color: #775a20;
}

.app-account {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  min-width: 0;
}

.app-email {
  overflow: hidden;
  max-width: 220px;
  color: var(--muted);
  font-size: 13px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-main {
  min-height: calc(100vh - 77px);
}

@media (max-width: 760px) {
  .app-header {
    grid-template-columns: 1fr auto;
    gap: 12px;
  }

  .app-brand > span:last-child,
  .app-email {
    display: none;
  }

  .app-nav {
    grid-column: 1 / -1;
    grid-row: 2;
    justify-content: center;
  }

  .app-account {
    grid-column: 2;
    grid-row: 1;
  }

  .app-main {
    min-height: calc(100vh - 125px);
  }
}
</style>
