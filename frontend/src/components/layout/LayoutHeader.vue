<template>
  <header id="header" class="header">
    <router-link :to="{ name: 'home' }" class="logo">
      <img src="@/assets/img/Logo_Full_light_mode.svg" alt="LUML" class="logo-img logo-light" />
      <img src="@/assets/img/Logo_Full_dark_mode.svg" alt="LUML" class="logo-img logo-dark" />
    </router-link>
    <div
      v-if="authStore.isAuth && isTermsAcceptanceKnown"
      class="logo-group"
      :class="{
        'logo-group-mobile': isBurgerOpen,
        'logo-group-locked': route.meta.lockedOrganization,
      }"
    >
      <template v-if="route.meta.lockedOrganization">
        <div
          v-if="organizationStore.currentOrganization"
          class="locked-organization"
          :title="organizationStore.currentOrganization.name"
        >
          <Users :size="14" class="locked-organization-icon" />
          <span class="locked-organization-name">
            {{ organizationStore.currentOrganization.name }}
          </span>
        </div>
      </template>
      <template v-else>
        <OrganizationManagePopover />
        <span class="separator">/</span>
        <OrbitManagePopover />
      </template>
    </div>

    <div v-if="isActivesVisible" class="actives">
      <user-toolbar v-if="authStore.isAuth" />
      <div v-else class="buttons">
        <d-button
          label="Log in"
          severity="contrast"
          variant="text"
          @click="$router.push({ name: 'sign-in', query: { redirect: $route.fullPath } })"
        />
        <d-button
          class="sign-up-button"
          label="Sign up"
          severity="primary"
          variant="text"
          @click="$router.push({ name: 'sign-up', query: { redirect: $route.fullPath } })"
        />
      </div>
      <d-button
        class="burger-button"
        variant="text"
        severity="contrast"
        @click="$emit('burgerClick')"
      >
        <template #icon>
          <transition>
            <X v-if="isBurgerOpen" :size="24" />
            <Menu v-else :size="24" />
          </transition>
        </template>
      </d-button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useToast } from 'primevue'
import { api } from '@/lib/api'
import { useOrganizationStore } from '@/stores/organization'
import { simpleSuccessToast } from '@/lib/primevue/data/toasts'
import UserToolbar from '../user/UserToolbar.vue'
import { useAuthStore } from '@/stores/auth'
import { useUserStore } from '@/stores/user'
import { useTermsStore } from '@/stores/terms'
import { X, Menu, Users } from '@lucide/vue'
import OrganizationManagePopover from '../organizations/OrganizationManagePopover.vue'
import OrbitManagePopover from '../orbits/OrbitManagePopover.vue'

defineProps({
  isActivesVisible: {
    type: Boolean,
    default: true,
  },
  isBurgerOpen: {
    type: Boolean,
  },
})

type Emits = {
  (e: 'burgerClick'): void
}
defineEmits<Emits>()

const route = useRoute()
const authStore = useAuthStore()
const organizationStore = useOrganizationStore()
const userStore = useUserStore()
const termsStore = useTermsStore()
const toast = useToast()

const isTermsAcceptanceKnown = computed(
  () => userStore.isUserLoaded || (termsStore.status === 'loaded' && !termsStore.terms),
)

watch(
  () => organizationStore.currentOrganization?.id,
  async (id) => {
    if (!id) return
    const userId = userStore.getUserId
    try {
      const notices = await api.readOwnershipTransferNotices(id)
      if (!authStore.isAuth || userStore.getUserId !== userId) return
      for (const notice of notices) {
        toast.add(
          simpleSuccessToast(
            notice.status === 'accepted'
              ? `Ownership of ${notice.organization_name} was transferred to ${notice.recipient_email}`
              : `${notice.recipient_email} declined the ownership transfer`,
          ),
        )
      }
      if (notices.some((notice) => notice.status === 'accepted')) {
        await organizationStore.getAvailableOrganizations()
      }
      if (notices.length && organizationStore.currentOrganization?.id === id) {
        await organizationStore.getOrganizationDetails(id)
      }
    } catch {
      // retry when the organization is opened again
    }
  },
  { immediate: true },
)
</script>

<style scoped>
.header {
  padding: 10px 16px;
  min-height: 64px;
  display: flex;
  align-items: center;
  gap: 40px;
  border-bottom: 1px solid var(--p-divider-border-color);
  background-color: var(--p-content-hover-background);
  flex-wrap: wrap;
}
.p-overflow-hidden .header {
  padding-right: calc(var(--p-scrollbar-width) + 16px);
}
.logo {
  height: 36px;
}
.logo-img {
  max-width: 202px;
  height: 36px;
}
.logo-group {
  display: flex;
  align-items: center;
}
.locked-organization {
  display: flex;
  align-items: center;
  gap: var(--menubar-item-gap, 7px);
  max-width: 240px;
  height: 32px;
  padding: 8px 12px;
  color: var(--p-menu-item-color);
  font-size: 14px;
  font-weight: 500;
  white-space: nowrap;
}
.locked-organization-icon {
  flex: 0 0 auto;
}
.locked-organization-name {
  overflow: hidden;
  text-overflow: ellipsis;
}
.separator {
  color: var(--p-text-muted-color);
  font-size: 16px;
  padding: 0 2px;
  user-select: none;
}
.actives {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
}
.buttons {
  display: flex;
  gap: 11px;
  align-items: center;
}
.v-enter-active,
.v-leave-active {
  transition: width 0.5s ease;
}

.v-enter-from,
.v-leave-to {
  width: 0;
}

.logo-dark {
  display: none;
}

.burger-button {
  display: none;
}

@media (max-width: 992px) {
  .logo-group {
    order: 3;
    width: 100%;
    padding-top: 8px;
    border-top: 1px solid var(--p-divider-border-color);
    margin-top: 8px;
    justify-content: center;
  }
}

@media (max-width: 768px) {
  .burger-button {
    display: flex;
  }

  .sign-up-button {
    display: none;
  }

  .header {
    row-gap: 0;
  }

  .logo-group {
    display: none;
  }

  .logo-group.logo-group-locked {
    display: flex;
  }

  .logo-group-mobile {
    margin: 8px -16px 0;
    padding: 16px 16px 0;
    width: calc(100% + 32px);
    display: grid;
    grid-template-columns: 1fr auto 1fr;
  }
}

[data-theme='dark'] .logo-light {
  display: none;
}

[data-theme='dark'] .logo-dark {
  display: block;
}
</style>
