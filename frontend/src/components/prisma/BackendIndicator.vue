<script setup lang="ts">
import { ref } from 'vue'
import { LuiButton, LuiInput, LuiPopover } from '@luml/lui'
import { api } from '@/lib/api'

const emit = defineEmits<{ changed: [] }>()

const open = ref(false)
const url = ref(api.dataAgent.getBackendUrl())

function displayHost(): string {
  try {
    return new URL(url.value).host
  } catch {
    return url.value
  }
}

function save() {
  api.dataAgent.setBackendUrl(url.value)
  open.value = false
  emit('changed')
}
</script>

<template>
  <LuiPopover v-model:open="open" @show="url = api.dataAgent.getBackendUrl()">
    <template #trigger>
      <button class="indicator">
        <span class="dot" />
        <span class="host">{{ displayHost() }}</span>
      </button>
    </template>
    <div class="popover-content">
      <label class="popover-label" for="backend-url">Backend URL</label>
      <LuiInput
        v-model="url"
        id="backend-url"
        placeholder="http://localhost:8420"
        class="popover-input"
        @keydown.enter="save"
      />
      <LuiButton size="small" @click="save">Save</LuiButton>
    </div>
  </LuiPopover>
</template>

<style scoped>
.indicator {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: none;
  border: 1px solid var(--p-content-border-color);
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
  font-size: 0.75rem;
  color: var(--p-text-muted-color);
  transition: border-color 0.15s;
}

.indicator:hover {
  border-color: var(--p-primary-color);
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--p-green-500);
  flex-shrink: 0;
}

.host {
  white-space: nowrap;
}

.popover-content {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 260px;
}

.popover-label {
  font-size: 0.8rem;
  font-weight: 500;
}

.popover-input {
  width: 100%;
}
</style>
