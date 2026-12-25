<template>
  <button
    class="item"
    type="button"
    :aria-label="`Set up ${provider.name}`"
    :aria-describedby="`status-${provider.id}`"
    :disabled="provider.disabled"
    @click="promptFusionService.openProviderSettings(provider.id)"
  >
    <img :src="provider.image" alt="" width="24" height="24" />
    <span class="title">{{ provider.name }}</span>
    <span :id="`status-${provider.id}`" class="status">
      <template v-if="provider.disabled">Unavailable</template>
      <template v-else-if="provider.status === ProviderStatus.connected">
        <CircleCheck :size="15" class="check" />
        Configured
      </template>
      <template v-else>Set up</template>
    </span>
    <ChevronRight :size="16" />
  </button>
</template>

<script setup lang="ts">
import { ChevronRight, CircleCheck } from '@lucide/vue'
import { ProviderStatus, type BaseProviderInfo } from '@/lib/promt-fusion/prompt-fusion.interfaces'
import { promptFusionService } from '@/lib/promt-fusion/PromptFusionService'

defineProps<{ provider: BaseProviderInfo }>()
</script>

<style scoped>
.item {
  padding: 16px;
  display: flex;
  align-items: center;
  gap: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  color: var(--p-text-muted-color);
  background: var(--p-card-background);
  cursor: pointer;
}
.item:enabled:hover {
  background: var(--p-content-hover-background);
}
.item:focus-visible {
  outline: 2px solid var(--p-primary-400);
  outline-offset: 2px;
}
.item:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.title {
  color: var(--p-text-color);
  font-size: 15px;
  font-weight: 600;
}
.status {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.check {
  color: var(--p-badge-success-background);
}
</style>
