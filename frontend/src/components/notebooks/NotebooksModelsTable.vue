<template>
  <table>
    <thead>
      <tr>
        <th>Model name</th>
        <th>Size</th>
        <th>Created</th>
        <th style="width: 70px"></th>
      </tr>
    </thead>
    <tbody>
      <tr v-if="!files.length">
        <td colspan="4" class="empty">No models added yet.</td>
      </tr>
      <tr v-for="file in files" :key="file.path">
        <td>{{ file.name }}</td>
        <td class="model-size">{{ getSizeText(file.size) }}</td>
        <td>{{ new Date(file.created).toLocaleString() }}</td>
        <td><NotebooksModelAction :file="file" /></td>
      </tr>
    </tbody>
  </table>
</template>

<script setup lang="ts">
import type { LumlFile } from '@/lib/databases/database.interfaces'
import { getSizeText } from '@/helpers/helpers'
import NotebooksModelAction from './NotebooksModelAction.vue'

defineProps<{ files: LumlFile[] }>()
</script>

<style scoped>
td.empty {
  padding: 20px 16px;
  border: none;
}
</style>
