<template>
  <div class="flex justify-between items-center gap-10 pb-2.5 max-sm:flex-wrap max-sm:gap-2">
    <div class="flex items-center gap-8">
      <div class="tabular-nums">{{ groupsStore.selectedGroups.length }} Selected</div>
      <ExperimentsGroupButtons />
    </div>
    <div class="max-w-sm w-full">
      <LuiInput
        aria-label="Search experiment groups"
        v-model="search"
        placeholder="Search experiment by name or tags"
        size="small"
        fluid
      >
        <template #suffix>
          <Search class="mr-[14.5px]" :size="12" color="var(--p-iconfield-icon-color)" />
        </template>
      </LuiInput>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiInput } from '@luml/lui'
import { Search } from '@lucide/vue'
import { ref, watch } from 'vue'
import { useGroupsStore } from '@/store/groups'
import ExperimentsGroupButtons from './ExperimentsGroupButtons.vue'

const groupsStore = useGroupsStore()

const search = ref(groupsStore.queryParams.search || '')

function onSearch() {
  groupsStore.setQueryParams({ ...groupsStore.queryParams, search: search.value })
}

watch(search, onSearch)
</script>

<style scoped></style>
