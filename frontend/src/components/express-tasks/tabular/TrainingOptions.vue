<template>
  <div class="training-options">
    <div class="heading">
      <h2 id="preset-label">Training preset</h2>
      <button type="button" class="groups" @click="groupPicker?.toggle($event)">
        <Layers :size="15" />
        <span>{{ groups.length ? 'Grouped by ' + groups.join(', ') : 'Group related rows' }}</span>
        <ChevronDown :size="14" />
      </button>
      <Popover ref="groupPicker">
        <div class="picker" role="group" aria-labelledby="group-columns">
          <h3 id="group-columns">Group columns</h3>
          <p>
            Rows with matching values stay together during training and evaluation. Group columns
            are excluded from features.
          </p>
          <div class="choices">
            <label v-for="column in groupColumns" :key="column">
              <d-checkbox
                binary
                :aria-label="column"
                :model-value="groups.includes(column)"
                @update:model-value="$emit('changeGroup', column)"
              />
              <span>{{ column }}</span>
            </label>
          </div>
        </div>
      </Popover>
    </div>
    <div class="presets" role="group" aria-labelledby="preset-label">
      <button
        v-for="option in presets"
        :key="option.value"
        type="button"
        class="preset"
        :aria-pressed="preset === option.value"
        :aria-label="option.label"
        :aria-describedby="option.value + '-description'"
        @click="preset = option.value"
      >
        <component :is="option.icon" class="icon" :size="20" />
        <span class="copy">
          <strong>{{ option.label }}</strong>
          <span :id="option.value + '-description'" class="description">{{
            option.description
          }}</span>
        </span>
        <span class="indicator"
          ><Check v-if="preset === option.value" :size="12" :stroke-width="3"
        /></span>
      </button>
    </div>
    <div v-if="preset === 'best'" class="limit">
      <label for="time-limit">Approximate time limit</label>
      <d-input-text
        id="time-limit"
        v-model="timeLimit"
        aria-label="Approximate time limit (seconds)"
        type="number"
        min="0"
        step="any"
        placeholder="e.g. 60"
        size="small"
        :invalid="invalidLimit"
        required
      />
      <span>seconds</span>
      <span v-if="invalidLimit" role="alert">Enter a number greater than zero.</span>
    </div>
    <p v-if="!hasFeatures" role="alert">
      Select at least one feature besides the target and group columns.
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, ChevronDown, Layers, Scale, Trophy, Zap } from '@lucide/vue'
import Popover from 'primevue/popover'
import type { TabularPreset } from '@/lib/data-processing/interfaces'

const props = defineProps<{
  groups: string[]
  columns: string[]
  target: string
  hasFeatures: boolean
}>()
defineEmits<{ changeGroup: [column: string] }>()
const groupColumns = computed(() => props.columns.filter((column) => column !== props.target))
const preset = defineModel<TabularPreset>('preset', { required: true })
const timeLimit = defineModel<string>('timeLimit', { required: true })
const groupPicker = ref<InstanceType<typeof Popover>>()
const invalidLimit = computed(() => !!timeLimit.value && !(Number(timeLimit.value) > 0))

const presets = [
  { value: 'fast', label: 'Fast', icon: Zap, description: 'Get a quick baseline' },
  { value: 'balanced', label: 'Balanced', icon: Scale, description: 'Balance speed and accuracy' },
  { value: 'best', label: 'Best', icon: Trophy, description: 'Tune with Optuna' },
] as const
</script>

<style scoped>
.training-options {
  padding: 16px 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
  font-size: 14px;
  --accent: var(--p-primary-color);
}
[data-theme='dark'] .training-options {
  --accent: var(--p-primary-400);
}
.heading,
.groups,
.preset,
.limit {
  display: flex;
  align-items: center;
  gap: 8px;
}
.heading {
  justify-content: space-between;
}
h2 {
  font-size: 16px;
  font-weight: 600;
  white-space: nowrap;
}
.groups,
.description,
.limit span {
  color: var(--p-text-muted-color);
  font-size: 13px;
}
.groups {
  min-width: 0;
  cursor: pointer;
}
.groups span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.groups svg,
.icon,
.indicator {
  flex-shrink: 0;
}
.groups:hover {
  color: var(--accent);
}
.picker {
  width: min(280px, 75vw);
  font-size: 14px;
}
.picker h3 {
  font-size: 14px;
  font-weight: 600;
}
.picker p {
  margin: 6px 0 12px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--p-text-muted-color);
}
.choices {
  overflow-y: auto;
  max-height: min(35vh, 240px);
  border-top: 1px solid var(--p-content-border-color);
  padding-top: 6px;
}
.choices label {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px;
  border-radius: 6px;
  cursor: pointer;
  overflow-wrap: anywhere;
}
.choices label:hover,
.choices label:focus-within {
  background: var(--p-content-hover-background);
}
.presets {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.preset {
  gap: 12px;
  padding: 13px 16px;
  text-align: left;
  border-radius: 8px;
  color: var(--p-text-color);
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  cursor: pointer;
  transition:
    background-color 0.15s,
    border-color 0.15s;
}
.preset:hover {
  border-color: var(--p-primary-300);
}
.preset:focus-visible,
.groups:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
.copy {
  display: grid;
  gap: 4px;
}
strong {
  font-weight: 600;
}
.icon {
  color: var(--p-text-muted-color);
}
.indicator {
  margin-left: auto;
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 1px solid var(--p-surface-400);
}
.preset[aria-pressed='true'] {
  border-color: var(--accent);
  background: color-mix(in srgb, var(--accent) 7%, var(--p-card-background));
}
.preset[aria-pressed='true'] .icon,
.preset[aria-pressed='true'] strong {
  color: var(--accent);
}
.preset[aria-pressed='true'] .indicator {
  background: var(--accent);
  color: white;
  border-color: transparent;
}
.limit {
  justify-content: flex-end;
  flex-wrap: wrap;
  font-weight: 500;
}
.limit input {
  width: 96px;
}
.training-options [role='alert'] {
  color: var(--p-message-error-color, var(--p-red-500));
}
@media (min-width: 769px) {
  .training-options {
    margin: 0 -80px;
  }
}
@media (max-width: 992px) {
  .preset {
    padding: 12px;
    gap: 8px;
  }
}
@media (max-width: 768px) {
  .presets {
    gap: 6px;
  }
  .preset {
    flex-direction: column;
    text-align: center;
    position: relative;
    padding: 10px 4px;
  }
  .indicator {
    position: absolute;
    top: 6px;
    right: 6px;
    width: 14px;
    height: 14px;
  }
  .description {
    font-size: 12px;
  }
  .limit {
    font-size: 13px;
    justify-content: flex-start;
  }
  .limit input {
    width: 80px;
  }
}
</style>
