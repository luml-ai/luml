import type { Meta, StoryObj } from '@storybook/vue3-vite'
import ExperimentWrapper from './ExperimentWrapper.vue'

const meta = {
  title: 'Proposals/UIP-007/ExperimentTable',
  component: ExperimentWrapper,
  args: {
    selectedIds: ['e2', 'e3'],
    dynamicMetrics: ['accuracy', 'f1_score', 'roc_auc'],
    experiments: [
      {
        id: 'e1',
        name: 'gbm-baseline',
        created_at: '2026/10/01 09:14:02',
        status: 'completed',
        description: 'LightGBM with default params on the Q3 snapshot',
        tags: ['baseline', 'lightgbm'],
        duration: '452.318s',
        source: 'train.py',
        models: [{ id: 'm1', name: 'churn-gbm-v1' }],
        dynamic_params: { accuracy: 0.887, f1_score: 0.842, roc_auc: 0.931 },
      },
      {
        id: 'e2',
        name: 'gbm-tuned-depth8',
        created_at: '2026/10/02 14:40:55',
        status: 'completed',
        description: 'Optuna sweep, 200 trials, max_depth 8',
        tags: ['tuned'],
        duration: '912.6s',
        source: 'train.py',
        models: [
          { id: 'm2', name: 'churn-gbm-v2' },
          { id: 'm2b', name: 'churn-gbm-v2-cal' },
        ],
        dynamic_params: { accuracy: 0.905, f1_score: 0.871, roc_auc: 0.948 },
      },
      {
        id: 'e3',
        name: 'gbm-v3-final',
        created_at: '2026/10/03 11:05:37',
        status: 'completed',
        description: 'Final candidate with calibrated thresholds',
        tags: ['calibrated'],
        duration: '645.21s',
        source: 'notebooks/churn.ipynb',
        models: [{ id: 'm3', name: 'churn-gbm-v3' }],
        dynamic_params: { accuracy: 0.912, f1_score: 0.884, roc_auc: 0.957 },
      },
      {
        id: 'e4',
        name: 'gbm-v4-wip',
        created_at: '2026/10/07 08:51:19',
        status: 'active',
        description: 'Adds tenure and support-ticket features',
        tags: null,
        duration: null,
        source: 'train.py',
        models: [],
        dynamic_params: { accuracy: 0.874 },
      },
    ],
  },
  parameters: {
    app: 'lumlflow',
    base: 'Blocks/ExperimentTable',
  },
} satisfies Meta<typeof ExperimentWrapper>

export default meta
type Story = StoryObj<typeof meta>

export const TwoSelected: Story = {
  name: 'experiment names underlined',
}
