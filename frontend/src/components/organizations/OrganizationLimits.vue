<template>
  <div class="limits">
    <div class="limits-header">
      <div>
        <h3 class="limits-title">Monitor usage limits</h3>
        <p class="limits-text">Limits are based on the current plan.</p>
      </div>
      <ExtensionOutlet
        v-if="organizationStore.organizationDetails"
        name="organization-limits-actions"
        :organization-id="organizationStore.organizationDetails.id"
      ></ExtensionOutlet>
    </div>
    <div class="items">
      <div v-for="row in rows" :key="row.name" class="item">
        <UiCircleProgress
          :progress="
            row.limit ? Math.min(100, ((row.used ?? 0) / row.limit) * 100) : row.used ? 100 : 0
          "
          class="progress"
        />
        <div class="item-content">
          <div class="item-values">{{ row.used ?? '–' }}/{{ formatLimit(row.limit) }}</div>
          <div class="item-label">{{ row.label }}</div>
          <div v-if="row.name === 'members' && pendingInvites" class="item-label">
            Includes {{ pendingInvites }} pending {{ pendingInvites === 1 ? 'invite' : 'invites' }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { OrganizationLimitUsage } from '@/lib/api/api.interfaces'
import { useOrganizationStore } from '@/stores/organization'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'
import { formatLimit } from '@/helpers/limits'
import UiCircleProgress from '../ui/UiCircleProgress.vue'

defineProps<{ rows: OrganizationLimitUsage[]; pendingInvites?: number }>()

const organizationStore = useOrganizationStore()
</script>

<style scoped>
.limits {
  padding: 16px 24px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-card-background);
  box-shadow: var(--card-shadow);
}
.limits-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.limits-title {
  font-size: 20px;
  font-weight: 500;
  margin-bottom: 8px;
}
.limits-text {
  font-size: 14px;
  color: var(--p-text-muted-color);
  margin-bottom: 20px;
}
.items {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 24px;
}
.item {
  display: flex;
  gap: 12px;
  align-items: center;
}
.item-content {
  font-size: 12px;
}
.item-values {
  margin-bottom: 2px;
}
.item-label {
  color: var(--p-text-muted-color);
}
.progress {
  flex: 0 0 auto;
}
@media (max-width: 1100px) {
  .items {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 768px) {
  .items {
    grid-template-columns: 1fr;
  }
}
</style>
