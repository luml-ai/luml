<script setup lang="ts">
import { ref } from 'vue'
import { Activity } from '@lucide/vue'
import {
  LuiButton,
  LuiConfirmDialog,
  LuiDialog,
  LuiDrawer,
  LuiToast,
  useConfirm,
  useToast,
  vTooltip,
} from '../src'

const dialog = ref(false)
const drawer = ref(false)
const result = ref('')
const toast = useToast()
const confirm = useConfirm()
const footerActions = {
  rightButton: { props: { label: 'Done', onClick: () => (drawer.value = false) } },
}

function requestConfirmation(): void {
  confirm.require({
    header: 'Archive eval?',
    message: 'You can restore this eval later.',
    acceptProps: { label: 'Archive', severity: 'warn', outlined: true },
    rejectLabel: 'Cancel',
    accept: () => (result.value = 'Eval archived'),
    reject: () => (result.value = 'Cancelled'),
    onHide: () => (result.value = 'Dismissed'),
  })
}
</script>
<template>
  <section>
    <h3>Dialog, drawer and services</h3>
    <div class="examples">
      <LuiButton label="Open dialog" @click="dialog = true" />
      <LuiButton label="Open drawer" severity="secondary" @click="drawer = true" />
      <LuiButton label="Request confirmation" variant="outlined" @click="requestConfirmation" />
      <LuiButton
        v-tooltip.top="'Preview a notification'"
        label="Show toast"
        variant="text"
        @click="
          toast.add({
            severity: 'success',
            summary: 'Export ready',
            detail: '150 rows exported',
            life: 3000,
          })
        "
      />
      <output>{{ result }}</output>
    </div>
    <LuiDialog v-model:visible="dialog" header="Eval details" draggable>
      300 evals across three models
      <template #footer><LuiButton label="Done" @click="dialog = false" /></template>
    </LuiDialog>
    <LuiDrawer
      v-model:visible="drawer"
      title="Trace details"
      :icon="Activity"
      :footer-actions="footerActions"
    >
      All 12 spans completed in 320 ms.
    </LuiDrawer>
    <LuiToast />
    <LuiConfirmDialog />
  </section>
</template>
<style scoped>
h3 {
  font-size: var(--p-app-lg-font-size);
}
.examples {
  display: flex;
  gap: 1rem;
  align-items: center;
  flex-wrap: wrap;
}
</style>
