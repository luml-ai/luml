<template>
  <LuiDialog v-model:visible="visible" class="monitoring-dialog" flush dismissable-mask>
    <template #header>
      <div class="header">
        <span class="title">{{ REFERENCE_PROFILE_FILE_NAME }}</span>
        <span class="subtitle">{{ subtitle }}</span>
      </div>
    </template>
    <div class="monitoring-dialog-content">
      <MCode class="code" :code="code" copy-label="reference profile JSON" />
    </div>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LuiDialog } from '@luml/lui'
import { REFERENCE_PROFILE_FILE_NAME } from '@/constants/reference-profile'
import {
  formatCharactersCount,
  formatLinesCount,
  formatReferenceDocument,
} from '@/utils/reference-profile'
import MCode from '@/components/MCode.vue'

interface Props {
  document: Record<string, unknown>
}

const props = defineProps<Props>()

const visible = defineModel<boolean>('visible', { required: true })

const code = computed(() => formatReferenceDocument(props.document))

const subtitle = computed(
  () => `${formatLinesCount(code.value)} · ${formatCharactersCount(code.value)}`,
)
</script>

<style scoped>
.header {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.title {
  overflow: hidden;
  font-size: 14px;
  font-weight: 500;
  color: var(--p-text-color);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.subtitle {
  font-size: 12px;
  color: var(--p-text-muted-color);
}

.monitoring-dialog-content,
.code {
  height: 100%;
}
</style>
