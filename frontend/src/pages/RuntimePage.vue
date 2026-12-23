<template>
  <div class="runtime">
    <UploadData
      v-if="!showDashboard"
      :remove-callback="removeModel"
      :upload-callback="createModelFromFile"
      @continue="showDashboard = true"
    />
    <TabularDashboard
      v-else-if="model && currentTag"
      :current-tag="currentTag"
      :model="model"
      @finish="exit"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import UploadData from '@/components/runtime/UploadData.vue'
import TabularDashboard from '@/components/runtime/dashboard/tabular/index.vue'
import { useFnnxModel } from '@/hooks/useFnnxModel'
import { useRouteLeaveConfirm } from '@/hooks/useRouteLeaveConfirm'
import { leavePageConfirmOptions } from '@/lib/primevue/data/confirm'

const confirm = useConfirm()
const { currentTag, model, createModelFromFile, removeModel } = useFnnxModel()
const { setGuard } = useRouteLeaveConfirm(leavePageConfirmOptions(() => {}))
const showDashboard = ref(false)

watch(showDashboard, setGuard, { immediate: true })

function exit(): void {
  confirm.require(
    leavePageConfirmOptions(() => {
      removeModel()
      showDashboard.value = false
    }),
  )
}
</script>
