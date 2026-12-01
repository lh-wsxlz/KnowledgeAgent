<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  ApiError,
  createUser,
  deleteUser,
  getAdminOverview,
  listAdminJobs,
  listUsers,
  updateUser,
} from '@/api'
import type { AdminJob, AdminOverview, User, UserUpdateInput } from '@/api'
import { useAuthStore } from '@/stores'

const auth = useAuthStore()
const users = ref<User[]>([])
const loading = ref(false)
const saving = ref(false)
const errorMessage = ref('')
const offset = ref(0)
const limit = 20
const editingId = ref<number | null>(null)
const overview = ref<AdminOverview | null>(null)
const recentJobs = ref<AdminJob[]>([])

const form = reactive({
  email: '',
  username: '',
  password: '',
  is_admin: false,
  is_active: true,
})

const isEditing = computed(() => editingId.value !== null)
const editingSelf = computed(() => editingId.value === auth.user?.id)
const hasPrevious = computed(() => offset.value > 0)
const hasNext = computed(() => users.value.length === limit)

function jobStageLabel(stage: string) {
  return (
    {
      queued: '排队中',
      processing: '处理中',
      extracting: '提取文本',
      planning_chunks: '规划切块',
      chunked: '切块完成',
      reviewing: 'AI 审核中',
      pending_review: '等待审核',
      revising: 'AI 修改中',
      completed: '已完成',
      failed: '失败',
      rejected: '已拒绝',
    }[stage] || stage
  )
}

function resetForm() {
  editingId.value = null
  form.email = ''
  form.username = ''
  form.password = ''
  form.is_admin = false
  form.is_active = true
  errorMessage.value = ''
}

function editUser(user: User) {
  editingId.value = user.id
  form.email = user.email
  form.username = user.username
  form.password = ''
  form.is_admin = user.is_admin
  form.is_active = user.is_active
  errorMessage.value = ''
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    users.value = await listUsers({
      offset: offset.value,
      limit,
    })
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '用户列表加载失败'
  } finally {
    loading.value = false
  }
}

async function loadAdminData() {
  try {
    ;[overview.value, recentJobs.value] = await Promise.all([
      getAdminOverview(),
      listAdminJobs(),
    ])
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '管理概览加载失败'
  }
}

async function submit() {
  if (saving.value) {
    return
  }

  saving.value = true
  errorMessage.value = ''
  try {
    if (editingId.value === null) {
      await createUser({
        email: form.email,
        username: form.username,
        password: form.password,
        is_admin: form.is_admin,
      })
      offset.value = 0
    } else {
      const payload: UserUpdateInput = {
        email: form.email,
        username: form.username,
      }
      if (form.password) {
        payload.password = form.password
      }
      if (!editingSelf.value) {
        payload.is_admin = form.is_admin
        payload.is_active = form.is_active
      }
      await updateUser(editingId.value, payload)
    }

    resetForm()
    await load()
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '保存用户失败'
  } finally {
    saving.value = false
  }
}

async function removeUser(user: User) {
  if (!window.confirm(`确定删除用户 ${user.username} 吗？此操作无法撤销。`)) {
    return
  }

  errorMessage.value = ''
  try {
    await deleteUser(user.id)
    if (users.value.length === 1 && offset.value > 0) {
      offset.value = Math.max(0, offset.value - limit)
    }
    await load()
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '删除用户失败'
  }
}

async function previousPage() {
  if (!hasPrevious.value) {
    return
  }
  offset.value = Math.max(0, offset.value - limit)
  await load()
}

async function nextPage() {
  if (!hasNext.value) {
    return
  }
  offset.value += limit
  await load()
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}

onMounted(() => {
  void load()
  void loadAdminData()
})
</script>

<template>
  <section class="users-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">管理概览</p>
        <h1>用户管理</h1>
        <p class="page-description">
          创建账号、调整权限，并管理用户当前是否可以使用系统。
        </p>
      </div>
      <button class="button button-quiet" @click="resetForm">新建用户</button>
    </header>

    <div v-if="overview" class="overview-grid">
      <article class="overview-card">
        <span>全部用户</span>
        <strong>{{ overview.users }}</strong>
      </article>
      <article class="overview-card">
        <span>启用账号</span>
        <strong>{{ overview.active_users }}</strong>
      </article>
      <article class="overview-card">
        <span>已入库知识</span>
        <strong>{{ overview.approved_knowledge }}</strong>
      </article>
      <article class="overview-card">
        <span>处理中任务</span>
        <strong>{{ overview.pending_jobs }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="message message-error" role="alert">
      {{ errorMessage }}
    </p>

    <div class="users-layout">
      <form class="panel user-form" @submit.prevent="submit">
        <div class="panel-heading">
          <div>
            <p class="eyebrow">{{ isEditing ? '编辑用户' : '新建用户' }}</p>
            <h2>{{ isEditing ? '编辑用户' : '创建用户' }}</h2>
          </div>
          <button
            v-if="isEditing"
            class="text-button"
            type="button"
            @click="resetForm"
          >
            取消编辑
          </button>
        </div>

        <label class="field">
          <span class="field-label">邮箱</span>
          <input
            v-model.trim="form.email"
            class="control"
            type="email"
            autocomplete="email"
            required
          />
        </label>

        <label class="field">
          <span class="field-label">用户名</span>
          <input
            v-model.trim="form.username"
            class="control"
            type="text"
            autocomplete="username"
            minlength="3"
            maxlength="50"
            required
          />
        </label>

        <label class="field">
          <span class="field-label">
            {{ isEditing ? '新密码（留空则不修改）' : '密码' }}
          </span>
          <input
            v-model="form.password"
            class="control"
            type="password"
            autocomplete="new-password"
            minlength="8"
            maxlength="128"
            :required="!isEditing"
            placeholder="至少 8 个字符"
          />
        </label>

        <div class="check-grid">
          <label class="check-row">
            <input
              v-model="form.is_admin"
              type="checkbox"
              :disabled="editingSelf"
            />
            <span>
              <strong>管理员</strong>
              <small>可以管理其他用户</small>
            </span>
          </label>

          <label v-if="isEditing" class="check-row">
            <input
              v-model="form.is_active"
              type="checkbox"
              :disabled="editingSelf"
            />
            <span>
              <strong>账号启用</strong>
              <small>停用后无法登录</small>
            </span>
          </label>
        </div>

        <button class="button button-primary button-block" :disabled="saving">
          {{ saving ? '正在保存…' : isEditing ? '保存修改' : '创建用户' }}
        </button>
      </form>

      <div class="panel table-panel">
        <div class="panel-heading">
          <div>
            <p class="eyebrow">用户列表</p>
            <h2>用户列表</h2>
          </div>
          <span class="record-count">{{ users.length }} 条</span>
        </div>

        <div v-if="loading" class="empty-state">正在加载用户…</div>
        <div v-else-if="users.length === 0" class="empty-state">
          当前页没有用户。
        </div>

        <div v-else class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>用户</th>
                <th>权限</th>
                <th>状态</th>
                <th>创建时间</th>
                <th><span class="sr-only">操作</span></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="user in users" :key="user.id">
                <td>
                  <div class="user-cell">
                    <span class="avatar">{{ user.username.slice(0, 1).toUpperCase() }}</span>
                    <span>
                      <strong>
                        {{ user.username }}
                        <small v-if="user.id === auth.user?.id">（我）</small>
                      </strong>
                      <small>{{ user.email }}</small>
                    </span>
                  </div>
                </td>
                <td>
                  <span :class="['status', user.is_admin ? 'status-admin' : '']">
                    {{ user.is_admin ? '管理员' : '普通用户' }}
                  </span>
                </td>
                <td>
                  <span :class="['status', user.is_active ? 'status-active' : 'status-inactive']">
                    {{ user.is_active ? '启用' : '停用' }}
                  </span>
                </td>
                <td class="date-cell">{{ formatDate(user.created_at) }}</td>
                <td>
                  <div class="row-actions">
                    <button class="text-button" type="button" @click="editUser(user)">
                      编辑
                    </button>
                    <button
                      class="text-button text-danger"
                      type="button"
                      :disabled="user.id === auth.user?.id"
                      @click="removeUser(user)"
                    >
                      删除
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="pagination">
          <button
            class="button button-quiet button-small"
            type="button"
            :disabled="!hasPrevious || loading"
            @click="previousPage"
          >
            上一页
          </button>
          <span>第 {{ Math.floor(offset / limit) + 1 }} 页</span>
          <button
            class="button button-quiet button-small"
            type="button"
            :disabled="!hasNext || loading"
            @click="nextPage"
          >
            下一页
          </button>
        </div>
      </div>
    </div>

    <div v-if="recentJobs.length" class="panel recent-jobs">
      <div class="panel-heading">
        <div>
          <p class="eyebrow">任务监控</p>
          <h2>最近入库任务</h2>
        </div>
      </div>
      <div class="recent-job-list">
        <div v-for="job in recentJobs" :key="job.id">
          <span>#{{ job.id }} · 用户 {{ job.user_id }}</span>
          <strong>{{ job.original_name || '粘贴文本' }}</strong>
          <span>{{ jobStageLabel(job.stage) }} · {{ job.progress }}%</span>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.users-page {
  width: min(1220px, calc(100% - 40px));
  margin: 0 auto;
  padding: clamp(36px, 6vw, 76px) 0;
}

.page-heading,
.panel-heading,
.pagination,
.row-actions {
  display: flex;
  align-items: center;
}

.page-heading {
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 30px;
}

.page-heading h1 {
  margin: 5px 0 8px;
  font-size: clamp(36px, 5vw, 64px);
  letter-spacing: -0.05em;
}

.page-description {
  max-width: 620px;
  margin: 0;
  color: var(--muted);
}

.users-layout {
  display: grid;
  grid-template-columns: minmax(290px, 0.76fr) minmax(0, 1.5fr);
  gap: 20px;
  align-items: start;
}

.overview-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}

.overview-card {
  display: grid;
  gap: 8px;
  padding: 18px;
  border: 1px solid var(--line);
  border-radius: 2px;
  background: var(--surface);
}

.overview-card span {
  color: var(--muted);
  font-size: 11px;
}

.overview-card strong {
  font-size: 30px;
  letter-spacing: -0.04em;
}

.recent-jobs {
  margin-top: 20px;
}

.recent-job-list {
  display: grid;
  gap: 7px;
}

.recent-job-list div {
  display: grid;
  grid-template-columns: 160px 1fr 140px;
  gap: 12px;
  padding: 10px;
  border-radius: 4px;
  background: #faf9f4;
  color: var(--muted);
  font-size: 11px;
}

.recent-job-list strong {
  overflow: hidden;
  color: var(--ink);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.panel {
  padding: 24px;
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface);
  box-shadow: var(--shadow-soft);
}

.panel-heading {
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 22px;
}

.panel-heading h2 {
  margin: 4px 0 0;
  font-size: 23px;
  letter-spacing: -0.03em;
}

.user-form {
  position: sticky;
  top: 96px;
}

.check-grid {
  display: grid;
  gap: 10px;
  margin: 4px 0 18px;
}

.check-row {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 13px;
  border: 1px solid var(--line);
  border-radius: 2px;
  background: #fffdf9;
}

.check-row input {
  width: 17px;
  height: 17px;
  margin-top: 2px;
  accent-color: var(--accent-strong);
}

.check-row span {
  display: grid;
  gap: 3px;
}

.check-row strong {
  font-size: 14px;
}

.check-row small,
.record-count,
.pagination {
  color: var(--muted);
  font-size: 12px;
}

.record-count {
  padding: 6px 10px;
  border-radius: 999px;
  background: var(--accent-soft);
}

.table-scroll {
  overflow-x: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  white-space: nowrap;
}

th,
td {
  padding: 14px 10px;
  border-bottom: 1px solid var(--line);
  text-align: left;
  vertical-align: middle;
}

th {
  color: var(--muted);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

td {
  font-size: 13px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 11px;
}

.user-cell > span:last-child {
  display: grid;
  gap: 3px;
}

.user-cell strong {
  font-size: 14px;
}

.user-cell small {
  color: var(--muted);
  font-size: 11px;
}

.avatar {
  display: grid;
  width: 36px;
  height: 36px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  background: #e8eee9;
  color: var(--accent-strong);
  font-weight: 800;
}

.status {
  display: inline-flex;
  padding: 5px 9px;
  border-radius: 999px;
  background: #f0f1ee;
  color: #5e6864;
  font-size: 11px;
  font-weight: 700;
}

.status-admin {
  background: #edf0ff;
  color: #4658a8;
}

.status-active {
  background: #e6f4ed;
  color: #277455;
}

.status-inactive {
  background: #f9e9e5;
  color: #a04a38;
}

.date-cell {
  color: var(--muted);
}

.row-actions {
  justify-content: flex-end;
  gap: 12px;
}

.pagination {
  justify-content: space-between;
  padding-top: 18px;
}

.empty-state {
  display: grid;
  min-height: 220px;
  place-items: center;
  color: var(--muted);
  font-size: 14px;
}

@media (max-width: 980px) {
  .users-layout {
    grid-template-columns: 1fr;
  }

  .user-form {
    position: static;
  }

  .overview-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 620px) {
  .users-page {
    width: min(100% - 28px, 1220px);
  }

  .page-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .panel {
    padding: 18px;
  }

  .overview-grid {
    grid-template-columns: 1fr;
  }

  .recent-job-list div {
    grid-template-columns: 1fr;
  }
}
</style>
