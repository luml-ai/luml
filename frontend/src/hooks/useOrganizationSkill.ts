import { ref, watch, type Ref } from 'vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { Skill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { useOrganizationStore } from '@/stores/organization'
import { getErrorMessage } from '@/helpers/helpers'

/** One skill of the organization with its versions and the organization's agents. */
export function useOrganizationSkill(organizationId: Ref<string>, skillId: Ref<string>) {
  const store = useOrganizationStore()
  const skill = ref<Skill | null>(null)
  const versions = ref<SkillVersion[]>([])
  const agents = ref<OrganizationAgent[]>([])
  const loading = ref(true)
  const error = ref('')
  let request = 0

  async function reload(): Promise<void> {
    const current = ++request
    try {
      const [loadedSkill, loadedVersions, loadedAgents] = await Promise.all([
        api.organizationSkills.get(organizationId.value, skillId.value),
        api.organizationSkills.listVersions(organizationId.value, skillId.value),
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

  watch([organizationId, skillId], init, { immediate: true })

  return { skill, versions, agents, loading, error, reload }
}
