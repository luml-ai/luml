<template>
  <div>
    <LuiButton variant="text" class="px-2.5!" @click="visible = true">
      <Plus :size="14" />
      <span>New lane</span>
    </LuiButton>
    <CreateLaneDialog v-model:visible="visible" />
  </div>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { Plus } from '@lucide/vue'
import { ref } from 'vue'
import CreateLaneDialog from './CreateLaneDialog.vue'

const visible = ref(false)
</script>
