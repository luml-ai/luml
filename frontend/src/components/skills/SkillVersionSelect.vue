<template>
  <Select
    :input-id="inputId"
    :model-value="modelValue"
    :options="groups"
    option-label="label"
    option-value="key"
    option-group-label="label"
    option-group-children="items"
    :aria-label="ariaLabel"
    :disabled="disabled"
    placeholder="Select a version"
    fluid
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #value="{ placeholder }">
      <SkillVersionLabel v-if="current" v-bind="current" />
      <span v-else class="placeholder">{{ placeholder }}</span>
    </template>
    <template #optiongroup="{ option }">
      <span class="group">{{ option.label }}</span>
    </template>
    <template #option="{ option }">
      <SkillVersionLabel
        :follows="option.kind === 'stage' ? option.label : null"
        :version="option.version"
      />
    </template>
  </Select>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Select } from 'primevue'
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import type { SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { describeChoice, versionGroups, type ChoiceKey } from '@/lib/skills/skill-versions'
import SkillVersionLabel from './SkillVersionLabel.vue'

const props = defineProps<{
  versions: SkillVersion[]
  stages: TrackStage[]
  modelValue: ChoiceKey | null
  /** Shown while the current choice is not among the options, such as a deleted version. */
  fallback?: { follows: string | null; version: number | null }
  inputId?: string
  ariaLabel?: string
  disabled?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: ChoiceKey] }>()

const groups = computed(() => versionGroups(props.versions, props.stages))
const current = computed(() => {
  if (!props.modelValue) return props.fallback ?? null
  const described = describeChoice(props.modelValue, props.versions, props.stages)
  if (described.follows || described.version != null) return described
  return props.fallback ?? null
})
</script>

<style scoped>
.group {
  font-size: 12px;
  font-weight: 500;
  color: var(--p-text-muted-color);
}
.placeholder {
  color: var(--p-select-placeholder-color);
}
</style>
