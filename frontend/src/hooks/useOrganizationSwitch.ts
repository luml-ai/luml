import { useRoute, useRouter } from 'vue-router'
import { useOrganizationStore } from '@/stores/organization'
import { useOrbitsStore } from '@/stores/orbits'
import { ROUTE_TO_TAB, TAB_TO_ROUTE } from '@/constants/orbit-navigation'

export function useOrganizationSwitch() {
  const router = useRouter()
  const route = useRoute()
  const organizationStore = useOrganizationStore()
  const orbitsStore = useOrbitsStore()

  async function switchOrganization(organizationId: string) {
    await organizationStore.switchOrganization(organizationId)

    const currentName = route.name as string
    const isOnOrgPage = route.matched.some((r) => r.name === 'organization')
    const hasOrgInUrl = !!route.params.organizationId

    if (isOnOrgPage || currentName === 'agent-profile') {
      await router.push({
        name: isOnOrgPage ? currentName : 'organization-members',
        params: { id: organizationId },
      })
    } else if (hasOrgInUrl) {
      const firstOrbit = orbitsStore.orbitsList[0]
      const tab = ROUTE_TO_TAB[currentName] ?? 'registry'
      const targetRoute = TAB_TO_ROUTE[tab] ?? 'orbit-collections'

      if (firstOrbit) {
        await router.push({
          name: targetRoute,
          params: { organizationId, id: firstOrbit.id },
        })
      } else {
        await router.push({ name: 'setup', query: { tab } })
      }
    }
  }

  return { switchOrganization }
}
