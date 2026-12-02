<script setup lang="ts">
import { ref, watch } from 'vue'

import {
  ApiError,
  answerQuizQuestion,
  getQuestionExplanation,
} from '@/api'
import QuizModal from './QuizModal.vue'

const props = defineProps<{
  question: {
    id: number
    question_type: string
    question: string
    options: string[] | null
    hint: string
    difficulty: string
  }
  answered: boolean
}>()

const emit = defineEmits<{
  updated: []
}>()

const answerText = ref('')
const hintVisible = ref(false)
const explanationLoading = ref(false)
const answering = ref(false)
const showModal = ref(false)
const errorMessage = ref('')

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

async function submit(answer = answerText.value) {
  if (!answer.trim() || answering.value || props.answered) return
  answering.value = true
  errorMessage.value = ''
  try {
    await answerQuizQuestion(props.question.id, answer.trim())
    showModal.value = false
    emit('updated')
  } catch (error) {
    errorMessage.value = errorText(error, '答案提交失败')
  } finally {
    answering.value = false
  }
}

function choose(option: string) {
  answerText.value = option.trim().slice(0, 1)
  void submit(answerText.value)
}

async function showExplanation() {
  if (explanationLoading.value) return
  explanationLoading.value = true
  errorMessage.value = ''
  try {
    await getQuestionExplanation(props.question.id)
    emit('updated')
  } catch (error) {
    errorMessage.value = errorText(error, '详解生成失败')
  } finally {
    explanationLoading.value = false
  }
}

watch(
  () => props.question.id,
  () => {
    answerText.value = ''
    hintVisible.value = false
    errorMessage.value = ''
  },
)
</script>

<template>
  <section class="quiz-message">
    <span class="quiz-meta">
      {{
        question.question_type === 'mcq'
          ? '选择题'
          : question.question_type === 'fill_blank'
            ? '填空题'
            : '简答题'
      }}
      · {{ question.difficulty }}
    </span>
    <h3>{{ question.question }}</h3>

    <div v-if="answered" class="quiz-answered">这道题已作答</div>
    <template v-else>
      <button
        v-if="question.question_type === 'mcq'"
        class="button button-primary button-small"
        @click="showModal = true"
      >
        选择答案
      </button>
      <form v-else class="answer-form" @submit.prevent="submit()">
        <textarea
          v-model="answerText"
          class="control textarea"
          rows="3"
          :placeholder="
            question.question_type === 'fill_blank' ? '填写答案' : '写出你的回答'
          "
        ></textarea>
        <button class="button button-primary button-small" :disabled="answering">
          {{ answering ? '提交中…' : '提交答案' }}
        </button>
      </form>
    </template>

    <div class="quiz-actions">
      <button class="text-button" @click="hintVisible = true">查看提示</button>
      <button class="text-button" @click="showExplanation">
        {{ explanationLoading ? '生成详解中…' : '查看详解' }}
      </button>
    </div>

    <p v-if="hintVisible" class="quiz-note">{{ question.hint }}</p>
    <p v-if="errorMessage" class="message message-error">{{ errorMessage }}</p>
    <QuizModal
      v-if="showModal && question.question_type === 'mcq'"
      :question="{
        id: question.id,
        question_type: 'mcq',
        question: question.question,
        options: question.options,
        hint: question.hint,
        difficulty: question.difficulty,
      }"
      :answering="answering"
      @choose="choose"
      @close="showModal = false"
    />
  </section>
</template>

<style scoped>
.quiz-message {
  display: grid;
  gap: 10px;
  margin-top: 10px;
  padding: 12px;
  border: 1px solid #b8d1c6;
  border-radius: 2px;
  background: #f8fcf9;
}

.quiz-meta {
  color: var(--accent-strong);
  font-size: 10px;
  font-weight: 750;
  letter-spacing: 0.06em;
}

.quiz-message h3 {
  margin: 0;
  font-size: 16px;
  line-height: 1.6;
}

.answer-form,
.quiz-actions {
  display: flex;
  gap: 8px;
}

.answer-form {
  align-items: flex-end;
}

.answer-form .textarea {
  flex: 1;
  resize: vertical;
}

.quiz-actions {
  gap: 16px;
}

.quiz-note {
  margin: 0;
  padding: 10px 12px;
  background: #f3f0e6;
  color: #665735;
  font-size: 12px;
  line-height: 1.65;
}

.quiz-answered {
  color: var(--muted);
  font-size: 12px;
}

@media (max-width: 640px) {
  .answer-form {
    align-items: stretch;
    flex-direction: column;
  }
}
</style>

