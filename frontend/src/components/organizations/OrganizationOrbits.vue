<template>
  <div>
    <div class="toolbar">
      <h3 class="label">
        List of Orbits for current organization ({{
          organizationStore.organizationDetails?.orbits.length || 0
        }})
      </h3>
      <Button
        v-if="createAvailable"
        :disabled="!!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        @click="showCreator = true"
      >
        <Plus :size="14" />
        <span>New Orbit</span>
      </Button>
    </div>
    <div class="users-wrapper">
      <div class="users">
        <div class="users-header">
          <div class="row">
            <div class="cell">Orbit</div>
            <div class="cell">Number of members</div>
            <div class="cell">Created</div>
            <div class="cell"></div>
          </div>
        </div>
        <div v-if="organizationStore.organizationDetails?.orbits.length" class="users-list">
          <div
            v-for="orbit in organizationStore.organizationDetails.orbits"
            :key="orbit.id"
            class="row"
          >
            <div class="cell cell-user" style="overflow: hidden">
              <div>
                <h4 style="overflow: hidden; text-overflow: ellipsis">{{ orbit.name }}</h4>
              </div>
            </div>
            <div class="cell">{{ orbit.total_members }}</div>
            <div class="cell">{{ new Date(orbit.created_at).toLocaleDateString() }}</div>
            <div class="cell actions">
              <Button
                v-if="updateAvailable"
                severity="secondary"
                variant="text"
                aria-label="Orbit settings"
                :loading="loadingOrbitId === orbit.id"
                @click="openEditor(orbit.id)"
              >
                <template #icon>
                  <Bolt :size="14" />
                </template>
              </Button>
              <Button
                severity="secondary"
                :aria-label="`Manage members of ${orbit.name}`"
                @click="managedOrbitId = orbit.id"
              >
                <template #icon><UserCog :size="14" /></template>
              </Button>
            </div>
          </div>
        </div>
        <div v-else>
          All Orbits linked to this organization will be shown in this table once available.
        </div>
      </div>
    </div>
    <OrganizationOrbitSettings
      v-if="managedOrbitId"
      :orbit-id="managedOrbitId"
      visible
      @update:visible="managedOrbitId = null"
    />
    <OrbitCreator
      v-if="organizationStore.currentOrganization"
      v-model:visible="showCreator"
      :organization-id="organizationStore.currentOrganization.id"
    ></OrbitCreator>
    <OrbitEditor v-if="editedOrbit" v-model:visible="editorVisible" :orbit="editedOrbit" />
  </div>
</template>

<script setup lang="ts">
import { useOrganizationStore } from '@/stores/organization'
import { Button, useToast } from 'primevue'
import { Bolt, Plus, UserCog } from '@lucide/vue'
import { PermissionEnum, type OrbitDetails } from '@/lib/api/api.interfaces'
import { computed, ref } from 'vue'
import { useOrbitsStore } from '@/stores/orbits'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import { getRateLimitMessage } from '@/helpers/helpers'
import OrganizationOrbitSettings from './OrganizationOrbitSettings.vue'
import { OrganizationRoleEnum } from './organization.interfaces'
import OrbitCreator from '../orbits/creator/OrbitCreator.vue'
import OrbitEditor from '../orbits/editor/OrbitEditor.vue'

const organizationStore = useOrganizationStore()

const orbitsStore = useOrbitsStore()
const toast = useToast()

const showCreator = ref(false)
const managedOrbitId = ref<string | null>(null)
const editorVisible = ref(false)
const editedOrbit = ref<OrbitDetails | null>(null)
const loadingOrbitId = ref<string | null>(null)

const updateAvailable = computed(() => {
  const role = organizationStore.currentOrganization?.role
  return role === OrganizationRoleEnum.owner || role === OrganizationRoleEnum.admin
})

async function openEditor(orbitId: string) {
  const organizationId = organizationStore.currentOrganization?.id
  if (!organizationId) return
  try {
    loadingOrbitId.value = orbitId
    editedOrbit.value = await orbitsStore.getOrbitDetails(organizationId, orbitId)
    editorVisible.value = true
  } catch (e) {
    toast.add(simpleErrorToast(getRateLimitMessage(e) ?? 'Failed to load orbit details'))
  } finally {
    loadingOrbitId.value = null
  }
}

const createAvailable = computed(() => {
  return !!organizationStore.currentOrganization?.permissions?.orbit?.includes(
    PermissionEnum.create,
  )
})
</script>

<style scoped>
.label {
  font-size: 20px;
  font-weight: 500;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  gap: 50px;
  align-items: center;
  margin-bottom: 12px;
}
.buttons {
  display: flex;
  gap: 12px;
}

.list {
  display: flex;
  gap: 24px;
  align-items: center;
}
.item {
  display: inline-flex;
  gap: 7.5px;
  align-items: center;
}
.item-label {
  font-weight: 500;
}
.users-wrapper {
  overflow-x: auto;
  padding: 16px;
  border-radius: 8px;
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  box-shadow: var(--card-shadow);
}
.users {
  min-width: 650px;
}
.users-header {
  padding: 10px 0;
  font-weight: 500;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--p-divider-border-color);
}
.row {
  display: grid;
  grid-template-columns: 1fr 180px 120px 80px;
  align-items: center;
  gap: 40px;
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: 4px;
}
.cell-user {
  display: flex;
  gap: 8px;
  align-items: center;
}
.email {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.users-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
</style>
