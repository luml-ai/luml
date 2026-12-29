<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { CalendarDays, ChevronLeft, ChevronRight } from '@lucide/vue'
import {
  CalendarDate,
  Time,
  getLocalTimeZone,
  today,
  type DateValue,
} from '@internationalized/date'
import {
  DatePickerRoot,
  DatePickerField,
  DatePickerInput,
  DatePickerTrigger,
  DatePickerContent,
  DatePickerCalendar,
  DatePickerHeader,
  DatePickerPrev,
  DatePickerHeading,
  DatePickerNext,
  DatePickerGrid,
  DatePickerGridHead,
  DatePickerGridRow,
  DatePickerHeadCell,
  DatePickerGridBody,
  DatePickerCell,
  DatePickerCellTrigger,
  TimeFieldRoot,
  TimeFieldInput,
} from 'reka-ui'
import type { ControlProps } from './types'
import LuiButton from './LuiButton.vue'

defineOptions({ inheritAttrs: false })
const props = defineProps<
  ControlProps & {
    id?: string
    name?: string
    minDate?: Date
    maxDate?: Date
    highlightRange?: { start: Date; end: Date } | null
    dateFormat?: 'mm/dd/yy' | 'yy-mm-dd'
    timeOnly?: boolean
    hourFormat?: '12' | '24'
    showButtonBar?: boolean
  }
>()
const model = defineModel<Date | null>()
const emit = defineEmits<{ hide: []; dateSelect: [date: Date] }>()
const open = defineModel<boolean>('open', { default: false })
const outOfRange = shallowRef<CalendarDate>()
const touched = ref(false)
const rangeError = computed(() => touched.value && !!outOfRange.value)
watch(model, (value) => {
  if (value) outOfRange.value = undefined
})
watch(open, (visible) => {
  if (!visible) emit('hide')
})
function calendarDate(date?: Date | null): CalendarDate | undefined {
  if (date && Number.isFinite(date.getTime()))
    return new CalendarDate(date.getFullYear(), date.getMonth() + 1, date.getDate())
}
const min = computed(() => calendarDate(props.minDate))
const max = computed(() => calendarDate(props.maxDate))
const rangeStart = computed(() => calendarDate(props.highlightRange?.start))
const rangeEnd = computed(() => calendarDate(props.highlightRange?.end))
const current = computed(() => (open.value ? today(getLocalTimeZone()) : undefined))
function rangeClasses(day: DateValue, month: number): Record<string, boolean> | undefined {
  if (!rangeStart.value || !rangeEnd.value || day.month !== month) return
  const start = day.compare(rangeStart.value)
  const end = day.compare(rangeEnd.value)
  if (start < 0 || end > 0) return
  return { 'in-range': true, 'range-start': start === 0, 'range-end': end === 0 }
}
function select(date?: { year: number; month: number; day: number }): void {
  outOfRange.value = undefined
  if (!date) {
    model.value = null
    return
  }
  const day = new CalendarDate(date.year, date.month, date.day)
  if ((min.value && day.compare(min.value) < 0) || (max.value && day.compare(max.value) > 0)) {
    outOfRange.value = day
    model.value = null
    return
  }
  const value = day.toDate(getLocalTimeZone())
  model.value = value
  emit('dateSelect', value)
}
function setTime(time?: { hour: number; minute: number }): void {
  if (!time) {
    model.value = null
    return
  }
  const value = new Date(model.value ?? Date.now())
  value.setHours(time.hour, time.minute, 0, 0)
  model.value = value
}
</script>
<template>
  <TimeFieldRoot
    v-if="timeOnly"
    v-slot="{ segments }"
    v-bind="$attrs"
    class="lui-control date"
    :class="[size, { disabled, invalid, fluid }]"
    :id="id"
    :name="name"
    :disabled="disabled"
    :hour-cycle="hourFormat === '24' ? 24 : 12"
    :model-value="model ? new Time(model.getHours(), model.getMinutes()) : null"
    @update:model-value="setTime"
  >
    <TimeFieldInput v-for="(part, index) in segments" :key="index" :part="part.part">{{
      part.value
    }}</TimeFieldInput>
  </TimeFieldRoot>
  <DatePickerRoot
    v-else
    v-model:open="open"
    :model-value="outOfRange ?? calendarDate(model) ?? null"
    :min-value="min"
    :max-value="max"
    :locale="dateFormat === 'yy-mm-dd' ? 'en-CA' : 'en-US'"
    :id="id"
    :name="name"
    :disabled="disabled"
    close-on-select
    prevent-deselect
    @update:model-value="select"
  >
    <DatePickerField
      v-slot="{ segments }"
      v-bind="$attrs"
      class="lui-control date"
      :class="[size, { disabled, invalid, fluid }]"
      :aria-invalid="rangeError || $attrs['aria-invalid']"
      @invalid.capture="touched = true"
      @focusout="
        (event: FocusEvent) => {
          if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null))
            touched = true
        }
      "
    >
      <slot name="prefix" />
      <DatePickerInput
        v-for="(part, index) in segments"
        :key="index"
        :part="part.part"
        :aria-invalid="rangeError || undefined"
        >{{ part.value }}</DatePickerInput
      >
      <DatePickerTrigger class="lui-action trigger" aria-label="Choose date"
        ><slot name="icon"><CalendarDays size="1em" /></slot
      ></DatePickerTrigger>
    </DatePickerField>
    <DatePickerContent class="lui-calendar" :side-offset="4">
      <DatePickerCalendar v-slot="{ grid, weekDays }">
        <DatePickerHeader class="navigation">
          <DatePickerPrev class="lui-action" aria-label="Previous month"
            ><ChevronLeft size="1em"
          /></DatePickerPrev>
          <DatePickerHeading />
          <DatePickerNext class="lui-action" aria-label="Next month"
            ><ChevronRight size="1em"
          /></DatePickerNext>
        </DatePickerHeader>
        <DatePickerGrid
          v-for="month in grid"
          :key="month.value.toString()"
          :class="{ range: highlightRange }"
        >
          <DatePickerGridHead>
            <DatePickerGridRow
              ><DatePickerHeadCell v-for="(day, index) in weekDays" :key="index">{{
                day
              }}</DatePickerHeadCell></DatePickerGridRow
            >
          </DatePickerGridHead>
          <DatePickerGridBody>
            <DatePickerGridRow v-for="(week, index) in month.rows" :key="index">
              <DatePickerCell v-for="day in week" :key="day.toString()" :date="day">
                <DatePickerCellTrigger
                  class="day"
                  :class="rangeClasses(day, month.value.month)"
                  :day="day"
                  :month="month.value"
                >
                  <slot name="day" :date="day.toDate(getLocalTimeZone())">{{ day.day }}</slot>
                </DatePickerCellTrigger>
              </DatePickerCell>
            </DatePickerGridRow>
          </DatePickerGridBody>
        </DatePickerGrid>
      </DatePickerCalendar>
      <div v-if="showButtonBar && current" class="navigation">
        <LuiButton
          size="small"
          variant="text"
          label="Today"
          :disabled="(min && current.compare(min) < 0) || (max && current.compare(max) > 0)"
          @click="
            () => {
              select(current)
              open = false
            }
          "
        />
        <LuiButton
          size="small"
          variant="text"
          label="Clear"
          @click="
            () => {
              select()
              open = false
            }
          "
        />
      </div>
    </DatePickerContent>
  </DatePickerRoot>
</template>
<style scoped>
.date {
  gap: 0;
}
.trigger {
  margin-inline-start: auto;
  padding-left: var(--p-button-gap);
}
:global(.lui-calendar) {
  z-index: 1000;
  background: var(--p-datepicker-panel-background);
  color: var(--p-datepicker-panel-color);
  padding: var(--p-datepicker-panel-padding);
  box-shadow: var(--p-datepicker-panel-shadow);
  border: 1px solid var(--p-datepicker-panel-border-color);
  border-radius: var(--p-datepicker-panel-border-radius);
}
.navigation {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: var(--p-datepicker-title-font-weight);
}
th {
  font-weight: var(--p-datepicker-week-day-font-weight);
  padding: var(--p-datepicker-week-day-padding);
}
.day {
  display: grid;
  place-items: center;
  cursor: pointer;
  width: var(--p-datepicker-date-width);
  height: var(--p-datepicker-date-height);
  border-radius: var(--p-datepicker-date-border-radius);
}
.day[data-today] {
  background: var(--p-datepicker-today-background);
}
.day:hover {
  background: var(--p-datepicker-date-hover-background);
}
.day[data-disabled],
.day[data-outside-view] {
  opacity: var(--p-disabled-opacity);
}
.day[data-disabled] {
  cursor: default;
}
.day[data-selected],
.day.in-range {
  color: var(--p-datepicker-date-selected-color);
  background: var(--p-datepicker-date-selected-background);
}
.range {
  border-spacing: 0 2px;
}
.range td {
  padding-inline: 0;
}
.in-range:not(.range-start) {
  border-start-start-radius: 0;
  border-end-start-radius: 0;
}
.in-range:not(.range-end) {
  border-start-end-radius: 0;
  border-end-end-radius: 0;
}
</style>
