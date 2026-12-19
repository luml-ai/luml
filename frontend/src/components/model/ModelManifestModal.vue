<template>
  <LuiDrawer
    v-model:visible="visible"
    title="Artifact manifest"
    :icon="FileJson2"
    max-width="650px"
  >
    <LuiValueView title="" :text="manifest" initial-type="yaml" />
  </LuiDrawer>
</template>

<script setup lang="ts">
import type { Manifest } from '@fnnx-ai/common/dist/interfaces'
import { FileJson2 } from '@lucide/vue'
import { LuiDrawer, LuiValueView } from '@luml/lui'

defineProps<{ manifest: Manifest }>()
const visible = defineModel<boolean>('visible')
</script>
