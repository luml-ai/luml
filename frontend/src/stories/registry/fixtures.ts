import { PermissionEnum, type OrbitDetails } from '@/lib/api/api.interfaces'
import {
  ArtifactStatusEnum,
  ArtifactTypeEnum,
  type Artifact,
  type ArtifactListed,
} from '@/lib/api/artifacts/interfaces'
import {
  OrbitCollectionTypeEnum,
  type ExtendedOrbitCollection,
} from '@/lib/api/orbit-collections/interfaces'
import type { Track, TrackEntry, TrackStage } from '@/lib/api/orbit-tracks/interfaces'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import type { Orbit } from '@/lib/api/api.interfaces'

const all = [
  PermissionEnum.list,
  PermissionEnum.read,
  PermissionEnum.create,
  PermissionEnum.update,
  PermissionEnum.delete,
]

export function orbitDetails(orbit: Orbit): OrbitDetails {
  return {
    ...orbit,
    role: OrbitRoleEnum.admin,
    total_collections: 4,
    total_artifacts: 51,
    relay_id: null,
    updated_at: null,
    members: [],
    agents: [],
    permissions: {
      orbit: [PermissionEnum.read],
      artifact: all,
      collection: all,
      track: all,
    } as unknown as OrbitDetails['permissions'],
  }
}

function collection(
  id: string,
  name: string,
  type: OrbitCollectionTypeEnum,
  total: number,
  description: string,
  tags: string[],
  updated: string,
): ExtendedOrbitCollection {
  return {
    id,
    orbit_id: 'churn',
    name,
    type,
    total_artifacts: total,
    description,
    tags,
    created_at: new Date('2026-09-01T12:00:00Z'),
    updated_at: new Date(updated),
    artifacts_extra_values: [],
    artifacts_tags: ['features', 'forecasting', 'review'],
  }
}

export const teamSkills = collection(
  'f7b3e9a2-4c18-4d6e-9a05-8e2c1b7d3f46',
  'team-skills',
  OrbitCollectionTypeEnum.skill,
  6,
  'Skills the agents of this orbit use for feature work and forecasting',
  ['agents', 'features'],
  '2026-12-08T12:00:00Z',
)

export const collections: ExtendedOrbitCollection[] = [
  teamSkills,
  collection(
    '3b8e1c2d-7f40-4a9b-8c61-0d2e5f7ae81f',
    'churn-models',
    OrbitCollectionTypeEnum.model,
    14,
    'Gradient-boosted churn classifiers trained on monthly subscription snapshots',
    ['churn', 'tabular', 'production'],
    '2026-12-07T12:00:00Z',
  ),
  collection(
    '91d04a6b-2e8c-4f13-a7d5-6b9c0e3fc6d8',
    'feature-snapshots',
    OrbitCollectionTypeEnum.dataset,
    8,
    'Feature tables exported from the Q3 warehouse refresh',
    ['features', 'q3'],
    '2026-12-09T07:00:00Z',
  ),
  collection(
    'c81b5e3a-9d27-4b60-8f14-2a7e6c3dd6c0',
    'churn-experiments',
    OrbitCollectionTypeEnum.experiment,
    23,
    'Optuna sweeps over LightGBM and logistic regression baselines',
    ['optuna', 'baselines'],
    '2026-12-02T12:00:00Z',
  ),
]

function track(
  id: string,
  name: string,
  artifact_type: ArtifactTypeEnum,
  total_entries: number,
  description: string,
  tags: string[],
  updated: string,
): Track {
  return {
    id,
    orbit_id: 'churn',
    name,
    artifact_type,
    description,
    tags,
    stages: [],
    created_by: 'Maya Chen',
    next_version: total_entries + 1,
    total_entries,
    created_at: '2026-09-01T12:00:00Z',
    updated_at: updated,
  }
}

export const featureReviewTrack = track(
  '2e8d4b17-6a93-4c0f-b5e1-9d7f3a20c684',
  'feature-review',
  ArtifactTypeEnum.skill,
  4,
  'Review a feature table for leakage and drift',
  ['features', 'review'],
  '2026-12-08T12:00:00Z',
)

export const tracks: Track[] = [
  featureReviewTrack,
  track(
    '7c1e9a40-3b52-4d86-9f0e-1a6d2c8b5e73',
    'churn-classifier',
    ArtifactTypeEnum.model,
    9,
    'The churn model the retention team serves',
    ['churn', 'production'],
    '2026-12-07T12:00:00Z',
  ),
  track(
    '5a2f8d13-9e64-4b07-a1c8-3d7b0e9f6c25',
    'monthly-features',
    ArtifactTypeEnum.dataset,
    6,
    'Monthly feature table releases',
    ['features'],
    '2026-12-05T12:00:00Z',
  ),
]

function listed(
  id: string,
  name: string,
  created: string,
  description: string,
  tags: string[],
  size: number,
): ArtifactListed {
  return {
    id,
    type: ArtifactTypeEnum.skill,
    collection_id: teamSkills.id,
    collection_name: teamSkills.name,
    file_name: `${name}.luml`,
    name,
    description,
    extra_values: {},
    file_hash: 'hash',
    bucket_location: 'location',
    size,
    unique_identifier: id,
    tags,
    status: ArtifactStatusEnum.uploaded,
    created_at: created,
    created_by_user: 'Maya Chen',
    updated_at: created,
    deployments: [],
    has_experiment_snapshot: false,
  }
}

export const featureReviewDrift = listed(
  'c2a81f6d-3e57-4b90-a4d2-71e6f0b3c958',
  'feature-review-drift',
  '2026-11-05T10:42:37',
  'Adds a drift check per feature.',
  ['features', 'review'],
  6349,
)

export const teamSkillsArtifacts: ArtifactListed[] = [
  listed(
    '9a3f6c21-8e4d-4b70-a2c9-5f1e7d0b3a86',
    'forecast-backtesting-horizons',
    '2026-11-13T11:02:45',
    'Reports the error per horizon.',
    ['forecasting'],
    4915,
  ),
  listed(
    '5d0c7b29-1a84-4e36-9f52-c8e3a6d04e15',
    'feature-review-joins',
    '2026-11-12T15:20:11',
    'Checks target leakage across joins.',
    ['features'],
    7270,
  ),
  featureReviewDrift,
  listed(
    '8f41a6c3-7b20-4d95-8e17-3c9a5b0d2f64',
    'feature-review-missing',
    '2026-10-28T16:05:52',
    'Reports missing values per column.',
    ['features'],
    5529,
  ),
  listed(
    '1b96e4d0-5c38-4a71-b2f9-6e0d8c3ad472',
    'feature-review',
    '2026-10-20T09:13:08',
    'First version.',
    ['features'],
    3994,
  ),
  listed(
    '4d7b2e90-1c56-4f83-9e0a-6b8c3d5f2a17',
    'forecast-backtesting',
    '2026-10-18T14:47:19',
    'Backtests a forecast on rolling windows.',
    ['forecasting'],
    4198,
  ),
]

const skillMd = `---
name: feature-review
description: Review a feature table for leakage and drift
---

# Feature review

1. List the columns and their sources.
2. Flag columns that use data from after the prediction time.
3. Compare the distribution of each column across time.
4. Report what you found on the task.
`

const checkLeakage = `import pandas as pd

def columns_after(df: pd.DataFrame, prediction_time: str) -> list[str]:
    """Columns whose latest value is later than the prediction time."""
    cutoff = pd.Timestamp(prediction_time)
    return [c for c in df.columns if df[c].dtype.kind == "M" and df[c].max() > cutoff]
`

const driftThresholds = `# Drift thresholds

| Statistic | Warn | Fail |
|---|---|---|
| PSI | 0.1 | 0.25 |
`

/** The members of the skill artifact and their bytes, as the bucket would return them. */
export const skillMembers: Record<string, string> = {
  'manifest.json': JSON.stringify({
    artifact_type: 'skill',
    variant: 'agent_skills',
    name: 'feature-review',
    description: 'Review a feature table for leakage and drift',
    version: null,
    producer_name: 'luml.ai',
    producer_version: '0.7.0',
    producer_tags: ['luml.ai::skill:v1'],
    payload: {},
  }),
  'skill/SKILL.md': skillMd,
  'skill/scripts/check_leakage.py': checkLeakage,
  'skill/references/drift-thresholds.md': driftThresholds,
}

export function fileIndex(members: Record<string, string>): Artifact['file_index'] {
  const encoder = new TextEncoder()
  let offset = 512
  return Object.fromEntries(
    Object.entries(members).map(([name, text]) => {
      const size = encoder.encode(text).byteLength
      const range: [number, number] = [offset, size]
      offset += Math.ceil(size / 512) * 512 + 512
      return [name, range]
    }),
  )
}

export const featureReviewDriftDetails: Artifact = {
  ...featureReviewDrift,
  manifest: JSON.parse(skillMembers['manifest.json']!),
  file_index: fileIndex(skillMembers),
  tracks: [
    {
      id: featureReviewTrack.id,
      name: featureReviewTrack.name,
      created_at: featureReviewTrack.created_at,
      updated_at: featureReviewTrack.created_at,
    },
  ],
  collection: { id: teamSkills.id, name: teamSkills.name },
}

export const featureReviewStages: TrackStage[] = ['Production', 'Staging'].map((name) => ({
  id: `track-${name.toLowerCase()}`,
  track_id: featureReviewTrack.id,
  name,
  is_used: true,
  created_at: '2026-09-01T12:00:00Z',
  updated_at: null,
}))

/** The versions of feature-review in the orbit's track: the artifacts of team-skills. */
export const featureReviewEntries: TrackEntry[] = teamSkillsArtifacts
  .filter((artifact) => artifact.name.startsWith('feature-review'))
  .map((artifact, index, list) => {
    const stage = [featureReviewStages[1], featureReviewStages[0]][index]
    return {
      id: artifact.id,
      track_id: featureReviewTrack.id,
      artifact_id: artifact.id,
      artifact_collection_id: teamSkills.id,
      version: list.length - index,
      stage_id: stage?.id ?? null,
      added_by: 'Maya Chen',
      created_at: artifact.created_at,
      updated_at: null,
      artifact_name: artifact.name,
      artifact_description: artifact.description,
      stage_name: stage?.name ?? null,
    }
  })
