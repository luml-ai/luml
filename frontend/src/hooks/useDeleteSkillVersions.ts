import { useConfirm, useToast } from 'primevue'
import { api } from '@/lib/api'
import type { Skill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { deleteVersionsText, versionsInUseText } from '@/lib/skills/skill-versions'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'

/**
 * Delete of skill versions: refused while agents are pinned to one of them, with a way to
 * Skill settings; otherwise confirmed, naming every version.
 */
export function useDeleteSkillVersions(handlers: {
  openSkillSettings: () => void
  deleted: (versionIds: string[]) => void
}) {
  const confirm = useConfirm()
  const toast = useToast()

  function requestDelete(organizationId: string, skill: Skill, versions: SkillVersion[]): void {
    const inUse = versionsInUseText(versions)
    if (inUse) {
      confirm.require({
        ...inUse,
        rejectProps: { label: 'Cancel', severity: 'secondary', outlined: true },
        acceptProps: { label: 'Skill settings' },
        accept: handlers.openSkillSettings,
      })
      return
    }
    const ids = versions.map((version) => version.id)
    confirm.require({
      ...deleteVersionsText(versions, skill.name),
      rejectProps: { label: 'Cancel' },
      acceptProps: { label: 'Delete', severity: 'warn', outlined: true },
      accept: async () => {
        try {
          await api.organizationSkills.deleteVersions(organizationId, skill.id, ids)
          toast.add(simpleSuccessToast(ids.length === 1 ? 'Version deleted' : 'Versions deleted'))
          handlers.deleted(ids)
        } catch (error) {
          toast.add(simpleErrorToast(getErrorMessage(error, 'Could not delete the versions')))
        }
      },
    })
  }

  return { requestDelete }
}
