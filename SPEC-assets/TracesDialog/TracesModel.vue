<template>
  <div class="content">
    <div class="model-info">
      <div v-if="model.outputs">
        <header class="header">
          <div class="name">
            <CircuitBoard :size="16" color="var(--p-primary-color)" />
            <span>{{ model.name }}</span>
          </div>
          <div class="header-right">
            <Button v-if="model.traceExists" severity="secondary" variant="outlined">
              <ListTree :size="16" />
              Trace
            </Button>
            <Button v-if="isAnnotationsButtonVisible" variant="outlined">
              {{ model.annotations.length }}
              <Pencil :size="14" />
            </Button>
          </div>
        </header>
        <div class="items-list">
          <TracesItem v-for="item in model.outputs" :key="item.title" :item="item"></TracesItem>
        </div>
      </div>
      <div v-if="model.refs" class="references">
        <header class="header">
          <div class="name">
            <FileText :size="16" color="var(--p-primary-color)" />
            <span>References</span>
          </div>
        </header>
        <div class="items-list">
          <TracesItem v-for="item in model.refs" :key="item.title" :item="item"></TracesItem>
        </div>
      </div>
    </div>
    <div class="scores-block">
      <header class="header">
        <div class="name">
          <CircuitBoard :size="16" color="var(--p-primary-color)" />
          <span>Scores</span>
          <span style="color: var(--p-text-muted-color)">({{ model.scores.length }})</span>
        </div>
        <Button severity="secondary" variant="text" @click="scoresExpanded = !scoresExpanded">
          <template #icon>
            <component :is="scoresExpanded ? Minimize2 : Maximize2" :size="16"></component>
          </template>
        </Button>
      </header>
      <div class="scores-block-content" :class="{ collapsed: !scoresExpanded }">
        <div class="scores-wrapper">
          <EvalsScoresSingle :scores="model.scores"></EvalsScoresSingle>
        </div>
      </div>
    </div>
  </div>
  <AnnotationsView v-if="model.annotationsOpen" :items="model.annotations" :is-editable="annotationsEditable" />
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { CircuitBoard, FileText, ListTree, Maximize2, Minimize2, Pencil } from 'lucide-vue-next'
import { Button } from '@/ui'
import EvalsScoresSingle from '@/components/EvalsScoresMultiple/EvalsScoresSingle.vue'
import AnnotationsView from '@/blocks/AnnotationsView/AnnotationsView.vue'
import type { EvalModel } from '@/blocks/TracesDialog/traces'
import TracesItem, { type SampleItem } from './TracesItem.vue'

// Fork of blocks/TracesDialog/TracesModel.vue: outputs and references can hold media.
export type MediaEvalModel = Omit<EvalModel, 'outputs' | 'refs'> & { outputs: SampleItem[] | null; refs: SampleItem[] | null }

type Props = {
  model: MediaEvalModel
  annotationsEditable: boolean
  scoresInitiallyExpanded: boolean
}

const props = defineProps<Props>()

const scoresExpanded = ref(props.scoresInitiallyExpanded)

const isAnnotationsButtonVisible = computed(() => {
  if (props.model.annotationsOpen) return false
  return props.annotationsEditable || props.model.annotations.length > 0
})
</script>

<style scoped>
.content {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  height: 100%;
  flex: 1 1 auto;
  min-width: 434px;
}
.content:not(:last-child) {
  border-right: 1px solid var(--p-divider-border-color);
}
.model-info {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 0 20px 20px;
  overflow-y: auto;
  flex: 1 1 auto;
}
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
  min-height: 33px;
}
.header-right {
  display: flex;
  gap: 4px;
  align-items: center;
}
.name {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 14px;
  font-weight: 500;
}
.scores-block {
  border-top: 1px solid var(--p-divider-border-color);
  flex: 0 0 auto;
  padding: 0 20px;
}
.items-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.scores-block-content {
  max-height: 400px;
  overflow-y: auto;
}
.scores-block-content.collapsed {
  height: 0;
}
.scores-wrapper {
  padding-bottom: 20px;
}
</style>
