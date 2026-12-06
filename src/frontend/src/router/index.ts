import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'

import { session } from '../stores/session'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/parent' },
  {
    path: '/parent/login',
    name: 'parent-login',
    component: () => import('../views/ParentLoginView.vue'),
  },
  {
    path: '/parent',
    name: 'parent-workbench',
    component: () => import('../views/ParentWorkbenchView.vue'),
    meta: { requiresParent: true },
  },
  {
    path: '/kid',
    name: 'kid-placeholder',
    component: () => import('../views/KidPlaceholderView.vue'),
  },
  { path: '/:pathMatch(.*)*', redirect: '/parent' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to) => {
  if (to.matched.some((record) => record.meta.requiresParent)) {
    const isParent = await session.ensureParent()
    if (!isParent) {
      return { name: 'parent-login', query: { redirect: to.fullPath } }
    }
  }

  if (to.name === 'parent-login') {
    const isParent = await session.ensureParent()
    if (isParent) return { name: 'parent-workbench' }
  }

  return true
})

export default router
