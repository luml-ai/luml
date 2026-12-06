import { ref, watch } from 'vue'
import { useToast } from 'primevue'
import { getErrorMessage } from '@/helpers/helpers'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'

export function useOrbitAgentOptions(
  organizationId: () => string | undefined,
  visible: () => boolean | undefined,
) {
  const agents = ref<OrganizationAgent[]>([])
  const toast = useToast()
  watch(
    [organizationId, visible],
    async ([id, open], _, onCleanup) => {
      agents.value = []
      if (!id || !open) return
      let current = true
      onCleanup(() => {
        current = false
      })
      try {
        const roster = await api.agents.list(id)
        if (current) {
          agents.value = roster.filter(
            (agent) => agent.status === 'online' || agent.status === 'offline',
          )
        }
      } catch (error) {
        if (current)
          toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to load organization agents')))
      }
    },
    { immediate: true },
  )
  return agents
}
