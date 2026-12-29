<template>
  <div class="notebooks-table">
    <table>
      <thead>
        <tr>
          <th style="width: 56px"></th>
          <th style="width: 25%">Instance name</th>
          <th>Created</th>
          <th style="width: 200px; padding-left: 36px">Link</th>
          <th style="width: 67px"></th>
        </tr>
      </thead>
      <tbody>
        <tr v-if="!notebooksStore.notebooks?.length">
          <td colspan="5" class="placeholder">
            You don’t have any notebook instances yet. Click “Create instance” to launch one.
          </td>
        </tr>
        <template v-for="instance in notebooksStore.notebooks" :key="instance.name">
          <tr>
            <td>
              <LuiButton
                variant="text"
                severity="secondary"
                rounded
                :aria-label="'Models for ' + (instance.fullname ?? instance.name)"
                :aria-expanded="expanded.has(instance.name)"
                @click="toggle(instance.name)"
              >
                <template #icon>
                  <ChevronDown v-if="expanded.has(instance.name)" :size="14" />
                  <ChevronRight v-else :size="14" />
                </template>
              </LuiButton>
            </td>
            <td>{{ instance.fullname }}</td>
            <td>
              {{ instance.createdAt != null ? new Date(instance.createdAt).toLocaleString() : '' }}
            </td>
            <td>
              <LuiButton variant="text" target="_blank" :href="getLink(instance.name)">
                <span>JupyterLab</span>
                <ExternalLink :size="14" />
              </LuiButton>
            </td>
            <td><NotebookListActions :notebook="instance" /></td>
          </tr>
          <tr v-if="expanded.has(instance.name)">
            <td colspan="5" class="expanded">
              <NotebooksModelsTable :files="instance.files ?? []" />
            </td>
          </tr>
        </template>
      </tbody>
    </table>
  </div>
</template>

<script setup lang="ts">
import { reactive } from 'vue'
import { LuiButton } from '@luml/lui'
import { ChevronDown, ChevronRight, ExternalLink } from '@lucide/vue'
import { useNotebooksStore } from '@/stores/notebooks'
import NotebookListActions from './NotebookListActions.vue'
import NotebooksModelsTable from './NotebooksModelsTable.vue'

const notebooksStore = useNotebooksStore()
const expanded = reactive(new Set<string>())

function toggle(name: string): void {
  if (expanded.has(name)) expanded.delete(name)
  else expanded.add(name)
}

function getLink(databaseName: string): string {
  return import.meta.env.BASE_URL + 'jupyter/lab/index.html?instanceId=' + databaseName
}
</script>

<style scoped>
.notebooks-table {
  overflow-x: auto;
}
table {
  min-width: 50rem;
}
.notebooks-table :deep(table) {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
.notebooks-table :deep(th),
.notebooks-table :deep(td) {
  padding: 12px 16px;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}
.notebooks-table :deep(th) {
  font-weight: 500;
  color: var(--p-datatable-header-cell-color);
  background: var(--p-datatable-header-cell-background);
}
.notebooks-table .placeholder {
  padding: 22px 16px;
}
.notebooks-table .expanded {
  padding: 16px 16px 16px 57px;
  background: var(--p-datatable-header-cell-background);
}
</style>
