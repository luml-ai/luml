<template>
  <div class="flex items-center gap-1">
    <LuiButton
      class="h-[43px]"
      severity="secondary"
      variant="text"
      :disabled="deleteDisabled"
      aria-label="Delete selected groups"
      @click="onDelete"
    >
      <template #icon>
        <Trash2 :size="14" />
      </template>
    </LuiButton>
    <LuiButton
      class="h-[43px]"
      severity="secondary"
      variant="text"
      :disabled="settingsDisabled"
      aria-label="Edit selected groups"
      @click="onSettings"
    >
      <template #icon>
        <Bolt :size="14" />
      </template>
    </LuiButton>
    <LuiButton
      class="h-[43px]"
      severity="secondary"
      variant="text"
      :disabled="compareDisabled"
      aria-label="Compare selected groups"
      @click="onCompare"
    >
      <template #icon>
        <Repeat :size="14" />
      </template>
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, useConfirm } from '@luml/lui'
import { Trash2, Bolt, Repeat } from '@lucide/vue'
import { useGroupsStore } from '@/store/groups'
import { computed } from 'vue'
import { deleteGroupConfirmOptions } from '@/confirm/confirm'
import { useRouter } from 'vue-router'
import { ROUTE_NAMES } from '@/router/router.const'

const groupsStore = useGroupsStore()
const confirm = useConfirm()
const router = useRouter()

const deleteDisabled = computed(() => {
  return groupsStore.selectedGroups.length === 0
})

const settingsDisabled = computed(() => {
  return groupsStore.selectedGroups.length !== 1
})

const compareDisabled = computed(() => {
  return groupsStore.selectedGroups.length < 2
})

function onDelete() {
  confirm.require(
    deleteGroupConfirmOptions(() => {
      groupsStore.deleteGroups(groupsStore.selectedGroups.map((group) => group.id))
    }, groupsStore.selectedGroups.length > 1),
  )
}

function onSettings() {
  const groupForEdit = groupsStore.selectedGroups[0]
  if (!groupForEdit) throw new Error('Group for edit not found')
  groupsStore.setEditableGroup(groupForEdit)
}

function onCompare() {
  const groupsIds = groupsStore.selectedGroups.map((group) => group.id)
  router.push({ name: ROUTE_NAMES.GROUPS_COMPARISON, query: { groupsIds } })
}
</script>

<style scoped></style>
