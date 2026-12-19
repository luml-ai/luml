<template>
  <div class="app-layout">
    <LayoutHeader />
    <div class="main-container">
      <LayoutSidebar />
      <main class="content-area">
        <div class="content-header">
          <div class="breadcrumbs">
            <span class="breadcrumb-item" disabled>page</span>
            <span class="breadcrumb-separator">></span>
            <span class="breadcrumb-item" disabled>page</span>
            <span class="breadcrumb-separator">></span>
            <span class="breadcrumb-item" disabled>page</span>
          </div>
          <h2>Artifact details</h2>

          <LuiTabs
            :items="items"
            :model-value="$route.name as string"
            @update:model-value="$router.push({ name: String($event) })"
          >
            <template #tab="{ item }">
              <component :is="item.icon" :size="14" />
              <span>{{ item.label }}</span>
            </template>
          </LuiTabs>
        </div>

        <div class="page-content">
          <slot></slot>
        </div>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import LayoutHeader from '@/components/layout/LayoutHeader.vue'
import LayoutSidebar from '@/components/layout/LayoutSidebar.vue'
import { LuiTabs } from '@luml/lui'
import { LayoutDashboard, FolderDot, ScanEye } from '@lucide/vue'
import { computed } from 'vue'

type Props = {
  showModelCard?: boolean
  showExperimentSnapshot?: boolean
}

defineProps<Props>()

const items = computed(() => [
  {
    label: 'Overview',
    value: 'model',
    icon: LayoutDashboard,
    disabled: true,
  },
  {
    label: 'Model card',
    value: 'artifact-card',
    icon: FolderDot,
    disabled: true,
  },
  {
    label: 'Experiment snapshot',
    value: 'experiment-snapshot',
    icon: ScanEye,
  },
])
</script>

<style scoped>
.main-container {
  display: flex;
  flex-grow: 1;
}

.main-container :deep(.layout-sidebar),
.main-container :deep(aside),
.main-container :deep(nav) {
  padding-top: 5px !important;
}

.content-area {
  flex-grow: 1;
  padding: 24px;
  overflow-y: auto;
}

.content-header {
  margin-bottom: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.breadcrumbs {
  display: flex;
  align-items: center;
  font-size: 12px;
  gap: 4px;
  margin-bottom: 8px;
  color: #6b7280;
}
</style>
