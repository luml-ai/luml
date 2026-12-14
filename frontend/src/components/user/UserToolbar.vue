<template>
  <div class="wrapper">
    <div class="user-buttons">
      <UserInvitations></UserInvitations>
      <LuiPopover v-model:open="isDialogVisible" align="end" :arrow="false" aria-label="User menu">
        <template #trigger
          ><LuiButton severity="help" class="user-open-button">
            <LuiAvatar
              :label="getUserAvatar ? undefined : mainButtonLabel[0]"
              :image="getUserAvatar"
              shape="circle"
            ></LuiAvatar>
            <span>{{ mainButtonLabel }}</span>
            <chevron-down :size="14" /> </LuiButton
        ></template>
        <div class="content">
          <header class="header">
            <LuiAvatar
              :label="getUserAvatar ? undefined : getUserFullName?.[0] || getUserEmail?.[0]"
              :image="getUserAvatar"
              shape="circle"
              size="large"
            ></LuiAvatar>
            <div class="user-info">
              <div class="user-name">{{ getUserFullName }}</div>
              <div class="user-email">{{ getUserEmail }}</div>
            </div>
          </header>
          <nav class="buttons">
            <template v-for="item in menuItems" :key="item.label">
              <a
                v-if="item.link"
                :href="item.link.href"
                :target="item.link.target"
                class="menu-item"
                >{{ item.label }}</a
              >
              <button v-else type="button" class="menu-item" @click="item.action">
                {{ item.label }}
              </button>
            </template>
          </nav>
          <footer class="footer">
            <button type="button" class="logout-button" @click="onButtonLogoutClick">
              Log out
            </button>
          </footer>
        </div>
      </LuiPopover>
    </div>
  </div>
  <LuiDialog v-model:visible="isSettingsPopupVisible" modal :style="{ width: '37rem' }">
    <template #header>
      <span style="font-weight: 600; font-size: 20px">ACCOUNT SETTINGS</span>
    </template>
    <user-settings
      @show-change-password="onShowChangePassword"
      @show-change-email="onShowChangeEmail"
      @close="isSettingsPopupVisible = !isSettingsPopupVisible"
    />
  </LuiDialog>
  <LuiDialog v-model:visible="isChangePasswordPopupVisible" modal :style="{ width: '37rem' }">
    <template #header>
      <span style="font-weight: 600; font-size: 20px">CHANGE PASSWORD</span>
    </template>
    <user-change-password @success="onChangePasswordSuccess" />
  </LuiDialog>
  <LuiDialog
    v-model:visible="isChangeEmailPopupVisible"
    modal
    header="Change email"
    :style="{ width: '37rem' }"
  >
    <UserChangeEmail />
  </LuiDialog>
  <ApiKeyModal v-model:show="isApiKeyVisible" />
</template>

<script setup lang="ts">
import { useUserStore } from '@/stores/user'
import { storeToRefs } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import UserSettings from './UserSettings.vue'
import UserChangePassword from './UserChangePassword.vue'
import UserChangeEmail from './UserChangeEmail.vue'
import { ChevronDown } from '@lucide/vue'
import { useAuthStore } from '@/stores/auth'
import { LuiAvatar, LuiButton, LuiDialog, LuiPopover, useToast } from '@luml/lui'
import { passwordChangedSuccessToast } from '@/constants/toasts'
import UserInvitations from './UserInvitations.vue'
import ApiKeyModal from './ApiKeyModal.vue'

const userStore = useUserStore()
const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const toast = useToast()

const showChangePasswordSuccess = () => {
  toast.add(passwordChangedSuccessToast)
}

const { getUserEmail, getUserFullName, getUserAvatar } = storeToRefs(userStore)

const mainButtonLabel = computed(() => getUserFullName.value || 'Account')

const isDialogVisible = ref(false)
const isApiKeyVisible = ref(route.name === 'api-key')
const menuItems = ref([
  {
    label: 'Account',
    action: () => {
      isDialogVisible.value = false
      isSettingsPopupVisible.value = true
    },
  },
  {
    label: 'Feedback',
    link: {
      target: '_blank',
      href: 'https://discord.com/invite/qVPPstSv9R',
    },
  },
  {
    label: 'Community',
    link: {
      target: '_blank',
      href: 'https://discord.com/invite/qVPPstSv9R',
    },
  },
  {
    label: 'API key',
    action: () => {
      isDialogVisible.value = false
      isApiKeyVisible.value = true
    },
  },
])

watch(
  () => route.name,
  (name) => {
    if (name === 'api-key') {
      isApiKeyVisible.value = true
    }
  },
)

watch(isApiKeyVisible, (isVisible) => {
  if (!isVisible && route.name === 'api-key') {
    router.replace({ name: 'home' })
  }
})

const isSettingsPopupVisible = ref(false)
const isChangePasswordPopupVisible = ref(false)
const isChangeEmailPopupVisible = ref(false)

const onButtonLogoutClick = async () => {
  await authStore.logout()
}

const onShowChangeEmail = () => {
  isSettingsPopupVisible.value = false
  isChangeEmailPopupVisible.value = true
}

const onShowChangePassword = () => {
  isSettingsPopupVisible.value = false
  isChangePasswordPopupVisible.value = true
}

const onChangePasswordSuccess = () => {
  isSettingsPopupVisible.value = true
  isChangePasswordPopupVisible.value = false

  setTimeout(() => {
    showChangePasswordSuccess()
  }, 100)
}
</script>

<style scoped>
.wrapper {
  --menu-item-color: #334155;
}

.user-buttons {
  display: flex;
  align-items: center;
  gap: 16px;
}

.user-open-button {
  font-size: 0.875rem;
  font-weight: 500;
  padding: 7px 8px;
  display: flex;
  color: var(--p-text-color);
}

@media (any-hover: hover) {
  .user-open-button:not(:disabled):hover {
    color: var(--p-text-color);
  }
}

.content {
  padding: 24px 16px;
  display: flex;
  flex-direction: column;
  gap: 24px;
  width: 260px;
  max-width: calc(100vw - 40px);
  overflow-wrap: anywhere;
}

.header {
  width: 100%;
  display: flex;
  gap: 12px;
  align-items: center;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--p-divider-border-color);
}

.user-info-avatar {
  width: 42px;
  height: 42px;
}
.user-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.user-email {
  color: var(--p-text-muted-color);
  font-size: 14px;
}

.buttons {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.menu-item {
  padding: 7px;
  text-align: left;
  display: block;
  color: inherit;
  text-decoration: none;
  cursor: pointer;
}

.menu-item:hover {
  background: var(--p-menu-item-focus-background);
}

.appearance {
  display: flex;
  justify-content: space-between;
  padding: 7px;
  gap: 5px;
  align-items: center;
}

.footer {
  width: 100%;
  padding-top: 24px;
  border-top: 1px solid var(--p-divider-border-color);
}

.logout-button {
  padding: 4px;
  color: var(--p-orange-600);
  cursor: pointer;
}
</style>
