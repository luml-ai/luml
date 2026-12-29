<template>
  <div
    class="range-form"
    @keydown.esc="!fromOpen && !toOpen && !$event.isComposing && emit('cancel')"
  >
    <div class="range-columns">
      <div class="range-column">
        <span class="range-label">From</span>
        <LuiDatePicker
          v-model="fromDate"
          v-model:open="fromOpen"
          size="small"
          aria-label="From date"
          :min-date="minDate"
          :max-date="maxDate"
          :highlight-range="rangeBounds"
          fluid
          @date-select="onFromSelect"
        >
          <template #prefix><Calendar :size="12.25" class="date-field-icon" /></template>
          <template #icon><ChevronDown :size="12.25" class="date-field-chevron" /></template>
        </LuiDatePicker>
        <LuiDatePicker
          v-model="fromTime"
          size="small"
          time-only
          hour-format="12"
          aria-label="From time"
          fluid
        />
      </div>
      <div class="range-column">
        <span class="range-label">To</span>
        <LuiDatePicker
          v-model="toDate"
          v-model:open="toOpen"
          size="small"
          aria-label="To date"
          :min-date="fromDate ?? minDate"
          :max-date="maxDate"
          :highlight-range="rangeBounds"
          fluid
        >
          <template #prefix><Calendar :size="12.25" class="date-field-icon" /></template>
          <template #icon><ChevronDown :size="12.25" class="date-field-chevron" /></template>
        </LuiDatePicker>
        <LuiDatePicker
          v-model="toTime"
          size="small"
          time-only
          hour-format="12"
          aria-label="To time"
          fluid
        />
      </div>
    </div>
    <LuiMessage
      v-if="rangeNotice"
      :severity="rangeNotice.severity"
      size="small"
      variant="simple"
      class="range-notice"
      role="status"
    >
      {{ rangeNotice.text }}
    </LuiMessage>
    <LuiButton
      class="apply-button"
      label="Apply"
      severity="secondary"
      fluid
      :disabled="!draftRange"
      @click="onApply"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiButton, LuiDatePicker, LuiMessage } from '@luml/lui'
import { RETENTION_DAYS } from '@/constants/filters'
import { Calendar, ChevronDown } from '@lucide/vue'

const props = defineProps<{
  start: string | null
  end: string | null
}>()

const emit = defineEmits<{
  apply: [range: { start: Date; end: Date }]
  cancel: []
}>()

const initialStart = props.start ? new Date(props.start) : null
const initialEnd = props.end ? new Date(props.end) : null

const fromDate = ref<Date | null>(initialStart)
const fromTime = ref<Date | null>(initialStart)
const toDate = ref<Date | null>(initialEnd)
const toTime = ref<Date | null>(initialEnd)
const fromOpen = ref(false)
const toOpen = ref(false)

const maxDate = new Date()
const minDate = new Date(maxDate.getTime() - RETENTION_DAYS * 24 * 60 * 60 * 1000)

const boundFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

const rangeBounds = computed(() => {
  const start = fromDate.value
  return start ? { start, end: toDate.value ?? start } : null
})

const enteredRange = computed(() => {
  if (!fromDate.value || !toDate.value) return null
  return {
    start: combineDateTime(fromDate.value, fromTime.value, 'start'),
    end: combineDateTime(toDate.value, toTime.value, 'end'),
  }
})

const draftRange = computed(() => {
  if (!enteredRange.value) return null
  const start = clampDate(enteredRange.value.start)
  const end = clampDate(enteredRange.value.end)
  return start < end ? { start, end } : null
})

const rangeNotice = computed<{ severity: 'error' | 'secondary'; text: string } | null>(() => {
  const entered = enteredRange.value
  if (!entered) return null
  if (entered.end <= entered.start) {
    return { severity: 'error', text: 'End must be later than start' }
  }
  if (!draftRange.value) {
    return { severity: 'error', text: `Pick a period within the last ${RETENTION_DAYS} days` }
  }
  if (entered.start < minDate) {
    return {
      severity: 'secondary',
      text: `Start will be moved to ${formatBound(minDate)}, the oldest retained data`,
    }
  }
  if (entered.end > maxDate) {
    return { severity: 'secondary', text: `End will be moved to now (${formatBound(maxDate)})` }
  }
  return null
})

function onFromSelect(date: Date): void {
  if (toDate.value && toDate.value < date) toDate.value = null
  if (fromOpen.value) toOpen.value = true
}

function combineDateTime(date: Date, time: Date | null, edge: 'start' | 'end'): Date {
  const result = new Date(date)
  const hours = time ? time.getHours() : edge === 'start' ? 0 : 23
  const minutes = time ? time.getMinutes() : edge === 'start' ? 0 : 59
  if (edge === 'start') result.setHours(hours, minutes, 0, 0)
  else result.setHours(hours, minutes, 59, 999)
  return result
}

function formatBound(date: Date): string {
  return boundFormatter.format(date)
}

function clampDate(date: Date): Date {
  const time = Math.min(Math.max(date.getTime(), minDate.getTime()), maxDate.getTime())
  return new Date(time)
}

function onApply(): void {
  if (!draftRange.value) return
  emit('apply', draftRange.value)
}
</script>

<style scoped>
.range-form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.range-columns {
  display: flex;
  gap: 10px;
}

.range-column {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 140px;
}

.range-label {
  margin-bottom: -3px;
  font-size: 14px;
  line-height: 21px;
}

.date-field-icon,
.date-field-chevron {
  color: var(--p-surface-400);
}

.date-field-icon {
  margin-inline-end: 8px;
}

.range-notice {
  max-width: 290px;
  margin-block: -8px;
}

.apply-button {
  background-color: var(--p-primary-100);
  border-color: var(--p-primary-100);
  color: var(--p-surface-600);
}
</style>
