import { ref, watch } from 'vue'
import { useToast } from 'primevue'
import { getErrorMessage } from '@/helpers/helpers'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'

export function useOrbitAgentOptions(
  organizationId: () => string | undefined,
  visible: () => boolean | undefined,
  orbitId: () => string | undefined = () => undefined,
) {
  const agents = ref<OrganizationAgent[]>([])
  const toast = useToast()
  watch(
    [organizationId, visible, orbitId],
    async ([id, open, orbit], _, onCleanup) => {
      agents.value = []
      if (!id || !open) return
      let current = true
      onCleanup(() => {
        current = false
      })
      try {
        const roster = await api.agents.list(id)
        if (current) {
          // An orbit-level agent belongs to its one orbit and is never offered for another.
          agents.value = roster.filter(
            (agent) =>
              (agent.status === 'online' || agent.status === 'offline') &&
              (agent.level !== 'orbit' || agent.owner_id === orbit),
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
