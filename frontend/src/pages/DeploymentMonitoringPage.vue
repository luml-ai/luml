<template>
  <div class="monitoring-page">
    <Breadcrumb
      :model="breadcrumbs"
      :pt="{ root: { style: 'padding-left: 0' } }"
      class="breadcrumbs"
    >
      <template #item="{ item, props: itemProps }">
        <RouterLink v-if="item.route" v-slot="{ href, navigate }" :to="item.route" custom>
          <a :href="href" v-bind="itemProps.action" @click="navigate">{{ item.label }}</a>
        </RouterLink>
        <span v-else v-bind="itemProps.action">{{ item.label }}</span>
      </template>
    </Breadcrumb>

    <UiPageLoader v-if="store.status === 'loading' || store.status === 'idle'" />

    <MonitoringStatePanel
      v-else-if="store.status === 'disabled'"
      testid="monitoring-disabled"
      title="Monitoring unavailable"
      :description="disabledDescription"
    >
      <template #icon><PowerOff :size="40" /></template>
    </MonitoringStatePanel>

    <MonitoringStatePanel
      v-else-if="store.status === 'unavailable'"
      testid="monitoring-unavailable"
      :title="unavailableTitle"
      :description="unavailableDescription"
    >
      <template #icon><TriangleAlert :size="40" /></template>
      <template #action>
        <Button label="Try again" data-testid="monitoring-retry" @click="relaunch">
          <template #icon><RefreshCw :size="14" /></template>
        </Button>
      </template>
    </MonitoringStatePanel>

    <MonitoringStatePanel
      v-else-if="store.status === 'expired'"
      testid="monitoring-expired"
      title="Session expired"
      description="Your monitoring session has expired. Re-launch to open the dashboard again."
    >
      <template #icon><Clock :size="40" /></template>
      <template #action>
        <Button label="Re-launch" data-testid="monitoring-relaunch" @click="relaunch">
          <template #icon><RefreshCw :size="14" /></template>
        </Button>
      </template>
    </MonitoringStatePanel>

    <!--
      The Platform page is cross-origin isolated (COEP: require-corp, needed for pyodide's
      SharedArrayBuffer). `credentialless` lets us embed the cross-origin, non-COEP Satellite
      dashboard iframe without relaxing the parent's isolation.
    -->
    <iframe
      v-else-if="store.status === 'active' && store.launchUrl"
      ref="frameRef"
      :src="themedLaunchUrl ?? undefined"
      credentialless
      class="monitoring-frame"
      title="Deployment monitoring dashboard"
      data-testid="monitoring-iframe"
      @load="pushTheme"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Breadcrumb, Button } from 'primevue'
import { PowerOff, TriangleAlert, Clock, RefreshCw } from '@lucide/vue'
import { useMonitoringStore, MONITORING_SESSION_EXPIRED_MESSAGE } from '@/stores/monitoring'
import { useThemeStore } from '@/stores/theme'
import { MonitoringIneligibilityReason } from '@/lib/api/monitoring/interfaces'
import MonitoringStatePanel from '@/components/deployments/monitoring/MonitoringStatePanel.vue'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'

const route = useRoute()
const store = useMonitoringStore()

const requestInfo = computed(() => {
  const organizationId = route.params.organizationId
  const orbitId = route.params.id
  const deploymentId = route.params.deploymentId
  if (typeof organizationId !== 'string') {
    throw new Error('Organization ID is required')
  }
  if (typeof orbitId !== 'string') {
    throw new Error('Orbit ID is required')
  }
  if (typeof deploymentId !== 'string') {
    throw new Error('Deployment ID is required')
  }
  return { organizationId, orbitId, deploymentId }
})

const breadcrumbs = computed(() => [
  {
    label: 'Deployments',
    route: {
      name: 'orbit-deployments',
      params: { organizationId: requestInfo.value.organizationId, id: requestInfo.value.orbitId },
    },
  },
  { label: 'Monitoring' },
])

const disabledDescription = computed(() => {
  if (store.reason === MonitoringIneligibilityReason.no_dashboard_address) {
    return 'This satellite has no dashboard address.'
  }
  if (store.reason === MonitoringIneligibilityReason.capability_missing) {
    return 'The Satellite hosting this deployment does not advertise the monitoring capability.'
  }
  if (store.reason === MonitoringIneligibilityReason.capability_version_unsupported) {
    return 'The Satellite monitoring capability version is not supported by this Platform.'
  }
  return 'Monitoring is turned off for this deployment. Enable monitoring to view the dashboard.'
})

const unavailableTitle = computed(() =>
  store.waitMessage ? 'Monitoring was not launched' : 'Monitoring is unreachable',
)

const unavailableDescription = computed(
  () =>
    store.waitMessage ??
    'The Satellite dashboard could not be launched. No monitoring data is proxied through the Platform.',
)

const themeStore = useThemeStore()
// the store exposes the value as getCurrentTheme; there is no raw `theme` field
const theme = computed(() => themeStore.getCurrentTheme)
const frameRef = ref<HTMLIFrameElement | null>(null)

/**
 * The dashboard paints in the Platform's theme from its first frame: the theme rides
 * the launch URL. Frozen at launch time on purpose — the URL holds a single-use
 * token, so it must not become reactive to later theme flips; those go over
 * postMessage instead.
 */
const launchTheme = ref(theme.value)

const themedLaunchUrl = computed(() =>
  store.launchUrl ? `${store.launchUrl}&theme=${launchTheme.value}` : null,
)

/**
 * Tell the frame what theme to wear. Called on every flip and once per frame load:
 * on a page reload the launch URL can be minted before the theme store has read
 * localStorage, so the URL says light while the user runs dark — the load-time
 * push corrects that the moment the dashboard can listen.
 */
function pushTheme(): void {
  if (!store.satelliteOrigin) return
  frameRef.value?.contentWindow?.postMessage(
    { type: 'monitoring:theme', theme: theme.value },
    store.satelliteOrigin,
  )
}

// A theme flip while the dashboard is open reaches it without a reload.
watch(theme, pushTheme)

function relaunch() {
  launchTheme.value = theme.value
  const { organizationId, orbitId, deploymentId } = requestInfo.value
  store.launch(organizationId, orbitId, deploymentId)
}

/**
 * An expired dashboard session re-launches itself: the user is already
 * authenticated on the Platform, so minting a fresh token needs no click.
 * The guard interval is the loop-breaker — if a freshly minted session dies
 * right away (Satellite restarting, launch endpoint broken), the second
 * expiry inside the window falls through to the manual re-launch panel
 * instead of hammering the mint endpoint forever.
 */
const AUTO_RELAUNCH_GUARD_MS = 30_000
let lastAutoRelaunchAt = 0

function onMessage(event: MessageEvent) {
  if (!store.satelliteOrigin || event.origin !== store.satelliteOrigin) return
  if (event.data?.type === MONITORING_SESSION_EXPIRED_MESSAGE) {
    const now = Date.now()
    if (now - lastAutoRelaunchAt > AUTO_RELAUNCH_GUARD_MS) {
      lastAutoRelaunchAt = now
      relaunch()
    } else {
      store.markExpired()
    }
  }
}

onMounted(() => {
  window.addEventListener('message', onMessage)
  relaunch()
})

onUnmounted(() => {
  window.removeEventListener('message', onMessage)
  store.reset()
})
</script>

<style scoped>
.monitoring-page {
  padding-top: 18px;
}

.breadcrumbs {
  margin-bottom: 16px;
}

.monitoring-frame {
  width: 100%;
  height: calc(100vh - 156px);
  border: none;
  border-radius: 8px;
  background-color: var(--p-card-background);
  margin: -16px;
}
</style>
