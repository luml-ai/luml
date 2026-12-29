<template>
  <LuiField v-slot="{ field }" :name="name" label="Stage">
    <LuiSelect
      v-bind="{
        ...field,
        'onUpdate:modelValue': (value: unknown) => field['onUpdate:modelValue'](value ?? undefined),
      }"
      :clearable="showClear"
      fluid
      placeholder="Select stage"
      :options="options.map((stage) => ({ label: stage.name, value: stage.id }))"
    >
      <template #value="{ option }">
        <LuiTag :severity="getStageTagSeverity(option.label)">{{ option.label }}</LuiTag>
      </template>
      <template #option="{ option }">
        <LuiTag :severity="getStageTagSeverity(option.label)">{{ option.label }}</LuiTag>
      </template>
    </LuiSelect>
  </LuiField>
</template>

<script setup lang="ts">
import type { TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import { LuiField, LuiSelect, LuiTag } from '@luml/lui'
import { getStageTagSeverity } from './tracks.const'

interface Props {
  options: TrackStage[]
  name?: string
  showClear?: boolean
}

withDefaults(defineProps<Props>(), {
  name: 'stage_id',
})
</script>
