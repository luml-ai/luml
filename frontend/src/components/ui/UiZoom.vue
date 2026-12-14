<template>
  <div class="zoom">
    <LuiButton
      variant="text"
      severity="secondary"
      size="small"
      class="button"
      @click="emit('zoomOut')"
    >
      <template #icon>
        <ZoomOut :size="14" />
      </template>
    </LuiButton>
    <div class="zoom-value">
      <input v-model="modelValue" type="number" class="zoom-input" @input="changeZoom" />
      <span>%</span>
    </div>
    <LuiButton
      variant="text"
      severity="secondary"
      size="small"
      class="button"
      @click="emit('zoomIn')"
    >
      <template #icon>
        <ZoomIn :size="14" />
      </template>
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import { LuiButton } from '@luml/lui'
import { ZoomIn, ZoomOut } from '@lucide/vue'

interface Emits {
  zoomOut: []
  zoomIn: []
  zoomChange: [value: number]
}

const emit = defineEmits<Emits>()

const modelValue = defineModel<string>('modelValue', { required: true })

function changeZoom(e: Event) {
  const target = e.target as HTMLInputElement
  const value = !isNaN(Number(target.value)) ? Number(target.value) / 100 : 0
  emit('zoomChange', value)
}
</script>

<style scoped>
.zoom {
  border-radius: 8px;
  border: 0.5px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
  box-shadow: var(--card-shadow);
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
}
.zoom-value {
  font-size: 12px;
}
.zoom-input {
  min-width: 0;
  border: none;
  outline: none;
  font-family: 'Inter', sans-serif;
  color: var(--p-text-color);
  display: inline-block;
  width: 23px;
  font-size: 12px;
}
.button {
  width: 18px !important;
  height: 18px !important;
  padding: 0;
}
</style>
