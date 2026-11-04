<script setup lang="ts">

import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api'
import { useAuthStore } from '@/stores'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const form = reactive({
  email: '',
  password: '',
})
const busy = ref(false)
const errorMessage = ref('')

const registered = computed(() => route.query.registered === '1')
const redirectPath = computed(() => {
  const redirect = route.query.redirect
  return typeof redirect === 'string' && redirect.startsWith('/') ? redirect : '/knowledge'
})

async function submit() {
  if (busy.value) {
    return
  }

  errorMessage.value = ''
  busy.value = true

  try {
    await auth.login(form)
    await router.replace(redirectPath.value)
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '登录失败，请稍后重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="auth-page">
    <div class="auth-card">
      <div class="auth-mark">PK</div>
      <p class="eyebrow">Personal Knowledge</p>
      <h1>欢迎回来</h1>
      <p class="auth-description">登录后继续管理你的个人知识空间。</p>

      <p v-if="registered" class="message message-success">
        注册成功，请使用新账号登录。
      </p>

      <form class="form-stack" @submit.prevent="submit">
        <label class="field">
          <span class="field-label">邮箱</span>
          <input
            v-model.trim="form.email"
            class="control"
            type="email"
            autocomplete="email"
            placeholder="name@example.com"
            required
          />
        </label>

        <label class="field">
          <span class="field-label">密码</span>
          <input
            v-model="form.password"
            class="control"
            type="password"
            autocomplete="current-password"
            placeholder="请输入密码"
            required
          />
        </label>

        <p v-if="errorMessage" class="message message-error" role="alert">
          {{ errorMessage }}
        </p>

        <button class="button button-primary button-block" :disabled="busy">
          {{ busy ? '正在登录…' : '登录' }}
        </button>
      </form>

      <p class="auth-switch">
        还没有账号？
        <RouterLink :to="{ name: 'register' }">创建账号</RouterLink>
      </p>
    </div>
  </section>
</template>
