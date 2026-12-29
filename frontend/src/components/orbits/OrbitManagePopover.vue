<template>
  <div class="orbit-popover-wrapper">
    <LuiPopover
      v-model:open="open"
      append-to="self"
      :arrow="false"
      align="start"
      style="width: min(330px, calc(100vw - 32px))"
      aria-label="Switch to Orbit"
    >
      <template #trigger>
        <LuiButton variant="text" class="menu-link">
          <Orbit :size="14" class="icon" />
          <span class="label">{{ orbitsStore.currentOrbit?.name ?? 'Orbit' }}</span>
          <ChevronDown :size="20" class="icon" />
        </LuiButton>
      </template>
      <div class="popover-content">
        <header v-if="orbitsStore.currentOrbit" class="header">
          <div class="header-content">
            <div class="name">{{ orbitsStore.currentOrbit.name }}</div>
            <div class="meta-row">
              <div class="collections-count">
                {{ orbitsStore.currentOrbitDetails?.total_collections ?? 0 }}
                {{
                  orbitsStore.currentOrbitDetails?.total_collections === 1
                    ? 'collection'
                    : 'collections'
                }}
              </div>
              <div v-if="orbitsStore.currentOrbit.id" class="id-row">
                <UiId :id="orbitsStore.currentOrbit.id" class="id-value" />
              </div>
            </div>
          </div>
        </header>
        <div v-if="orbitsStore.orbitsList.length" class="popover-label">Switch to Orbit</div>
        <div v-if="orbitsStore.orbitsList.length" class="list-scroll">
          <div
            v-for="orbit in orbitsStore.orbitsList"
            :key="orbit.id"
            class="orbit-item"
            :class="{ active: orbit.id === orbitsStore.currentOrbit?.id }"
          >
            <button class="menu-item" @click="onOrbitClick(orbit.id)">
              {{ orbit.name }}
            </button>
            <LuiButton
              v-if="
                orbit.id === orbitsStore.currentOrbit?.id &&
                orbitsStore.currentOrbitDetails?.permissions?.orbit?.includes(PermissionEnum.update)
              "
              variant="text"
              severity="secondary"
              size="small"
              class="settings"
              aria-label="Orbit settings"
              @click.stop="onSettingsClick"
            >
              <template #icon>
                <Bolt :size="14" />
              </template>
            </LuiButton>
          </div>
        </div>
        <div v-else class="empty">
          <p class="empty-text-header">Add new Orbit</p>
          <p class="empty-text">Start by creating an Orbit to organize your team's work</p>
        </div>
        <footer class="footer">
          <LuiButton
            v-if="canManageMembers"
            severity="secondary"
            class="create-button"
            @click="openMembers"
          >
            <UserCog :size="14" />
            <span>Manage Orbit Members</span>
          </LuiButton>
          <LuiButton
            v-if="createAvailable"
            severity="secondary"
            :disabled="isOrbitLimitReached || !!organizationStore.readOnlyReason"
            v-tooltip.top="
              organizationStore.readOnlyReason ??
              (isOrbitLimitReached ? 'Orbit limit reached for this organization' : null)
            "
            @click="onCreateClick"
            class="create-button"
          >
            <Plus :size="14" />
            <span>New orbit</span>
          </LuiButton>
        </footer>
      </div>
    </LuiPopover>
    <OrbitCreator
      v-if="organizationStore.currentOrganization"
      v-model:visible="isCreateMode"
      :organization-id="organizationStore.currentOrganization.id"
    />
    <OrganizationOrbitSettings
      v-if="managingMembers && canManageMembers && orbitsStore.currentOrbit"
      :key="orbitsStore.currentOrbit.id"
      v-model:visible="managingMembers"
      :orbit-id="orbitsStore.currentOrbit.id"
    />
    <OrbitEditor
      v-if="orbitsStore.currentOrbitDetails"
      v-model:visible="isSettingsMode"
      :orbit="orbitsStore.currentOrbitDetails"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Orbit, ChevronDown, Plus, Bolt, UserCog } from '@lucide/vue'
import { LuiButton, LuiPopover } from '@luml/lui'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import OrbitCreator from './creator/OrbitCreator.vue'
import OrganizationOrbitSettings from '@/components/organizations/OrganizationOrbitSettings.vue'
import UiId from '@/components/ui/UiId.vue'
import OrbitEditor from './editor/OrbitEditor.vue'
import { useRouter, useRoute } from 'vue-router'
import { ROUTE_TO_TAB, TAB_TO_ROUTE } from '@/constants/orbit-navigation'

const router = useRouter()
const route = useRoute()

const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const isSettingsMode = ref(false)
const open = ref(false)
const managingMembers = ref(false)
const canManageMembers = computed(() =>
  orbitsStore.currentOrbitDetails?.permissions?.orbit_user?.includes(PermissionEnum.create),
)
function openMembers(): void {
  open.value = false
  managingMembers.value = true
}
const isCreateMode = ref(false)

const isOrbitLimitReached = computed(() => {
  const details = organizationStore.organizationDetails
  if (!details) return true
  return details.total_orbits >= details.orbits_limit
})

const createAvailable = computed(
  () =>
    organizationStore.currentOrganization?.permissions?.orbit?.includes(PermissionEnum.create) ??
    false,
)

async function onOrbitClick(orbitId: string) {
  const orgId = organizationStore.currentOrganization?.id
  if (!orgId) return

  const currentName = route.name as string
  const isOnOrbitRoute = !!route.params.organizationId && !!route.params.id

  if (isOnOrbitRoute) {
    const tab = ROUTE_TO_TAB[currentName] ?? 'registry'
    const targetRoute = TAB_TO_ROUTE[tab] ?? 'orbit-collections'

    await router.push({
      name: targetRoute,
      params: { organizationId: orgId, id: orbitId },
    })
  } else {
    orbitsStore.setCurrentOrbitId(orbitId, orgId)
  }

  open.value = false
}

function onSettingsClick() {
  open.value = false
  isSettingsMode.value = true
}

function onCreateClick() {
  open.value = false
  isCreateMode.value = true
}
</script>

<style scoped>
.orbit-popover-wrapper {
  position: relative;
}

.menu-link {
  display: flex;
  width: 180px;
  padding: 8px 12px;
  align-items: center;
  gap: var(--menubar-item-gap, 7px);
  color: var(--p-menu-item-color);
  font-weight: 500;
  height: 32px;
  white-space: nowrap;
  font-size: 14px;
  justify-content: flex-start;
  transition:
    color 0.3s,
    background-color 0.3s;
}

.label {
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: left;
  max-width: 150px;
}

.icon {
  flex: 0 0 auto;
}

.popover-content {
  padding: 14px 6px;
}

.header {
  padding-bottom: 8px;
  border-bottom: 1px solid var(--p-divider-border-color);
  display: flex;
  gap: 12px;
  margin-bottom: 16px;
  width: 100%;
}

.header-content {
  width: 100%;
}

.name {
  margin-bottom: 4px;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
}

.meta-row {
  display: flex;
  align-items: center;
}

.collections-count {
  font-weight: 300;
  color: var(--p-text-muted-color);
  font-size: 14px;
}

.id-row {
  margin-left: auto;
  font-size: 12px;
  color: var(--p-text-muted-color);
}

.popover-label {
  padding: 8px 12px;
  color: var(--p-menu-submenu-label-color);
  font-size: 14px;
  font-weight: var(--p-menu-submenu-label-font-weight);
}

.orbit-item {
  display: flex;
  gap: 4px;
}

.menu-item {
  flex: 1 1 auto;
  text-align: left;
  padding: 8px 12px;
  cursor: pointer;
  font-size: 16px;
  color: var(--p-menu-item-color);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition:
    color 0.3s,
    background-color 0.3s;
  border-radius: 4px;
}

.menu-item:hover {
  color: var(--p-menu-item-focus-color);
}

.active .menu-item {
  background-color: var(--p-menu-item-focus-background);
  color: var(--p-menu-item-focus-color);
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 16px 12px;
  color: var(--p-text-muted-color);
}

.empty-text-header {
  overflow: hidden;
  color: var(--p-text-color);
  text-overflow: ellipsis;
  font-size: 16px;
}

.empty-text {
  color: var(--p-text-muted-color);
  text-align: center;
  font-size: 12px;
  font-weight: 400;
  line-height: normal;
}

.footer {
  display: grid;
  gap: 8px;
  padding-top: 16px;
  border-top: 1px solid var(--p-divider-border-color);
  margin-top: 16px;
}

.create-button {
  width: 100%;
}

.settings {
  flex-shrink: 0;
  min-width: 32px;
}
.list-scroll {
  max-height: 200px;
  overflow-y: auto;
}

@media (max-width: 768px) {
  .menu-link {
    width: 100%;
  }
}
</style>
