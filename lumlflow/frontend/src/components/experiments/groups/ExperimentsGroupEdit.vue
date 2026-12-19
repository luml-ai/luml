<template>
  <ExperimentSettings
    v-if="groupsStore.editableGroup"
    :key="groupsStore.editableGroup.id"
    kind="group"
    :record="groupsStore.editableGroup"
    :save="groupsStore.updateGroup"
    @close="groupsStore.setEditableGroup(null)"
    @delete="onDelete"
  />
</template>

<script setup lang="ts">
import { useConfirm } from '@luml/lui'
import ExperimentSettings from '@/forms/ExperimentSettings.vue'
import { useGroupsStore } from '@/store/groups'
import { deleteGroupConfirmOptions } from '@/confirm/confirm'

const groupsStore = useGroupsStore()
const confirm = useConfirm()

function onDelete() {
  confirm.require(
    deleteGroupConfirmOptions(() => {
      if (!groupsStore.editableGroup) return
      groupsStore.deleteGroups([groupsStore.editableGroup.id])
    }),
  )
}
</script>
