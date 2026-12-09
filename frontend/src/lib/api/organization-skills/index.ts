import type { AxiosInstance } from 'axios'
import qs from 'qs'
import type {
  AgentSkill,
  AgentSkillIn,
  Skill,
  SkillArtifactIn,
  SkillCreated,
  SkillUpdateIn,
  SkillVersion,
  SkillVersionChoice,
  SkillVersionCreated,
  SkillVersionUpdateIn,
} from './interfaces'

export class OrganizationSkillsApi {
  constructor(private api: AxiosInstance) {}

  private path(organizationId: string, rest = ''): string {
    return `/v1/organizations/${organizationId}/skills${rest}`
  }

  async setBucket(organizationId: string, bucketSecretId: string): Promise<void> {
    await this.api.put(this.path(organizationId, '/bucket'), { bucket_secret_id: bucketSecretId })
  }

  async list(organizationId: string): Promise<Skill[]> {
    const { data } = await this.api.get<Skill[]>(this.path(organizationId))
    return data
  }

  async create(organizationId: string, artifact: SkillArtifactIn): Promise<SkillCreated> {
    const { data } = await this.api.post<SkillCreated>(this.path(organizationId), artifact)
    return data
  }

  async get(organizationId: string, skillId: string): Promise<Skill> {
    const { data } = await this.api.get<Skill>(this.path(organizationId, `/${skillId}`))
    return data
  }

  async update(organizationId: string, skillId: string, payload: SkillUpdateIn): Promise<Skill> {
    const { data } = await this.api.patch<Skill>(this.path(organizationId, `/${skillId}`), payload)
    return data
  }

  async delete(organizationId: string, skillId: string): Promise<void> {
    await this.api.delete(this.path(organizationId, `/${skillId}`))
  }

  async listVersions(organizationId: string, skillId: string): Promise<SkillVersion[]> {
    const { data } = await this.api.get<SkillVersion[]>(
      this.path(organizationId, `/${skillId}/versions`),
    )
    return data
  }

  async createVersion(
    organizationId: string,
    skillId: string,
    artifact: SkillArtifactIn,
  ): Promise<SkillVersionCreated> {
    const { data } = await this.api.post<SkillVersionCreated>(
      this.path(organizationId, `/${skillId}/versions`),
      artifact,
    )
    return data
  }

  async getVersion(
    organizationId: string,
    skillId: string,
    versionId: string,
  ): Promise<SkillVersion> {
    const { data } = await this.api.get<SkillVersion>(
      this.path(organizationId, `/${skillId}/versions/${versionId}`),
    )
    return data
  }

  async updateVersion(
    organizationId: string,
    skillId: string,
    versionId: string,
    payload: SkillVersionUpdateIn,
  ): Promise<SkillVersion> {
    const { data } = await this.api.patch<SkillVersion>(
      this.path(organizationId, `/${skillId}/versions/${versionId}`),
      payload,
    )
    return data
  }

  async deleteVersions(organizationId: string, skillId: string, versionIds: string[]) {
    await this.api.delete(this.path(organizationId, `/${skillId}/versions`), {
      params: { version_ids: versionIds },
      paramsSerializer: (params) => qs.stringify(params, { arrayFormat: 'repeat' }),
    })
  }

  async getVersionDownloadUrl(
    organizationId: string,
    skillId: string,
    versionId: string,
  ): Promise<{ url: string }> {
    const { data } = await this.api.get<{ url: string }>(
      this.path(organizationId, `/${skillId}/versions/${versionId}/download-url`),
    )
    return data
  }

  private agentPath(organizationId: string, agentId: string, rest = ''): string {
    return `/v1/organizations/${organizationId}/agents/${agentId}/skills${rest}`
  }

  async listAgentSkills(organizationId: string, agentId: string): Promise<AgentSkill[]> {
    const { data } = await this.api.get<AgentSkill[]>(this.agentPath(organizationId, agentId))
    return data
  }

  async giveAgentSkills(
    organizationId: string,
    agentId: string,
    skills: AgentSkillIn[],
  ): Promise<AgentSkill[]> {
    const { data } = await this.api.post<AgentSkill[]>(this.agentPath(organizationId, agentId), {
      skills,
    })
    return data
  }

  async changeAgentSkill(
    organizationId: string,
    agentId: string,
    skillId: string,
    choice: SkillVersionChoice,
  ): Promise<AgentSkill> {
    const { data } = await this.api.patch<AgentSkill>(
      this.agentPath(organizationId, agentId, `/${skillId}`),
      choice,
    )
    return data
  }

  async takeAgentSkill(organizationId: string, agentId: string, skillId: string): Promise<void> {
    await this.api.delete(this.agentPath(organizationId, agentId, `/${skillId}`))
  }
}
