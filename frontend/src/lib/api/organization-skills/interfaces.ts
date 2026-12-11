import type { Artifact, CreateArtifactResponse } from '../artifacts/interfaces'
import type { AgentCharacter, AgentColor } from '../agents/interfaces'
import type { TrackStage } from '../orbit-tracks/interfaces'

/** The skills of the organization, or with `agentId` the own skills of that agent. */
export interface SkillScope {
  organizationId: string
  agentId?: string
}

/** An active agent that has a skill, and the version it gets. */
export interface SkillAgent {
  agent_id: string
  name: string
  character: AgentCharacter
  color: AgentColor
  /** The followed stage; null when pinned. */
  stage_id: string | null
  stage_name: string | null
  /** The version the agent gets now. */
  version_id: string | null
  version: number | null
  created_at: string
}

export interface Skill {
  id: string
  name: string
  description: string | null
  created_at: string
  updated_at: string
  total_versions: number
  /** The latest uploaded version. */
  latest_version: number | null
  stages: TrackStage[]
  agents: SkillAgent[]
}

export interface SkillVersion {
  id: string
  skill_id: string
  version: number
  stage_id: string | null
  stage_name: string | null
  added_by: string
  created_at: string
  artifact: Artifact
  used_by: SkillAgent[]
}

export type SkillUploadDetails = CreateArtifactResponse['upload_details']

export interface SkillCreated {
  skill: Skill
  version: SkillVersion
  upload_details: SkillUploadDetails
}

export interface SkillVersionCreated {
  version: SkillVersion
  upload_details: SkillUploadDetails
}

export interface AgentSkill {
  skill_id: string
  name: string
  description: string | null
  stage_id: string | null
  stage_name: string | null
  version_id: string | null
  version: number | null
  created_at: string
}

/** The artifact being added, as an orbit Registry artifact is created. */
export interface SkillArtifactIn {
  file_name: string
  file_hash: string
  file_index: Record<string, [number, number]>
  manifest: Record<string, unknown>
  size: number
  extra_values: Record<string, never>
  type: 'skill'
}

/** Follow a stage or pin a version; neither keeps or defaults. */
export interface SkillVersionChoice {
  stage_id?: string | null
  version_id?: string | null
}

export interface SkillAgentIn extends SkillVersionChoice {
  agent_id: string
}

export interface SkillUpdateIn {
  stages?: { id?: string; name: string }[]
  expected_stage_ids?: string[]
  agents?: SkillAgentIn[]
}

export interface SkillVersionUpdateIn {
  status?: 'uploaded' | 'upload_failed'
  stage_id?: string | null
}

export interface AgentSkillIn extends SkillVersionChoice {
  skill_id: string
}
