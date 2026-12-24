<template>
  <EvalsToolbar :filters-count="filtersCount" :hidden-columns-count="hiddenColumnsCount"></EvalsToolbar>
  <div class="table-wrapper">
    <DataTable
      :value="rows"
      show-gridlines
      :scrollable="useScroll"
      :scroll-height="useScroll ? '410px' : undefined"
      striped-rows
      :row-class="rowClass"
      class="evals-table"
      table-style="table-layout: fixed;"
      data-key="__rowKey"
    >
      <template #empty>No evals found...</template>
      <ColumnGroup type="header">
        <Row>
          <Column
            v-for="group in groups"
            :key="group.title"
            :rowspan="group.children.length ? 1 : 2"
            :colspan="group.children.length || 1"
            :header-class="{ 'header-cell-parent': true, 'bottom-border': !group.children.length }"
            :header-style="{ width: groupWidth(group) }"
          >
            <template #header>
              <button v-if="group.kind === 'feedback'" class="header-cell-content">
                <Smile :size="16" color="var(--p-primary-500)" />
                <span class="header-cell-title">{{ group.title }}</span>
                <div class="header-cell-dropdown-icon">
                  <component
                    :is="feedbackSummary ? ChevronUp : ChevronDown"
                    :size="16"
                    color="var(--p-datatable-row-toggle-button-color)"
                  />
                </div>
              </button>
              <div v-else class="header-cell-content">
                <component :is="COLUMNS_ICONS[group.kind]" v-if="COLUMNS_ICONS[group.kind]" :size="16" color="var(--p-primary-500)"></component>
                <span class="header-cell-title">{{ group.title }}</span>
              </div>
            </template>
          </Column>
        </Row>
        <Row>
          <Column
            v-for="child in children"
            :key="child.key"
            :header-class="{ 'children-with-left-border': child.firstInGroup, 'bottom-border': true }"
            :sort-field="child.label"
            :sortable="child.kind === 'scores' && !isMultipleModels"
          >
            <template #header>
              <span v-tooltip.top="child.label" class="cell header-cell">
                {{ child.label }}
              </span>
            </template>
          </Column>
        </Row>
        <Row v-if="feedbackSummary">
          <Column
            v-for="column in leafColumns"
            :key="column.key"
            :header-class="{
              'left-border': column.key === feedbackKeys[0],
              'right-border': column.key === feedbackKeys[feedbackKeys.length - 1],
              'bottom-border': true,
            }"
          >
            <template #header>
              <div v-if="column.kind === 'feedback' && feedbackSummary[column.key]">
                <FeedbackSubheader :data="feedbackSummary[column.key]!"></FeedbackSubheader>
              </div>
            </template>
          </Column>
        </Row>
      </ColumnGroup>
      <Column v-for="column in leafColumns" :key="column.key" :field="column.key">
        <template #body="slotProps">
          <div v-if="column.kind === 'modelId'" v-tooltip.top="modelsInfo[slotProps.data.modelId]?.name" class="cell" style="width: 123px">
            <span class="circle" :style="{ backgroundColor: modelsInfo[slotProps.data.modelId]?.color }"></span>
            {{ modelsInfo[slotProps.data.modelId]?.name }}
          </div>
          <button
            v-else-if="column.kind === 'id'"
            v-tooltip.top="slotProps.data.id"
            class="id-cell"
            :class="{ 'id-cell--label': !isMultipleModels || slotProps.data.__isFirstInGroup }"
          >
            <span v-if="!isMultipleModels || slotProps.data.__isFirstInGroup">{{ slotProps.data.id }}</span>
          </button>
          <FeedbackColumn v-else-if="column.kind === 'feedback'" :data="slotProps.data[column.key]"></FeedbackColumn>
          <ExpectationColumn v-else-if="column.kind === 'expectation'" :data="slotProps.data[column.key]"></ExpectationColumn>
          <audio v-else-if="isAudioCell(slotProps.data[column.key])" controls class="cell-audio"></audio>
          <button v-else-if="isImageCell(slotProps.data[column.key])" class="cell-media" aria-label="Open preview">
            <img :src="slotProps.data[column.key].image" :alt="column.key" class="cell-image" />
          </button>
          <button
            v-else-if="isVideoCell(slotProps.data[column.key])"
            class="cell-media cell-video"
            aria-label="Open preview"
          >
            <Play :size="14" />
          </button>
          <div v-else>
            <div v-if="slotProps.data[column.key] === undefined || slotProps.data[column.key] === ''">-</div>
            <div v-else v-tooltip.top="String(slotProps.data[column.key])" class="cell">{{ slotProps.data[column.key] }}</div>
          </div>
        </template>
      </Column>
    </DataTable>
  </div>
</template>

<script setup lang="ts">
import type { EvalsColumnGroup, EvalsColumnKind, EvalsRow, FeedbackPercentages, ModelInfo } from '@/blocks/EvalsDatasetsList/evals'
import type { Component } from 'vue'
import { computed } from 'vue'
import { ChartBar, ChevronDown, ChevronUp, CircleArrowDown, CircleArrowUp, FileText, Play, Smile, Target } from 'lucide-vue-next'
import { Column, ColumnGroup, DataTable, Row } from '@/ui'
import EvalsToolbar from '@/blocks/EvalsDatasetsList/EvalsToolbar.vue'
import FeedbackSubheader from '@/blocks/EvalsDatasetsList/FeedbackSubheader.vue'
import FeedbackColumn from '@/blocks/EvalsDatasetsList/FeedbackColumn.vue'
import ExpectationColumn from '@/blocks/EvalsDatasetsList/ExpectationColumn.vue'
import { isAudioCell, isImageCell, isVideoCell } from './media'

type Props = {
  groups: EvalsColumnGroup[]
  rows: EvalsRow[]
  modelsInfo: Record<string, ModelInfo>
  feedbackSummary?: Record<string, FeedbackPercentages>
  filtersCount?: number
  hiddenColumnsCount?: number
}

const props = defineProps<Props>()

const COLUMNS_ICONS: Partial<Record<EvalsColumnKind, Component>> = {
  inputs: CircleArrowDown,
  outputs: CircleArrowUp,
  refs: FileText,
  scores: ChartBar,
  feedback: Smile,
  expectation: Target,
}

const THUMBNAIL_COLUMN = 128

const isMultipleModels = computed(() => Object.keys(props.modelsInfo).length > 1)

const useScroll = computed(() => props.rows.length > 8)

const children = computed(() =>
  props.groups.flatMap((group) =>
    group.children.map((child, index) => ({ ...child, kind: group.kind, firstInGroup: index === 0 })),
  ),
)

const leafColumns = computed(() =>
  props.groups.flatMap((group) =>
    group.children.length
      ? group.children.map((child) => ({ key: child.key, kind: group.kind }))
      : [{ key: group.kind, kind: group.kind }],
  ),
)

const feedbackKeys = computed(() => leafColumns.value.filter((column) => column.kind === 'feedback').map((column) => column.key))

function groupWidth(group: EvalsColumnGroup): string {
  if (group.kind === 'modelId') return '140px'
  if (!group.children.length) return '200px'
  const perColumn = group.kind === 'feedback' || group.kind === 'expectation' ? 194 : 200
  // An image or video thumbnail needs less room than text or an audio player.
  const widths = group.children.map((child) => {
    const cell = props.rows[0]?.[child.key]
    return isImageCell(cell) || isVideoCell(cell) ? THUMBNAIL_COLUMN : perColumn
  })
  return `${widths.reduce((sum, width) => sum + width, 0)}px`
}

function rowClass(data: EvalsRow): string {
  if (!isMultipleModels.value) return ''
  const classes = [data.__isFirstInGroup ? 'group-first' : 'group-continuation']
  if (data.__hasNextInGroup) classes.push('group-has-next')
  return classes.join(' ')
}
</script>

<style scoped>
/* New in product:PROP-005 B-33: an input, output or reference cell can hold audio, an image
   or a video. An image or video is a thumbnail that opens the preview. */
.cell-audio {
  display: block;
  width: 100%;
  height: 32px;
}

.cell-media {
  display: block;
  width: 96px;
  height: 32px;
  padding: 0;
  border: none;
  border-radius: 4px;
  overflow: hidden;
  cursor: pointer;
}

.cell-image {
  display: block;
  width: 100%;
  height: 100%;
}

.cell-video {
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: var(--p-surface-950);
  color: var(--p-surface-0);
}

.cell {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.header-cell {
  font-weight: var(--p-datatable-column-title-font-weight);
}

.header-cell-content {
  font-weight: var(--p-datatable-column-title-font-weight);
  display: flex;
  gap: 7px;
  align-items: center;
  width: 100%;
  color: var(--p-datatable-header-cell-color);
  text-align: left;
}

button.header-cell-content {
  cursor: pointer;
}

:deep(.header-cell-content svg) {
  flex: 0 0 auto;
}

.header-cell-title {
  flex: 1 1 auto;
}

.header-cell-dropdown-icon {
  flex: 0 0 auto;
}

.table-wrapper {
  overflow-x: auto;
}

.evals-table {
  margin-left: -1px;
  margin-right: -1px;
  font-size: 14px;
}

.evals-table :deep(th) {
  border: none;
}

.evals-table :deep(td:first-child) {
  border-left: none;
}

.evals-table :deep(tbody td:first-child) {
  border-left: 1px solid var(--p-datatable-body-cell-border-color);
}

:deep(.header-cell-parent:not(:first-child)) {
  border-left: 1px solid var(--p-datatable-body-cell-border-color);
}

.evals-table :deep(.children-with-left-border) {
  border-left: 1px solid var(--p-datatable-body-cell-border-color);
}

.circle {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  flex: 0 0 auto;
  margin-bottom: -2px;
}

.evals-table :deep(.left-border) {
  border-left: 1px solid var(--p-datatable-body-cell-border-color);
}

.evals-table :deep(.right-border) {
  position: relative;
}

.evals-table :deep(.right-border)::after {
  content: '';
  position: absolute;
  top: 0;
  right: -1px;
  width: 1px;
  height: 100%;
  background-color: var(--p-datatable-body-cell-border-color);
}

.evals-table :deep(.bottom-border) {
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}

:deep(td) {
  height: 44px;
}

.evals-table :deep(tbody > tr > td:first-child) {
  background: var(--p-datatable-header-cell-background) !important;
  border-right: 2px solid var(--p-datatable-body-cell-border-color) !important;
  position: sticky;
  left: 0;
  z-index: 1;
}

.evals-table :deep(thead > tr:first-child > th:first-child) {
  background: var(--p-datatable-header-cell-background) !important;
  border-right: 2px solid var(--p-datatable-body-cell-border-color) !important;
  position: sticky;
  left: 0;
  z-index: 2;
}

.evals-table :deep(tr.group-continuation td:first-child) {
  border-top: 1px solid transparent;
}

.evals-table :deep(tr.group-has-next td:first-child) {
  border-bottom: 1px solid transparent;
}

.id-cell {
  display: flex;
  align-items: center;
  width: 100%;
  height: 100%;
  background: transparent;
  border: none;
  padding: 0;
  text-align: left;
  cursor: pointer;
  font: inherit;
  color: inherit;
  overflow: hidden;
}

.id-cell > span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.id-cell--label > span {
  text-decoration: underline;
}
</style>
