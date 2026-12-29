<template>
  <LuiTabs
    :items="items"
    :model-value="$route.name as string"
    @update:model-value="$router.push({ name: String($event) })"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      {{ item.label }}
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import {
  LayoutDashboard,
  FileChartLine,
  ScanEye,
  Paperclip,
  Database,
  Folder,
  Workflow,
} from '@lucide/vue'
import { computed } from 'vue'

type Props = {
  showDataTab: boolean
  showCard: boolean
  showExperimentSnapshot: boolean
  showModelAttachments: boolean
  showFiles: boolean

  cardDisabled: boolean
  experimentSnapshotDisabled: boolean
  modelAttachmentsDisabled: boolean
}

const props = defineProps<Props>()

const items = computed(() =>
  [
    {
      label: 'Overview',
      value: 'artifact',
      icon: LayoutDashboard,
      visible: true,
    },
    {
      label: 'Data',
      value: 'dataset',
      icon: Database,
      visible: props.showDataTab,
    },
    {
      label: 'Card',
      value: 'artifact-card',
      icon: FileChartLine,
      visible: props.showCard,
      disabled: props.cardDisabled,
    },
    {
      label: 'Experiment snapshot',
      value: 'experiment-snapshot',
      icon: ScanEye,
      visible: props.showExperimentSnapshot,
      disabled: props.experimentSnapshotDisabled,
    },
    {
      label: 'Attachments',
      value: 'attachments',
      icon: Paperclip,
      visible: props.showModelAttachments,
      disabled: props.modelAttachmentsDisabled,
    },
    {
      label: 'Files',
      value: 'artifact-files',
      icon: Folder,
      visible: props.showFiles,
    },
    {
      label: 'Lineage',
      value: 'lineage',
      icon: Workflow,
      visible: true,
      disabled: false,
    },
  ].filter((item) => item.visible),
)
</script>
