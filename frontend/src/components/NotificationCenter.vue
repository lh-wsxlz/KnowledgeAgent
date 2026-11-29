<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  listNotifications,
  markNotificationRead,
  type Notification,
} from '@/api'

const router = useRouter()
const notifications = ref<Notification[]>([])
const open = ref(false)
const toast = ref<Notification | null>(null)
const knownIds = new Set<number>()
let timer: number | undefined
let toastTimer: number | undefined

const unreadCount = computed(
  () => notifications.value.filter((item) => !item.is_read).length,
)

async function refresh() {
  try {
    const next = await listNotifications()
    const newUnread = next.filter(
      (item) => !item.is_read && !knownIds.has(item.id),
    )
    next.forEach((item) => knownIds.add(item.id))
    notifications.value = next
    if (newUnread[0]) {
      showToast(newUnread[0])
    }
  } catch {
    // Polling failures should not interrupt the main workflow.
  }
}

function showToast(notification: Notification) {
  toast.value = notification
  window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => {
    toast.value = null
  }, 6000)
}

async function openNotification(notification: Notification) {
  open.value = false
  toast.value = null
  if (!notification.is_read) {
    await markNotificationRead(notification.id)
    notification.is_read = true
  }
  if (notification.related_id && notification.kind === 'knowledge_review') {
    await router.push({
      name: 'knowledge',
      query: { reviewJob: String(notification.related_id) },
    })
  } else if (notification.kind.startsWith('knowledge_')) {
    await router.push({ name: 'knowledge' })
  } else if (notification.kind.startsWith('quiz')) {
    await router.push({ name: 'home', query: { mode: 'quiz' } })
  }
}

function handleReviewStatusChanged() {
  void refresh()
}

onMounted(() => {
  void refresh()
  window.addEventListener('review-status-changed', handleReviewStatusChanged)
  timer = window.setInterval(refresh, 8000)
})

onBeforeUnmount(() => {
  window.clearInterval(timer)
  window.clearTimeout(toastTimer)
  window.removeEventListener('review-status-changed', handleReviewStatusChanged)
})
</script>

<template>
  <div class="notification-center">
    <button
      class="notification-trigger"
      type="button"
      aria-label="通知"
      @click="open = !open"
    >
      通知
      <span v-if="unreadCount" class="notification-badge">{{ unreadCount }}</span>
    </button>

    <div v-if="open" class="notification-panel">
      <div class="notification-title">通知</div>
      <div v-if="notifications.length === 0" class="notification-empty">
        暂时没有通知
      </div>
      <button
        v-for="notification in notifications"
        :key="notification.id"
        class="notification-item"
        :class="{ unread: !notification.is_read }"
        type="button"
        @click="openNotification(notification)"
      >
        <strong>{{ notification.title }}</strong>
        <span>{{ notification.message }}</span>
      </button>
    </div>

    <button
      v-if="toast"
      class="notification-toast"
      type="button"
      @click="openNotification(toast)"
    >
      <strong>{{ toast.title }}</strong>
      <span>{{ toast.message }}</span>
    </button>
  </div>
</template>

<style scoped>
.notification-center {
  position: relative;
}

.notification-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 0 11px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: #fffdf8;
  color: var(--ink);
  font-size: 12px;
}

.notification-badge {
  display: grid;
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  place-items: center;
  border-radius: 999px;
  background: var(--danger);
  color: #fff;
  font-size: 10px;
}

.notification-panel {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  z-index: 40;
  width: min(340px, calc(100vw - 32px));
  max-height: 420px;
  overflow-y: auto;
  padding: 8px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: #fffdf8;
  box-shadow: 0 22px 60px rgb(31 46 41 / 16%);
}

.notification-title {
  padding: 8px 10px 10px;
  font-size: 12px;
  font-weight: 800;
}

.notification-empty {
  padding: 24px 12px;
  color: var(--muted);
  font-size: 12px;
  text-align: center;
}

.notification-item {
  display: grid;
  width: 100%;
  gap: 4px;
  padding: 11px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--ink);
  text-align: left;
}

.notification-item:hover,
.notification-item.unread {
  background: var(--accent-soft);
}

.notification-item strong {
  font-size: 12px;
}

.notification-item span {
  color: var(--muted);
  font-size: 11px;
  line-height: 1.5;
}

.notification-toast {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 60;
  display: grid;
  width: min(360px, calc(100vw - 32px));
  gap: 5px;
  padding: 15px 16px;
  border: 1px solid #b9d5c9;
  border-radius: 6px;
  background: #f6fcf8;
  color: var(--ink);
  text-align: left;
  box-shadow: 0 18px 50px rgb(21 64 51 / 18%);
}

.notification-toast span {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
}
</style>
