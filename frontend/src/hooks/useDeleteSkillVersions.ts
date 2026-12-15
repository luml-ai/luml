import { useConfirm, useToast } from 'primevue'
import { api } from '@/lib/api'
import { SkillFileDeletionError } from '@/lib/api/organization-skills/delete-files'
import type { Skill, SkillScope, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { deleteVersionsText, versionsInUseText } from '@/lib/skills/skill-versions'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'

/**
 * Delete of skill versions: refused while agents are pinned to one of them, with a way to
 * the settings that move them (Skill settings, or Skill version of an own skill); otherwise
 * confirmed, naming every version.
 */
export function useDeleteSkillVersions(handlers: {
  openSkillSettings: () => void
  deleted: (versionIds: string[]) => void
  settingsTitle?: () => string
}) {
  const confirm = useConfirm()
  const toast = useToast()

  function requestDelete(scope: SkillScope, skill: Skill, versions: SkillVersion[]): void {
    const settingsTitle = handlers.settingsTitle?.() ?? 'Skill settings'
    const inUse = versionsInUseText(versions, settingsTitle)
    if (inUse) {
      confirm.require({
        ...inUse,
        rejectProps: { label: 'Cancel', severity: 'secondary', outlined: true },
        acceptProps: { label: settingsTitle },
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
          await api.organizationSkills.deleteVersions(scope, skill.id, ids)
          toast.add(simpleSuccessToast(ids.length === 1 ? 'Version deleted' : 'Versions deleted'))
          handlers.deleted(ids)
        } catch (error) {
          if (error instanceof SkillFileDeletionError && error.deleted.length) {
            handlers.deleted(
              versions.filter((v) => error.deleted.includes(v.artifact.id)).map((v) => v.id),
            )
          }
          toast.add(simpleErrorToast(getErrorMessage(error, 'Could not delete the versions')))
        }
      },
    })
  }

  return { requestDelete }
}
