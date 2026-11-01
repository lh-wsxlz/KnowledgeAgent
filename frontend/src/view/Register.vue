<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'

import { ApiError, registerUser } from '@/api'

const router = useRouter()

const form = reactive({
  email: '',
  username: '',
  password: '',
  confirmPassword: '',
})
const busy = ref(false)
const errorMessage = ref('')

async function submit() {
  if (busy.value) {
    return
  }

  errorMessage.value = ''
  if (form.password !== form.confirmPassword) {
    errorMessage.value = '两次输入的密码不一致'
    return
  }

  busy.value = true
  try {
    await registerUser({
      email: form.email,
      username: form.username,
      password: form.password,
    })
    await router.replace({
      name: 'login',
      query: { registered: '1' },
    })
  } catch (error) {
    errorMessage.value =
      error instanceof ApiError ? error.message : '注册失败，请稍后重试'
  } finally {
    busy.value = false
  }
}

</script>

<template>
  <section class="auth-page">
    <div class="auth-card">
      <div class="auth-mark">PK</div>
      <p class="eyebrow">Create account</p>
      <h1>开始记录</h1>
      <p class="auth-description">创建一个账号，建立属于你的知识空间。</p>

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
          <span class="field-label">用户名</span>
          <input
            v-model.trim="form.username"
            class="control"
            type="text"
            autocomplete="username"
            minlength="3"
            maxlength="50"
            placeholder="至少 3 个字符"
            required
          />
        </label>

        <label class="field">
          <span class="field-label">密码</span>
          <input
            v-model="form.password"
            class="control"
            type="password"
            autocomplete="new-password"
            minlength="8"
            maxlength="128"
            placeholder="至少 8 个字符"
            required
          />
        </label>

        <label class="field">
          <span class="field-label">确认密码</span>
          <input
            v-model="form.confirmPassword"
            class="control"
            type="password"
            autocomplete="new-password"
            minlength="8"
            maxlength="128"
            placeholder="再次输入密码"
            required
          />
        </label>

        <p v-if="errorMessage" class="message message-error" role="alert">
          {{ errorMessage }}
        </p>

        <button class="button button-primary button-block" :disabled="busy">
          {{ busy ? '正在创建…' : '创建账号' }}
        </button>
      </form>

      <p class="auth-switch">
        已经有账号？
        <RouterLink :to="{ name: 'login' }">返回登录</RouterLink>
      </p>
    </div>
  </section>
</template>
