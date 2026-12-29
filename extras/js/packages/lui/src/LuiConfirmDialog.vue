<script setup lang="ts">
import { computed, shallowRef, useId, watch } from 'vue'
import { DialogDescription } from 'reka-ui'
import LuiButton from './LuiButton.vue'
import LuiDialog from './LuiDialog.vue'
import { useServices } from './services'

defineOptions({ inheritAttrs: false })
const props = defineProps<{ group?: string }>()
const { confirmations } = useServices()
const active = computed(() => confirmations.get(props.group))
const request = shallowRef(active.value)
watch(active, (value) => {
  if (value) request.value = value
})
const description = useId()

function finish(action: 'accept' | 'reject' | 'onHide'): void {
  const current = active.value
  confirmations.delete(props.group)
  current?.[action]?.()
}
</script>
<template>
  <LuiDialog
    v-if="request"
    :visible="!!active"
    @after-hide="request = undefined"
    class="lui-confirm"
    role="alertdialog"
    :header="request.header ?? 'Confirmation'"
    :aria-describedby="description"
    v-bind="$attrs"
    @update:visible="finish('onHide')"
  >
    <DialogDescription as="div" :id="description">{{ request.message }}</DialogDescription>
    <slot :message="request" />
    <template #footer>
      <slot
        name="footer"
        :message="request"
        :accept="() => finish('accept')"
        :reject="() => finish('reject')"
      >
        <LuiButton
          :label="request.rejectLabel ?? request.rejectProps?.label ?? 'No'"
          :severity="request.rejectProps?.severity"
          :variant="request.rejectProps?.outlined ? 'outlined' : request.rejectProps?.variant"
          @click="finish('reject')"
        />
        <LuiButton
          :label="request.acceptLabel ?? request.acceptProps?.label ?? 'Yes'"
          :severity="request.acceptProps?.severity"
          :variant="request.acceptProps?.outlined ? 'outlined' : request.acceptProps?.variant"
          @click="finish('accept')"
        />
      </slot>
    </template>
  </LuiDialog>
</template>
<style scoped>
:global(.lui-dialog.lui-confirm) {
  width: min(400px, 100vw);
}
</style>
