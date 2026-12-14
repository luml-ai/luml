<template>
  <Toast position="top-right">
    <template #message="slotProps">
      <component :is="getIconComponent(slotProps.message.severity)" class="p-toast-message-icon" />
      <div class="p-toast-message-text">
        <span class="p-toast-summary">{{ slotProps.message.summary }}</span>
        <div
          class="p-toast-detail"
          v-html="sanitizeDetail(slotProps.message.detail)"
          @click="handleLinkClick"
        ></div>
      </div>
    </template>
  </Toast>
  <ConfirmDialog style="width: 21.75rem" />
</template>

<script setup lang="ts">
import { Toast, ConfirmDialog } from 'primevue'
import { useRouter } from 'vue-router'
import { Check, Info, AlertTriangle, XCircle } from '@lucide/vue'
import DOMPurify from 'dompurify'

const router = useRouter()

function sanitizeDetail(detail: string) {
  return DOMPurify.sanitize(detail)
}

function handleLinkClick(event: MouseEvent) {
  const target = event.target as HTMLElement
  if (target.classList.contains('toast-action-link')) {
    event.preventDefault()
    const routeName = target.getAttribute('data-route')
    const routeParams = target.getAttribute('data-params')
    if (routeName) {
      let params
      try {
        params = routeParams ? JSON.parse(routeParams) : {}
      } catch {
        return
      }
      if (!params || typeof params !== 'object' || Array.isArray(params)) return
      router.push({ name: routeName, params })
    }
  }
}

function getIconComponent(severity: string) {
  switch (severity) {
    case 'success':
      return Check
    case 'info':
      return Info
    case 'warn':
      return AlertTriangle
    case 'error':
      return XCircle
    default:
      return Info
  }
}
</script>

<style scoped>
:deep(.p-toast-detail a.toast-action-link) {
  display: inline-block;
  margin-top: 0.6rem;
  text-decoration: underline;
  cursor: pointer;
  color: var(--primary-color);
}
</style>
