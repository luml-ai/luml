<script setup lang="ts">
import { computed, ref } from 'vue'
import { BadgeCheck, BadgeX, Download, Trash2 } from '@lucide/vue'
import LuiMessage from './LuiMessage.vue'
import LuiProgressBar from './LuiProgressBar.vue'
import LuiProgressSpinner from './LuiProgressSpinner.vue'

const props = withDefaults(
  defineProps<{
    inputId?: string
    modelValue?: Pick<File, 'name' | 'size'> | null
    accept?: string[]
    acceptText?: string
    uploadText?: string
    loading?: boolean
    loadingMessage?: string
    progress?: number | null
    error?: string
    disabled?: boolean
  }>(),
  { uploadText: 'choose a file', loadingMessage: 'Loading' },
)
const emit = defineEmits<{ 'update:modelValue': [file: File | null]; reject: [file: File] }>()
const localFile = ref<File | null>(null)
const model = computed(() => (props.modelValue === undefined ? localFile.value : props.modelValue))
const active = ref(false)
const rejected = ref(false)
const busy = computed(
  () => props.loading || (!props.error && props.progress != null && props.progress < 100),
)
const size = computed(() => {
  const bytes = model.value?.size ?? 0
  return bytes < 1024 * 1024
    ? (bytes / 1024).toFixed(3) + ' KB'
    : (bytes / (1024 * 1024)).toFixed(3) + ' MB'
})

function update(file: File | null): void {
  if (props.modelValue === undefined) localFile.value = file
  emit('update:modelValue', file)
}

function select(file?: File): void {
  active.value = false
  if (!file || props.disabled || busy.value) return
  const name = file.name.toLowerCase()
  const mime = file.type.toLowerCase()
  rejected.value =
    !!props.accept?.length &&
    !props.accept.some((rule) => {
      const type = rule.trim().toLowerCase()
      if (!type) return false
      if (type.startsWith('.')) return name.endsWith(type)
      if (type.endsWith('/*')) return mime.startsWith(type.slice(0, -1))
      return mime === type || (type === 'text/csv' && name.endsWith('.csv'))
    })
  if (rejected.value) emit('reject', file)
  else update(file)
}
</script>
<template>
  <div
    class="lui-drop"
    :class="{ active, disabled }"
    :aria-busy="busy"
    @dragover.prevent="active = !busy && !disabled"
    @dragleave.prevent="active = false"
    @drop.prevent="select($event.dataTransfer?.files[0])"
  >
    <template v-if="busy">
      <LuiProgressBar v-if="progress != null" :value="progress" :aria-label="loadingMessage" />
      <LuiProgressSpinner v-else style="width: 48px; height: 48px" />
      <span>{{ loadingMessage }}</span>
    </template>
    <template v-else-if="model && !error && !rejected">
      <BadgeCheck :size="48" color="var(--p-badge-success-background)" aria-hidden="true" />
      <div class="file">
        <slot name="success" :file="model"
          >{{ model.name }} <span>{{ size }}</span></slot
        >
        <button
          type="button"
          class="lui-action"
          :disabled="disabled"
          aria-label="Remove file"
          @click="update(null)"
        >
          <slot name="remove"><Trash2 :size="14" /></slot>
        </button>
      </div>
    </template>
    <template v-else>
      <BadgeX
        v-if="error || rejected"
        :size="48"
        color="var(--p-badge-danger-background)"
        aria-hidden="true"
      />
      <Download v-else :size="48" color="var(--p-text-link-color)" aria-hidden="true" />
      <div>
        <LuiMessage v-if="error || rejected" severity="error" variant="simple">{{
          rejected ? 'Unsupported file type' : error
        }}</LuiMessage>
        <span v-else>Drag and drop, or </span>
        <label>
          {{ error || rejected ? 'Try again' : uploadText }}
          <input
            :id="inputId"
            type="file"
            :accept="accept?.join(',')"
            :disabled="disabled"
            @change="
              (event) => {
                const input = event.target as HTMLInputElement
                select(input.files?.[0])
                input.value = ''
              }
            "
          />
        </label>
        <div class="hint">{{ acceptText }}</div>
      </div>
    </template>
  </div>
</template>
<style scoped>
.lui-drop {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: 36px;
  width: 100%;
  min-height: 203px;
  padding: 24px 48px;
  box-sizing: border-box;
  font-weight: 500;
  overflow-wrap: anywhere;
  background: var(--p-fileupload-background);
  border: 1px dashed var(--p-fileupload-border-color);
  border-radius: 8px;
}
.active,
.lui-drop:focus-within {
  border-color: var(--p-fileupload-content-highlight-border-color);
}
.disabled {
  opacity: var(--p-disabled-opacity);
}
label {
  color: var(--p-text-link-color);
  cursor: pointer;
}
label:hover,
label:focus-within {
  text-decoration: underline;
}
input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
}
.file {
  display: flex;
  align-items: center;
  gap: var(--p-fileupload-file-gap);
  flex-wrap: wrap;
}
.file span,
.hint {
  color: var(--p-text-muted-color);
}
button {
  color: var(--p-button-text-danger-color);
}
@media (max-width: 768px) {
  .lui-drop {
    padding: 16px;
    gap: 16px;
  }
}
</style>
