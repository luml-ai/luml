<script setup lang="ts">
import OverlayGallery from './OverlayGallery.vue'
import MenuGallery from './MenuGallery.vue'
import NavigationGallery from './NavigationGallery.vue'
import TreeGallery from './TreeGallery.vue'
import SharedGallery from './SharedGallery.vue'
import { ref } from 'vue'
import { Form } from 'vee-validate'
import { z } from 'zod'
import { Bell, Plus, Search, Star } from '@lucide/vue'
import {
  LuiAvatar,
  LuiBadge,
  LuiButton,
  LuiCheckbox,
  LuiDatePicker,
  LuiField,
  LuiFileDropZone,
  LuiInput,
  LuiMessage,
  LuiNumberInput,
  LuiProgressBar,
  LuiProgressSpinner,
  LuiRadioGroup,
  LuiSegmentedControl,
  LuiSelect,
  LuiSkeleton,
  LuiSwitch,
  LuiTag,
  LuiTextarea,
  LuiToggleButton,
} from '../src'

const schema = z.object({
  email: z.string().email({ message: 'Email is incorrect' }),
  password: z
    .string()
    .min(8, 'Password must be between 8 and 128 characters')
    .max(128, 'Password must be between 8 and 128 characters'),
})
const choices = [
  { label: 'Draft', value: 'draft', group: 'Local' },
  { label: 'Ready', value: 'ready', group: 'Local' },
  { label: 'Published', value: 'published', group: 'Shared' },
  { label: 'Archived', value: 'archived', group: 'Shared', disabled: true },
]
const status = ref<string | null>(null)
const filters = ref<string[]>([])
const view = ref('draft')
const count = ref(5)
const date = ref<Date | null>(new Date(2026, 9, 27))
const time = ref(new Date(2026, 9, 27, 18, 2))
const file = ref<File | null>(null)
</script>
<template>
  <section id="controls">
    <h2>Component gallery</h2>
    <div class="grid">
      <section>
        <h3>Buttons</h3>
        <div class="row">
          <LuiButton label="Create"
            ><template #icon><Plus :size="16" /></template
          ></LuiButton>
          <LuiButton label="Cancel" severity="secondary" />
          <LuiButton label="Delete" variant="outlined" severity="danger" />
          <LuiButton label="Edit" variant="text" />
          <LuiButton label="Save" loading size="small" />
          <LuiButton label="Disabled" disabled size="small" />
          <LuiToggleButton aria-label="Favorite"><Star :size="16" /></LuiToggleButton>
        </div>
        <h3>Choices</h3>
        <div class="row">
          <label><LuiCheckbox /> Notify me</label>
          <label><LuiSwitch /> Auto save</label>
        </div>
        <LuiRadioGroup aria-label="Visibility" :options="choices.slice(0, 2)" />
        <LuiSegmentedControl
          v-model="view"
          aria-label="Status view"
          :options="choices.slice(0, 3)"
        />
      </section>
      <section>
        <h3>Form validation</h3>
        <Form
          :validation-schema="schema"
          :initial-values="{ email: '', password: '' }"
          novalidate
          @submit="() => {}"
        >
          <LuiField floating v-slot="{ field }" name="email" label="Email">
            <LuiInput v-bind="field" type="email" autocomplete="email" fluid />
          </LuiField>
          <LuiField floating v-slot="{ field }" name="password" label="Password">
            <LuiInput
              v-bind="field"
              type="password"
              autocomplete="current-password"
              toggle-mask
              fluid
            />
          </LuiField>
          <LuiButton type="submit" label="Validate" rounded fluid />
        </Form>
      </section>
      <section>
        <h3>Text and numbers</h3>
        <LuiInput placeholder="Search" aria-label="Search" fluid
          ><template #prefix><Search :size="16" /></template
        ></LuiInput>
        <LuiTextarea aria-label="Description" placeholder="Description" rows="3" fluid />
        <LuiNumberInput
          v-model="count"
          aria-label="Retention"
          :min="1"
          :max="30"
          suffix="days"
          fluid
        />
      </section>
      <section>
        <h3>Select and autocomplete</h3>
        <LuiSelect
          v-model="status"
          aria-label="Status"
          :options="choices"
          placeholder="Choose a status"
          searchable
          clearable
          fluid
        />
        <LuiSelect
          v-model="filters"
          aria-label="Filters"
          :options="choices"
          placeholder="Up to two filters"
          :selection-limit="2"
          multiple
          fluid
        />
        <LuiSelect
          aria-label="Suggestion"
          :options="choices"
          editable
          searchable
          placeholder="Enter a value"
          fluid
        />
      </section>
      <section>
        <h3>Date and time</h3>
        <LuiDatePicker
          v-model="date"
          aria-label="Run date"
          :min-date="new Date(2026, 9, 2)"
          :max-date="new Date(2026, 10, 29)"
          show-button-bar
          fluid
        />
        <LuiDatePicker v-model="time" aria-label="Run time" time-only fluid />
        <h3>Tags, badges and avatars</h3>
        <div class="row">
          <LuiTag severity="success" value="Active" />
          <LuiTag severity="warn" value="Pending" rounded />
          <LuiBadge :value="12" />
          <LuiBadge severity="danger"><Bell :size="18" /></LuiBadge>
          <LuiAvatar label="AB" shape="circle" />
        </div>
      </section>
      <section>
        <h3>Messages and progress</h3>
        <LuiMessage severity="success" role="status" closable>Changes saved</LuiMessage>
        <LuiMessage severity="warn" role="status" variant="simple"
          >Review pending changes</LuiMessage
        >
        <LuiProgressBar :value="65" aria-label="Completion" />
        <LuiProgressBar aria-label="Preparing" />
        <div class="row">
          <LuiProgressSpinner style="width: 32px; height: 32px" />
          <LuiSkeleton shape="circle" size="32px" />
          <LuiSkeleton width="50%" />
        </div>
      </section>
    </div>
    <h3>File drop zone</h3>
    <div class="grid">
      <LuiFileDropZone
        v-model="file"
        :accept="['text/csv']"
        accept-text="Supports CSV file format"
        upload-text="upload CSV"
      />
      <LuiFileDropZone :progress="45" loading-message="Uploading" />
    </div>
    <OverlayGallery />
    <MenuGallery />
    <NavigationGallery />
    <TreeGallery />
    <SharedGallery />
  </section>
</template>
<style scoped>
#controls {
  padding-top: 2rem;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr));
  gap: 2rem;
}
.grid section,
form {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1rem;
  min-width: 0;
}
form {
  gap: 20px;
}
form,
form :deep(.lui-field) {
  width: 100%;
}
h3 {
  font-size: var(--p-app-lg-font-size);
  margin: 1rem 0 0.25rem;
}
.row {
  display: flex;
  align-items: center;
  gap: 1rem;
  flex-wrap: wrap;
  width: 100%;
}
</style>
