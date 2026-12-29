<template>
  <div class="flex flex-col gap-6 min-h-[calc(100vh-92px)]">
    <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-6">
      <CardWithDialog
        v-for="(card, index) in TOP_CARDS"
        :key="index"
        :title="card.title"
        :description="card.description"
        :icon="card.icon"
        :content="card.mdRaw"
      />
    </div>
    <div class="flex-1 flex flex-col gap-6 min-h-96">
      <h2 class="text-2xl font-medium">Experiment groups</h2>
      <div class="flow-card gap-0! flex-1 overflow-hidden">
        <ExperimentsGroupsToolbar class="flex-0" />
        <ExperimentsGroupsTable class="flex-1 min-h-0" />
      </div>
    </div>
  </div>
  <ExperimentsGroupEdit />
</template>

<script setup lang="ts">
import { TOP_CARDS } from './data'
import ExperimentsGroupsToolbar from '@/components/experiments/groups/ExperimentsGroupsToolbar.vue'
import ExperimentsGroupsTable from './ExperimentsGroupsTable.vue'
import ExperimentsGroupEdit from './ExperimentsGroupEdit.vue'
import CardWithDialog from '@/components/card-with-dialog/CardWithDialog.vue'
</script>
