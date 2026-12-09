<template>
  <UiDialogRight
    :visible="true"
    :icon="Bolt"
    title="Version settings"
    :footer-actions="footerActions"
    @update:visible="emit('close')"
  >
    <form id="skill-version-form" class="form" @submit.prevent="save">
      <div class="field">
        <label for="skill-version-number" class="label">Version</label>
        <InputText id="skill-version-number" :model-value="`v${version.version}`" fluid disabled />
      </div>
      <div class="field">
        <label for="skill-version-added" class="label">Added</label>
        <InputText
          id="skill-version-added"
          :model-value="new Date(version.created_at).toLocaleString()"
          fluid
          disabled
        />
      </div>
      <div class="field">
        <label id="skill-version-stage-label" class="label">Stage</label>
        <Select
          v-model="stageId"
          aria-labelledby="skill-version-stage-label"
          :options="stages"
          option-label="name"
          option-value="id"
          placeholder="Select stage"
          show-clear
          fluid
        >
          <template #value="{ value, placeholder }">
            <Tag v-if="value" :severity="getStageTagSeverity(stageName(value))">
              {{ stageName(value) }}
            </Tag>
            <span v-else class="placeholder">{{ placeholder }}</span>
          </template>
          <template #option="{ option }">
            <Tag :severity="getStageTagSeverity(option.name)">{{ option.name }}</Tag>
          </template>
        </Select>
      </div>
      <SkillWarning
        v-if="stageHolder"
        :title="`${stageName(stageId)} is on v${stageHolder.version}.`"
        :description="`Once saved, v${stageHolder.version} leaves ${stageName(stageId)}.`"
      />
      <Message v-if="pinned.length" severity="secondary" variant="simple" size="small">
        {{ listNames(pinned) }} {{ pinned.length === 1 ? 'uses' : 'use' }} v{{ version.version }}.
        Move {{ pinned.length === 1 ? 'it' : 'them' }} to another version in {{ settingsTitle }}
        to delete it.
      </Message>
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Bolt } from '@lucide/vue'
import { InputText, Message, Select, Tag, useToast } from 'primevue'
import UiDialogRight, { type FooterActions } from '@/components/ui/dialogs/UiDialogRight.vue'
import { getStageTagSeverity } from '@/components/tracks/tracks.const'
import { api } from '@/lib/api'
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import type { SkillScope, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { listNames, pinnedAgents } from '@/lib/skills/skill-versions'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import SkillWarning from './SkillWarning.vue'

const props = withDefaults(
  defineProps<{
    scope: SkillScope
    version: SkillVersion
    versions: SkillVersion[]
    stages: TrackStage[]
    /** Where pinned agents are moved: Skill settings, or Skill version of an own skill. */
    settingsTitle?: string
  }>(),
  { settingsTitle: 'Skill settings' },
)
const emit = defineEmits<{ close: []; saved: [version: SkillVersion]; delete: [] }>()

const toast = useToast()
const saving = ref(false)
const stageId = ref<string | null>(props.version.stage_id)

const pinned = computed(() => pinnedAgents(props.version).map((agent) => agent.name))
const stageHolder = computed(() =>
  stageId.value
    ? props.versions.find(
        (version) => version.stage_id === stageId.value && version.id !== props.version.id,
      )
    : undefined,
)

function stageName(id: string | null): string {
  return props.stages.find((stage) => stage.id === id)?.name ?? ''
}

const footerActions = computed<FooterActions>(() => ({
  leftButton: {
    props: {
      label: 'Delete version',
      severity: 'warn',
      variant: 'outlined',
      disabled: pinned.value.length > 0 || saving.value,
      onClick: () => emit('delete'),
    },
  },
  rightButton: {
    props: {
      label: 'Save changes',
      type: 'submit',
      form: 'skill-version-form',
      loading: saving.value,
    },
  },
}))

async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    const saved = await api.organizationSkills.updateVersion(
      props.scope,
      props.version.skill_id,
      props.version.id,
      { stage_id: stageId.value ?? null },
    )
    toast.add(simpleSuccessToast(`v${saved.version} saved`))
    emit('saved', saved)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not save the version')))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.label {
  font-weight: 500;
  align-self: flex-start;
}
.placeholder {
  color: var(--p-text-muted-color);
}
</style>
