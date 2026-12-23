import { computed, ref, watch, type Ref } from 'vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { Skill, SkillScope, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { useOrganizationStore } from '@/stores/organization'
import { getErrorMessage } from '@/helpers/helpers'

/**
 * One skill with its versions and the organization's agents: a skill of the organization, or
 * with `agentId` an own skill of that agent.
 */
export function useOrganizationSkill(
  organizationId: Ref<string>,
  skillId: Ref<string>,
  agentId: Ref<string | undefined>,
) {
  const store = useOrganizationStore()
  const skill = ref<Skill | null>(null)
  const versions = ref<SkillVersion[]>([])
  const agents = ref<OrganizationAgent[]>([])
  const loading = ref(true)
  const error = ref('')
  let request = 0
  const scope = computed<SkillScope>(() => ({
    organizationId: organizationId.value,
    agentId: agentId.value,
  }))
  const owner = computed(() =>
    agentId.value ? agents.value.find((agent) => agent.id === agentId.value) : undefined,
  )

  async function reload(): Promise<void> {
    const current = ++request
    try {
      const [loadedSkill, loadedVersions, loadedAgents] = await Promise.all([
        api.organizationSkills.get(scope.value, skillId.value),
        api.organizationSkills.listVersions(scope.value, skillId.value),
        api.agents.list(organizationId.value),
      ])
      if (current !== request) return
      skill.value = loadedSkill
      versions.value = [...loadedVersions].sort((a, b) => b.version - a.version)
      agents.value = loadedAgents
      error.value = ''
    } catch (cause) {
      if (current === request) error.value = getErrorMessage(cause, 'Could not load the skill')
    }
  }

  async function init(): Promise<void> {
    loading.value = true
    skill.value = null
    try {
      if (store.currentOrganization?.id !== organizationId.value) {
        await store.getAvailableOrganizations()
        if (store.currentOrganization?.id !== organizationId.value)
          await store.switchOrganization(organizationId.value)
      }
      await reload()
    } catch (cause) {
      error.value = getErrorMessage(cause, 'Could not load the skill')
    } finally {
      loading.value = false
    }
  }

  watch([organizationId, skillId, agentId], init, { immediate: true })

  return { scope, owner, skill, versions, agents, loading, error, reload }
}
