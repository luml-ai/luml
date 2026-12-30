<template>
  <LumlflowRightDialog :visible="visible" wide>
    <template #header>
      <div class="dialog-title">
        <h3>{{ cell.slug }}</h3>
      </div>
    </template>
    <div class="expanded">
      <NotebookCellTabList v-model:value="activeTab" :tabs="tabs" class="tabs" />
      <NotebookRunnableCode v-if="activeTab === CODE_TAB_ID" :slug="cell.slug" :source="cell.source" />
      <NotebookLogs v-else-if="activeTab === LOGS_TAB_ID" :logs="cell.logs" />
      <CellTable v-else-if="table" :key="`table-${activeTab}`" :block="table" />
      <NotebookOutput v-else :key="activeTab" :content="content" />
    </div>
  </LumlflowRightDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import LumlflowRightDialog from '@/ui/LumlflowRightDialog.vue'
import NotebookCellTabList from '@/ui/NotebookCellTabList.vue'
import NotebookOutput from '@/blocks/NotebookCell/NotebookOutput.vue'
import NotebookLogs from '@/blocks/NotebookCell/NotebookLogs.vue'
import {
  CODE_TAB_ID,
  LOGS_TAB_ID,
  OUTPUT_TAB_PREFIX,
  cellTabs,
  outputContent,
  type NotebookCellData,
} from '@/blocks/NotebookCell/cell'
import NotebookRunnableCode from '../NotebookRunnableCode/NotebookRunnableCode.vue'
import CellTable from '../CellTable/CellTable.vue'
import { singleTable } from '../CellTable/table'

type Props = {
  cell: NotebookCellData
  visible?: boolean
  /** Tab open at first; the app opens the first one (the first output, else Code). */
  initialTab?: string
}

const props = withDefaults(defineProps<Props>(), { visible: true, initialTab: undefined })

// The same tabs as the card, with the room of half the screen.
const tabs = computed(() => cellTabs(props.cell))
const activeTab = ref<string>(props.initialTab ?? tabs.value[0]?.id ?? CODE_TAB_ID)
const content = computed(() => outputContent(props.cell, activeTab.value.slice(OUTPUT_TAB_PREFIX.length)))
const table = computed(() => singleTable(content.value))
</script>

<style scoped>
.dialog-title {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.expanded {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.tabs {
  margin-bottom: 1rem;
}
</style>
