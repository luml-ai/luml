<template>
  <div class="org-popover-wrapper">
    <LuiPopover
      v-model:open="open"
      append-to="self"
      :arrow="false"
      align="end"
      style="width: min(330px, calc(100vw - 32px))"
      aria-label="Switch to Organization"
    >
      <template #trigger>
        <LuiButton variant="text" class="menu-link">
          <Users :size="14" class="icon"></Users>
          <span class="label">{{ organizationStore.currentOrganization?.name }}</span>
          <ChevronDown :size="20" class="icon" />
        </LuiButton>
      </template>
      <div class="popover-content">
        <header class="header">
          <LuiAvatar size="large" :label="currentOrganizationAvatarLabel" />
          <div class="header-content">
            <div class="name">{{ organizationStore.currentOrganization?.name }}</div>
            <div class="members-row">
              <div class="members">
                {{ organizationStore.currentOrganization?.members_count }} member
              </div>
              <div class="id-row" v-if="organizationStore.currentOrganization?.id">
                <UiId :id="organizationStore.currentOrganization.id" class="id-value"></UiId>
              </div>
            </div>
          </div>
        </header>
        <div class="popover-label">Switch to Organization</div>
        <div class="list-scroll">
          <div
            v-for="organization in organizationStore.availableOrganizations"
            :key="organization.id"
            class="organization"
            :class="{ active: organization.id === organizationStore.currentOrganization?.id }"
          >
            <button class="menu-item" @click="onOrganizationClick(organization.id)">
              {{ organization.name }}
            </button>
            <OrganizationLeavePopover
              v-if="organization.permissions?.organization?.includes(PermissionEnum.leave)"
              :organizationId="organization.id"
            />
          </div>
        </div>
        <footer class="footer">
          <LuiButton severity="secondary" @click="onCreateClick">
            <Plus :size="14" />
            <span>Create new</span>
          </LuiButton>
          <RouterLink
            v-if="organizationStore.currentOrganization"
            custom
            v-slot="{ href, navigate }"
            :to="{
              name: 'organization-members',
              params: { id: organizationStore.currentOrganization.id },
            }"
          >
            <LuiButton
              variant="outlined"
              severity="secondary"
              :disabled="isSettingsDisabled"
              :href="isSettingsDisabled ? undefined : href"
              @click="
                (event: MouseEvent) => {
                  open = false
                  navigate(event)
                }
              "
            >
              <Bolt :size="14" />
              <span>Settings</span>
            </LuiButton>
          </RouterLink>
        </footer>
      </div>
    </LuiPopover>
    <LuiDialog v-model:visible="isCreateMode" modal :draggable="false" style="max-width: 500px">
      <template #header>
        <span class="creator-title">Create a new Organization</span>
      </template>
      <div>
        <p class="creator-text">
          Use organizations to manage people, permissions, and multiple orbits in one place.
        </p>
        <OrganizationCreator @close="isCreateMode = false"></OrganizationCreator>
      </div>
    </LuiDialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Users, ChevronDown, Plus, Bolt } from '@lucide/vue'
import { LuiButton, LuiPopover, LuiAvatar, LuiDialog, useToast } from '@luml/lui'
import { getErrorMessage } from '@/helpers/helpers'
import { simpleErrorToast } from '@/constants/toasts'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationCreator from './OrganizationCreator.vue'
import OrganizationLeavePopover from './OrganizationLeavePopover.vue'
import UiId from '../ui/UiId.vue'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useOrganizationSwitch } from '@/hooks/useOrganizationSwitch'

const toast = useToast()
const { switchOrganization } = useOrganizationSwitch()

const organizationStore = useOrganizationStore()

const open = ref(false)
const isCreateMode = ref(false)
const isSettingsDisabled = computed(
  () =>
    !organizationStore.currentOrganization?.permissions?.agent?.includes(PermissionEnum.list) &&
    !organizationStore.currentOrganization?.permissions?.organization?.includes(
      PermissionEnum.read,
    ),
)
const currentOrganizationAvatarLabel = computed(() =>
  organizationStore.currentOrganization?.name.charAt(0).toUpperCase(),
)

function onCreateClick() {
  open.value = false
  isCreateMode.value = true
}

async function onOrganizationClick(organizationId: string) {
  try {
    await switchOrganization(organizationId)
    open.value = false
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to switch organization')))
  }
}
</script>

<style scoped>
.org-popover-wrapper {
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
  width: calc(100% - 50px);
}
.avatar {
  border-radius: 6px;
  flex: 0 0 auto;
  overflow: hidden;
}
.name {
  margin-bottom: 4px;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
}
.members-row {
  display: flex;
}
.members {
  font-weight: 300;
  color: var(--p-text-muted-color);
  font-size: 14px;
}
.id-row {
  margin-left: auto;
  color: var(--p-text-muted-color);
}

.popover-label {
  padding: 8px 12px;
  color: var(--p-menu-submenu-label-color);
  font-size: 14px;
  font-weight: var(--p-menu-submenu-label-font-weight);
}

.organization {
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

.footer {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
  padding-top: 16px;
  border-top: 1px solid var(--p-divider-border-color);
  margin-top: 16px;
}

.creator-title {
  font-weight: 600;
  font-size: 20px;
  text-transform: uppercase;
}

.creator-text {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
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
