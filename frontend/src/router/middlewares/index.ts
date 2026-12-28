import type { Router } from 'vue-router'
import { loadLayoutMiddleware } from './LoadLayoutMiddleware'
import { authMiddleware } from './AuthMiddleware'
import { orbitMiddleware, setupGuard } from './OrbitMiddleware'
import { routeIdsMiddleware } from './RouteIdsMiddleware'
import { pendingSignUpMiddleware } from './PendingSignUpMiddleware'

export const installMiddlewares = (router: Router) => {
  router.beforeEach(routeIdsMiddleware)
  router.beforeEach(pendingSignUpMiddleware)
  router.beforeEach(loadLayoutMiddleware)
  router.beforeEach(authMiddleware)
  router.beforeEach((to, from, next) => {
    if (to.matched.some((record) => record.meta.orbitMiddleware)) {
      return orbitMiddleware(to, from, next)
    }
    if (to.name === 'setup') {
      return setupGuard(to, from, next)
    }
    next()
  })
}
