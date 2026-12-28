import { START_LOCATION, type NavigationGuardNext, type RouteLocationNormalized } from 'vue-router'
import { useToast, type ToastServiceMethods } from 'primevue'
import { useAuthStore } from '@/stores/auth'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { getRateLimitMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import {
  ORBIT_TAB_ROUTES,
  RESOURCE_ROUTE_TO_TAB_ROUTE,
  ROUTE_TO_TAB,
  TAB_TO_ROUTE,
} from '@/constants/orbit-navigation'

function toSetup(next: NavigationGuardNext, tab: string) {
  return next({ name: 'setup', query: { tab } })
}

function stayForWait(
  toast: ToastServiceMethods,
  waitMessage: string,
  from: RouteLocationNormalized,
  next: NavigationGuardNext,
) {
  toast.add(simpleErrorToast(waitMessage))
  return from === START_LOCATION ? next({ name: 'home' }) : next(false)
}

function orbitTabRoute(routeName: string) {
  if (ORBIT_TAB_ROUTES.includes(routeName)) return routeName
  return RESOURCE_ROUTE_TO_TAB_ROUTE[routeName] ?? TAB_TO_ROUTE.registry
}

export async function orbitMiddleware(
  to: RouteLocationNormalized,
  from: RouteLocationNormalized,
  next: NavigationGuardNext,
) {
  const authStore = useAuthStore()
  const orbitsStore = useOrbitsStore()
  const organizationStore = useOrganizationStore()
  const toast = useToast()

  const tabRoute = orbitTabRoute(to.name as string)
  const targetTab = ROUTE_TO_TAB[tabRoute] ?? 'registry'

  const onLoadFailure = (error: unknown) => {
    const waitMessage = getRateLimitMessage(error)
    if (!waitMessage) return toSetup(next, targetTab)
    return stayForWait(toast, waitMessage, from, next)
  }

  if (!authStore.isAuth) {
    return toSetup(next, targetTab)
  }

  if (
    !organizationStore.availableOrganizations.length ||
    organizationStore.availableOrganizationsRequest
  ) {
    try {
      await organizationStore.getAvailableOrganizations()
    } catch (error) {
      return onLoadFailure(error)
    }
  }

  const urlOrgId = to.params.organizationId as string

  if (!organizationStore.availableOrganizations.some((org) => org.id === urlOrgId)) {
    return toSetup(next, targetTab)
  }

  if (organizationStore.currentOrganization?.id !== urlOrgId) {
    try {
      await organizationStore.switchOrganization(urlOrgId)
    } catch (error) {
      return onLoadFailure(error)
    }
  } else if (!orbitsStore.orbitsList.length) {
    try {
      await orbitsStore.loadOrbitsList(urlOrgId)
    } catch (error) {
      return onLoadFailure(error)
    }
  }

  const orbitId = to.params.id as string
  const orbitExists = orbitsStore.orbitsList.some((o) => o.id === orbitId)

  if (orbitExists) {
    orbitsStore.setCurrentOrbitId(orbitId, urlOrgId)
    return next()
  }

  const firstOrbit = orbitsStore.orbitsList[0]
  if (firstOrbit) {
    return next({
      name: tabRoute,
      params: { organizationId: urlOrgId, id: firstOrbit.id },
    })
  }

  return toSetup(next, targetTab)
}

export async function setupGuard(
  to: RouteLocationNormalized,
  from: RouteLocationNormalized,
  next: NavigationGuardNext,
) {
  const authStore = useAuthStore()
  const organizationStore = useOrganizationStore()
  const orbitsStore = useOrbitsStore()
  const toast = useToast()

  if (!authStore.isAuth || !organizationStore.currentOrganization) {
    return next()
  }

  const orgId = organizationStore.currentOrganization.id

  if (!orbitsStore.orbitsList.length) {
    try {
      await orbitsStore.loadOrbitsList(orgId)
    } catch (error) {
      const waitMessage = getRateLimitMessage(error)
      if (!waitMessage) return next()
      return stayForWait(toast, waitMessage, from, next)
    }
  }

  const firstOrbit = orbitsStore.orbitsList[0]
  if (!firstOrbit) {
    return next()
  }

  const tab = (to.query.tab as string) ?? 'registry'
  const targetRoute = TAB_TO_ROUTE[tab] ?? 'orbit-collections'

  return next({
    name: targetRoute,
    params: { organizationId: orgId, id: firstOrbit.id },
  })
}
