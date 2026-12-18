<template>
  <div v-if="organizationStore.organizationDetails" class="limits">
    <div class="limits-header">
      <div>
        <h3 class="limits-title">Monitor usage limits</h3>
        <p class="limits-text">Limits are based on the current plan.</p>
      </div>
      <ExtensionOutlet
        name="organization-limits-actions"
        :organization-id="organizationStore.organizationDetails.id"
      ></ExtensionOutlet>
    </div>
    <div class="items">
      <div class="item">
        <UiCircleProgress
          :progress="rings.members.progress"
          :main-color="rings.members.color"
          class="progress"
        ></UiCircleProgress>
        <div class="item-content">
          <div class="item-values">
            {{ occupiedMemberSlots }}/{{
              formatLimit(organizationStore.organizationDetails.members_limit)
            }}
          </div>
          <div class="item-label">users limit per organization</div>
          <div v-if="organizationStore.organizationDetails.invites.length" class="item-label">
            Includes {{ organizationStore.organizationDetails.invites.length }} pending
            {{ organizationStore.organizationDetails.invites.length === 1 ? 'invite' : 'invites' }}
          </div>
        </div>
      </div>
      <div class="item">
        <UiCircleProgress
          :progress="rings.orbits.progress"
          :main-color="rings.orbits.color"
          class="progress"
        ></UiCircleProgress>
        <div class="item-content">
          <div class="item-values">
            {{ organizationStore.organizationDetails.total_orbits }}/{{
              formatLimit(organizationStore.organizationDetails.orbits_limit)
            }}
          </div>
          <div class="item-label">orbits limit per organization</div>
        </div>
      </div>
      <div class="item">
        <UiCircleProgress
          :progress="rings.satellites.progress"
          :main-color="rings.satellites.color"
          class="progress"
        />
        <div class="item-content">
          <div class="item-values">
            {{ organizationStore.organizationDetails.total_satellites }}/{{
              formatLimit(organizationStore.organizationDetails.satellites_limit)
            }}
          </div>
          <div class="item-label">satellites limit per organization</div>
        </div>
      </div>

      <div class="item">
        <UiCircleProgress
          :progress="rings.artifacts.progress"
          :main-color="rings.artifacts.color"
          class="progress"
        />
        <div class="item-content">
          <div class="item-values">
            {{ organizationStore.organizationDetails.total_artifacts }}/{{
              formatLimit(organizationStore.organizationDetails.artifacts_limit)
            }}
          </div>
          <div class="item-label">artifacts limit per organization</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useOrganizationStore } from '@/stores/organization'
import { computed } from 'vue'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'
import { formatLimit } from '@/helpers/limits'
import { usageRing } from '@/helpers/usage'
import UiCircleProgress from '../ui/UiCircleProgress.vue'

const organizationStore = useOrganizationStore()
const occupiedMemberSlots = computed(() => {
  const details = organizationStore.organizationDetails
  return details ? details.members.length + details.invites.length : 0
})
const rings = computed(() => {
  const details = organizationStore.organizationDetails
  return {
    members: usageRing(occupiedMemberSlots.value, details?.members_limit ?? 0),
    orbits: usageRing(details?.total_orbits || 0, details?.orbits_limit ?? 0),
    satellites: usageRing(details?.total_satellites || 0, details?.satellites_limit ?? 0),
    artifacts: usageRing(details?.total_artifacts || 0, details?.artifacts_limit ?? 0),
  }
})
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
