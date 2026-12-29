<template>
  <div class="shell">
    <header id="header">
      <img class="logo" src="@/assets/img/Logo_Full_light_mode.svg" alt="LUML" />
      <div class="context">
        <Users :size="14" /> {{ orgStore.currentOrganization?.name }} <ChevronDown :size="16" />
        <span>/</span>
        <Orbit :size="14" /> {{ orbitStore.currentOrbit?.name ?? 'Orbit' }}
        <ChevronDown :size="16" />
      </div>
      <div class="account">
        <LuiButton severity="help" rounded aria-label="Invitations" @click="panel = 'Invitations'">
          <template #icon><Bell :size="12" /></template>
        </LuiButton>
        <LuiButton severity="help" class="account-button" @click="panel = 'Account'">
          <LuiAvatar label="A" shape="circle" /> Account <ChevronDown :size="14" />
        </LuiButton>
      </div>
      <LuiDialog :visible="!!panel" :header="panel" @update:visible="panel = undefined">
        <template v-if="panel === 'Account'">
          <p>{{ owner.full_name }}</p>
          <p>{{ owner.email }}</p>
        </template>
        <p v-else>No pending invitations.</p>
      </LuiDialog>
    </header>
    <LayoutSidebar class="sidebar" />
    <main>
      <slot />
    </main>
    <LayoutFooter class="footer" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { LuiAvatar, LuiButton, LuiDialog } from '@luml/lui'
import { Bell, ChevronDown, Orbit, Users } from '@lucide/vue'
import LayoutFooter from '@/components/layout/LayoutFooter.vue'
import LayoutSidebar from '@/components/layout/LayoutSidebar.vue'
import type { Member } from '@/lib/api/api.interfaces'
import { useOrganizationStore } from '@/stores/organization'
import { useOrbitsStore } from '@/stores/orbits'

defineProps<{ owner: Member['user'] }>()
const orgStore = useOrganizationStore()
const orbitStore = useOrbitsStore()
const panel = ref<'Account' | 'Invitations'>()
</script>

<style scoped>
.shell {
  display: grid;
  grid-template: 64px 1fr auto / auto minmax(0, 1fr);
  min-height: 100svh;
}
header {
  grid-area: 1 / 1 / 2 / 3;
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  gap: 48px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--p-divider-border-color);
  background: var(--p-content-hover-background);
}
.logo {
  height: 36px;
}
[data-theme='dark'] .logo {
  content: url('@/assets/img/Logo_Full_dark_mode.svg');
}
.context,
.account {
  display: flex;
  align-items: center;
  gap: 10px;
}
.account {
  margin-left: auto;
  gap: 16px;
}
.account .lui-button {
  color: var(--p-text-color);
}
.account-button {
  padding: 7px 8px;
}
.sidebar {
  grid-area: 1 / 1 / 4 / 2;
  position: sticky;
  top: 0;
  height: 100svh;
}
main {
  grid-area: 2 / 2;
  padding: 0 100px 44px;
}
.footer {
  grid-area: 3 / 2;
  position: sticky;
  bottom: 0;
}
@media (max-width: 768px) {
  .context,
  .sidebar {
    display: none;
  }
  main {
    padding-inline: 15px;
  }
}
</style>
