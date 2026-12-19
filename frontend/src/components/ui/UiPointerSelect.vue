<template>
  <div class="pointers">
    <LuiButton
      class="small-button"
      variant="text"
      :severity="modelValue === 'hand' ? 'primary' : 'secondary'"
      size="small"
      @click="modelValue = 'hand'"
    >
      <template #icon>
        <Pointer :size="14" />
      </template>
    </LuiButton>
    <LuiButton
      class="small-button"
      variant="text"
      :severity="modelValue === 'pointer' ? 'primary' : 'secondary'"
      size="small"
      @click="modelValue = 'pointer'"
    >
      <template #icon>
        <MousePointer2 :size="14" />
      </template>
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { MousePointer2, Pointer } from '@lucide/vue'

const modelValue = defineModel<'pointer' | 'hand'>('modelValue', { required: true })
</script>

<style scoped>
.pointers {
  display: flex;
  align-items: center;
  gap: 6px;
}
.small-button {
  padding: 4px;
  width: auto;
  height: auto;
}
</style>
