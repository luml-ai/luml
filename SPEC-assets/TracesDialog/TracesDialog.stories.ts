import type { Meta, StoryObj } from '@storybook/vue3-vite'
import TracesDialog from './TracesDialog.vue'
import { audioInput, lipSyncModel, model, textInput } from './sample'

const meta = {
  title: 'Proposals/UIP-006/TracesDialog',
  component: TracesDialog,
  args: {
    inputs: textInput,
    models: [model('tts-ft-v2', 1, 3.07, 0.21)],
    annotationsEditable: true,
    scoresExpanded: true,
  },
  parameters: { app: 'lumlflow', base: 'Blocks/TracesDialog', frame: { width: 1440, height: 900 } },
} satisfies Meta<typeof TracesDialog>

export default meta
type Story = StoryObj<typeof meta>

export const MediaSample: Story = { name: 'sample with audio and an image' }

export const MediaSampleCompared: Story = {
  name: 'two experiments',
  args: { models: [model('tts-ft-v2', 1, 3.07, 0.21), model('tts-ft-v1', 0.8, 2.46, 0.26)] },
}

export const VideoSample: Story = { name: 'sample with video', args: { inputs: audioInput, models: [lipSyncModel] } }
