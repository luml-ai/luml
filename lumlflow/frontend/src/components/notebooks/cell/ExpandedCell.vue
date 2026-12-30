<template>
  <RightFullHeightDialog v-model:visible="visible" :title="cell.slug" wide>
    <div class="flex flex-col min-w-0">
      <NotebookCellTabs v-model="activeTab" :tabs="tabs" class="mb-4" />
      <NotebookNote v-if="activeTab === NOTE_TAB_ID" :slug="cell.slug" />
      <NotebookCode v-else-if="activeTab === CODE_TAB_ID" :slug="cell.slug" />
      <NotebookLogs v-else-if="activeTab === LOGS_TAB_ID" :slug="cell.slug" />
      <CellOutputTabContent
        v-else
        :key="activeTab"
        :content="content"
        :slug="cell.slug"
        :output="outputOfTab(activeTab)"
      />
    </div>
  </RightFullHeightDialog>
</template>

<script setup lang="ts">
import type { ExpandedCellProps } from '@/components/notebooks/cell/cell.interface'
import { toRef } from 'vue'
import RightFullHeightDialog from '@/dialogs/RightFullHeightDialog.vue'
import NotebookCellTabs from '@/components/notebooks/cell/NotebookCellTabs.vue'
import NotebookCode from '@/components/notebooks/cell/NotebookCode.vue'
import NotebookLogs from '@/components/notebooks/cell/NotebookLogs.vue'
import NotebookNote from '@/components/notebooks/cell/NotebookNote.vue'
import CellOutputTabContent from '@/components/notebooks/cell/preview/CellOutputTabContent.vue'
import {
  CODE_TAB_ID,
  LOGS_TAB_ID,
  NOTE_TAB_ID,
  outputOfTab,
  useCellTabs,
} from '@/composables/useCellTabs'

const props = defineProps<ExpandedCellProps>()
const visible = defineModel<boolean>('visible', { required: true })
const { tabs, activeTab, content } = useCellTabs(toRef(props, 'cell'))
</script>
