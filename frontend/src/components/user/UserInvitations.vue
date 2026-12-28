<template>
  <div class="user-notification">
    <div v-if="invitationsStore.hasPendingInvitations" class="user-notification__circle"></div>
    <d-button
      rounded
      severity="help"
      class="bell-button"
      aria-label="Invitations"
      @click="visible = true"
    >
      <template #icon>
        <Bell :size="12" />
      </template>
    </d-button>

    <Dialog
      v-model:visible="visible"
      modal
      :draggable="false"
      :style="{ maxWidth: '1000px', width: '100%', padding: '18px' }"
    >
      <template #header>
        <div>
          <h3 class="title">invitation center</h3>
        </div>
      </template>
      <h4 class="sub-title">Organization collaborators have access to specific orbits.</h4>
      <Message v-if="linkExpired" severity="warn" class="expired-notice">
        This invitation has expired. Ask an organization owner or admin to send a new one.
      </Message>
      <InvitationsList />
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Bell } from '@lucide/vue'
import { Dialog, Message } from 'primevue'
import { useRoute, useRouter } from 'vue-router'
import { useInvitationsStore } from '@/stores/invitations'
import InvitationsList from './InvitationsList.vue'

const invitationsStore = useInvitationsStore()
const route = useRoute()
const router = useRouter()

const visible = ref(route.name === 'invitations')

const linkExpired = computed(() => {
  if (route.name !== 'invitations') return false
  const expires = Number([route.query.expires].flat()[0])
  return expires > 0 && expires * 1000 <= Date.now()
})

watch(
  () => route.name,
  (name) => {
    if (name === 'invitations') {
      visible.value = true
    }
  },
)

watch(visible, (isVisible) => {
  if (!isVisible && route.name === 'invitations') {
    router.replace({ name: 'home' })
  }
})
</script>

<style scoped>
.user-notification {
  position: relative;
}
.user-notification__circle {
  position: absolute;
  top: 0;
  right: 0;
  width: 10px;
  height: 10px;
  background-color: var(--p-badge-success-background);
  border-radius: 50%;
  z-index: 2;
}
.title {
  font-weight: 600;
  text-transform: uppercase;
  font-size: 20px;
}
.sub-title {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
}
.expired-notice {
  margin-bottom: 20px;
}
.bell-button :deep(svg) {
  color: var(--p-button-text-contrast-color);
}
</style>
