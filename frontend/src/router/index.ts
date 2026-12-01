import { createRouter, createWebHistory } from 'vue-router'

import { pinia, useAuthStore } from '@/stores'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      name: 'home',
      component: () => import('@/view/Home.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/view/Login.vue'),
      meta: { guestOnly: true },
    },
    {
      path: '/register',
      name: 'register',
      component: () => import('@/view/Register.vue'),
      meta: { guestOnly: true },
    },
    {
      path: '/ingest',
      name: 'ingest',
      component: () => import('@/view/Ingest.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/users',
      name: 'users',
      component: () => import('@/view/Users.vue'),
      meta: { requiresAuth: true, requiresAdmin: true },
    },
    {
      path: '/knowledge',
      name: 'knowledge',
      component: () => import('@/view/Knowledge.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/review',
      name: 'review',
      component: () => import('@/view/ReviewCenter.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/types',
      name: 'types',
      component: () => import('@/view/TypeManager.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/assistant',
      redirect: (to) => ({ name: 'home', query: to.query }),
    },
    {
      path: '/wrong-questions',
      name: 'wrong-questions',
      component: () => import('@/view/WrongQuestions.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/',
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore(pinia)

  try {
    await auth.initialize()
  } catch {
    if (to.meta.requiresAuth || to.meta.requiresAdmin) {
      return { name: 'login' }
    }
  }

  if (to.meta.guestOnly && auth.user) {
    return { name: 'home' }
  }

  if (to.meta.requiresAuth && !auth.user) {
    return {
      name: 'login',
      query: { redirect: to.fullPath },
    }
  }

  if (to.meta.requiresAdmin && !auth.user?.is_admin) {
    return { name: 'home' }
  }

  return true
})

export default router
