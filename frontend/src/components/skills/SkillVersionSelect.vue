<template>
  <LuiSelect
    :id="inputId"
    :model-value="hasChoice ? modelValue : null"
    :options="options"
    :aria-label="ariaLabel"
    :disabled="disabled"
    :placeholder="current ? undefined : 'Select a version'"
    fluid
    @update:model-value="emit('update:modelValue', $event as ChoiceKey)"
  >
    <template #value>
      <SkillVersionLabel v-if="current" v-bind="current" />
    </template>
    <template v-if="current && !hasChoice" #prefix>
      <SkillVersionLabel v-bind="current" />
    </template>
    <template #option="{ option }">
      <SkillVersionLabel
        :follows="String(option.value).startsWith('stage:') ? option.label : null"
        :version="versionsByKey.get(String(option.value)) ?? null"
      />
    </template>
  </LuiSelect>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LuiSelect } from '@luml/lui'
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

const options = computed(() =>
  versionGroups(props.versions, props.stages).flatMap((group) =>
    group.items.map((choice) => ({ ...choice, value: choice.key, group: group.label })),
  ),
)
const versionsByKey = computed(
  () => new Map<string, number>(options.value.map((option) => [option.value, option.version])),
)
const hasChoice = computed(() => options.value.some((option) => option.value === props.modelValue))
const current = computed(() => {
  if (!props.modelValue) return props.fallback ?? null
  const described = describeChoice(props.modelValue, props.versions, props.stages)
  if (described.follows || described.version != null) return described
  return props.fallback ?? null
})
</script>
