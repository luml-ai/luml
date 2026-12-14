<template>
  <div class="flex flex-col gap-3 px-1.5">
    <p v-if="loading && !harnesses.length" class="text-sm text-muted-color">detecting agents…</p>
    <p v-else-if="loadError && !harnesses.length" class="text-sm text-(--p-message-error-color)">
      {{ loadError }}
    </p>
    <p v-else-if="!harnesses.length" class="text-sm text-muted-color">
      no supported agent harnesses detected
    </p>
    <p v-if="loadError && harnesses.length" class="text-sm text-(--p-message-error-color)">
      {{ loadError }}
    </p>

    <div
      v-for="harness in harnesses"
      :key="harness.id"
      class="flex min-w-0 flex-col gap-2 rounded-lg border border-surface-200 p-2.5 dark:border-surface-700"
    >
      <div class="flex min-w-0 items-center gap-2">
        <LuiCheckbox
          v-if="harness.action === 'setup'"
          v-model="selected"
          :id="`agent-${harness.id}`"
          :value="harness.id"
          :disabled="busy(harness.id)"
        />
        <label
          :for="harness.action === 'setup' ? `agent-${harness.id}` : undefined"
          class="min-w-0 flex-1 text-base"
        >
          {{ harness.display_name }}
        </label>
        <LuiTag
          v-if="connectedIds.includes(harness.id)"
          value="Connected"
          severity="success"
          class="shrink-0"
          data-test="harness-connected"
        />
        <span class="shrink-0 text-sm" :class="stateClass(harness.state)">
          {{ harness.state }}
        </span>
      </div>

      <p v-if="harness.shell_hint" class="text-sm text-muted-color">
        {{ harness.shell_hint }}
      </p>
      <p
        v-if="harness.state === 'set up for another lumlflow' && harness.other_build"
        class="break-words text-sm text-muted-color"
        data-test="other-build"
      >
        Runs <code class="font-mono text-sm">{{ harness.other_build.path }}</code>
        <template v-if="harness.other_build.version"> ({{ harness.other_build.version }})</template
        >.
        <template v-if="harness.command">
          Update points it to <code class="font-mono text-sm">{{ harness.command }}</code
          >.
        </template>
      </p>
      <p v-if="harness.error" class="text-sm text-(--p-message-error-color)">
        {{ harness.error }}
      </p>
      <p
        v-if="harness.state === 'set up' && harness.post_write_hint"
        class="text-sm text-muted-color"
      >
        {{ harness.post_write_hint }}
      </p>

      <template v-if="showSnippet(harness)">
        <p class="break-words text-sm text-muted-color">
          paste into <code class="font-mono text-sm">{{ harness.config_path }}</code>
        </p>
        <LuiCopyableValue
          variant="block"
          :value="harness.snippet"
          :label="`copy ${harness.display_name} MCP snippet`"
        />
      </template>

      <div
        v-if="harness.action === 'update' || harness.state === 'set up'"
        class="flex justify-end gap-1"
      >
        <LuiButton
          v-if="harness.action === 'update'"
          variant="text"
          label="Update"
          :loading="busy(harness.id)"
          @click="beginUpdate(harness)"
        />
        <LuiButton
          v-if="harness.state === 'set up'"
          variant="text"
          severity="danger"
          label="Remove"
          :loading="busy(harness.id)"
          @click="emit('remove', harness.id)"
        />
      </div>
    </div>

    <LuiButton
      v-if="setupHarnesses.length"
      label="Set up"
      :disabled="!selectedHarnesses.length || selectedHarnesses.some((harness) => busy(harness.id))"
      @click="beginSetup"
    />

    <LuiDialog
      v-model:visible="consentVisible"
      modal
      :header="updating ? 'Update agent' : 'Set up agents'"
      :style="{ width: '30rem' }"
      @hide="updating = null"
    >
      <div class="flex flex-col gap-3">
        <p v-for="line in consentLines" :key="line" class="text-base">
          {{ line }}
        </p>
        <div class="flex justify-end gap-2">
          <LuiButton variant="text" severity="secondary" label="Not now" @click="declineConsent" />
          <LuiButton
            :label="updating ? 'Allow and update' : 'Allow and set up'"
            @click="approveSetup"
          />
        </div>
      </div>
    </LuiDialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { LuiButton, LuiTag, LuiCheckbox, LuiDialog, LuiCopyableValue } from '@luml/lui'
import type { AgentHarness, AgentHarnessState } from '@/flow/api/types'

const props = withDefaults(
  defineProps<{
    harnesses: AgentHarness[]
    loading?: boolean
    loadError?: string | null
    busyIds?: string[]
    connectedIds?: string[]
  }>(),
  { loading: false, loadError: null, busyIds: () => [], connectedIds: () => [] },
)

const emit = defineEmits<{
  setup: [ids: string[], consent: boolean]
  update: [id: string, consent: boolean]
  remove: [id: string]
}>()

const selected = ref<string[]>([])
const consentVisible = ref(false)
// The harness whose Update waits on consent; null while the dialog is for Set up.
const updating = ref<AgentHarness | null>(null)
const setupHarnesses = computed(() =>
  props.harnesses.filter((harness) => harness.action === 'setup'),
)
const selectedHarnesses = computed(() =>
  setupHarnesses.value.filter((harness) => selected.value.includes(harness.id)),
)
const consentLines = computed(() =>
  (updating.value ? [updating.value] : selectedHarnesses.value).flatMap((harness) =>
    harness.consent_required && harness.consent_prompt ? [harness.consent_prompt] : [],
  ),
)

watch(
  () => setupHarnesses.value.map((harness) => harness.id).join('\n'),
  () => {
    const available = new Set(setupHarnesses.value.map((harness) => harness.id))
    selected.value = selected.value.filter((id) => available.has(id))
  },
)

function busy(id: string): boolean {
  return props.busyIds.includes(id)
}

function showSnippet(harness: AgentHarness): boolean {
  return (
    !harness.can_setup ||
    harness.error !== null ||
    harness.state === 'out of date' ||
    harness.state === 'broken'
  )
}

function stateClass(state: AgentHarnessState): string {
  if (state === 'set up') return 'text-(--p-message-success-color)'
  if (state === 'out of date' || state === 'broken') return 'text-(--p-message-warn-color)'
  return 'text-muted-color'
}

function beginSetup(): void {
  if (!selectedHarnesses.value.length) return
  updating.value = null
  if (consentLines.value.length) {
    consentVisible.value = true
    return
  }
  emit(
    'setup',
    selectedHarnesses.value.map((harness) => harness.id),
    false,
  )
}

function beginUpdate(harness: AgentHarness): void {
  if (harness.consent_required) {
    updating.value = harness
    consentVisible.value = true
    return
  }
  emit('update', harness.id, false)
}

// The pending Update is let go on hide, so the closing dialog keeps its text.
function declineConsent(): void {
  consentVisible.value = false
}

function approveSetup(): void {
  consentVisible.value = false
  const update = updating.value
  if (update) {
    emit('update', update.id, true)
    return
  }
  emit(
    'setup',
    selectedHarnesses.value.map((harness) => harness.id),
    true,
  )
}
</script>
