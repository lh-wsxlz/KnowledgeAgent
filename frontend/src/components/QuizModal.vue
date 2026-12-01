<script setup lang="ts">
import type { QuizQuestion } from '@/api'

defineProps<{
  question: QuizQuestion
  answering: boolean
}>()

const emit = defineEmits<{
  choose: [option: string]
  close: []
}>()
</script>

<template>
  <div class="modal-backdrop">
    <section class="quiz-modal" role="dialog" aria-modal="true">
      <span class="quiz-label">选择题</span>
      <h2>{{ question.question }}</h2>
      <div class="option-list">
        <button
          v-for="option in question.options"
          :key="option"
          :disabled="answering"
          @click="emit('choose', option)"
        >
          {{ option }}
        </button>
      </div>
      <button class="text-button" @click="emit('close')">暂时关闭</button>
    </section>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: grid;
  padding: 20px;
  place-items: center;
  background: rgb(20 31 27 / 48%);
  backdrop-filter: blur(4px);
}

.quiz-modal {
  width: min(680px, 100%);
  padding: 28px;
  border-radius: 3px;
  background: var(--surface);
  box-shadow: 0 30px 90px rgb(14 31 24 / 28%);
}

.quiz-label {
  color: var(--accent-strong);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

.quiz-modal h2 {
  margin: 8px 0 22px;
  font-size: 24px;
  line-height: 1.55;
}

.option-list {
  display: grid;
  gap: 10px;
  margin-bottom: 18px;
}

.option-list button {
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 2px;
  background: #fff;
  color: var(--ink);
  text-align: left;
}

.option-list button:hover:not(:disabled) {
  border-color: #8bb5a4;
  background: var(--accent-soft);
}
</style>

