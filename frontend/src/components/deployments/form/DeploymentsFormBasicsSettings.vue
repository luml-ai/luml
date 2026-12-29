<template>
  <div class="column">
    <h4 v-if="showTitle" class="column-title">Basics</h4>
    <div class="fields">
      <LuiField v-slot="{ field }" name="name" class="field">
        <label :for="field.id" class="label required">Name</label>
        <LuiInput v-bind="field" placeholder="Name your deployment" fluid />
      </LuiField>
      <LuiField v-slot="{ field }" name="tags" class="field">
        <label :for="field.id" class="label">Tags</label>
        <LuiTagsInput
          v-bind="field"
          placeholder="Type to add tags for deployment"
          :items="existingTags"
          searchable
        ></LuiTagsInput>
      </LuiField>
      <LuiField v-slot="{ field }" name="description" class="field">
        <label :for="field.id" class="label">Description</label>
        <LuiTextarea
          v-bind="field"
          placeholder="Describe your deployment"
          fluid
          class="textarea"
        ></LuiTextarea>
      </LuiField>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useDeploymentsStore } from '@/stores/deployments'
import { computed } from 'vue'
import { LuiField, LuiInput, LuiTagsInput, LuiTextarea } from '@luml/lui'

type Props = {
  showTitle?: boolean
}

withDefaults(defineProps<Props>(), {
  showTitle: true,
})

const deploymentsStore = useDeploymentsStore()

const existingTags = computed(() => [
  ...new Set(deploymentsStore.deployments.flatMap((item) => item.tags ?? [])),
])
</script>

<style scoped>
.column {
  padding: 20px;
  overflow-y: auto;
  height: 100%;
  border-right: 1px solid var(--p-divider-border-color);
}

.column-title {
  font-weight: 500;
  margin-bottom: 20px;
}

.fields {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.textarea {
  resize: none;
  height: 72px;
}

@media (max-width: 992px) {
  .column {
    border-right: none;
    border-bottom: 1px solid var(--p-divider-border-color);
  }
}
</style>
