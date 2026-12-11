import type { AxiosInstance } from 'axios'
import type {
  GivenSecret,
  OrganizationSecret,
  OrganizationSecretCreateIn,
  OrganizationSecretUpdateIn,
  OwnSecret,
  SecretCreateIn,
  SecretUpdateIn,
} from './interfaces'

export class AgentSecretsApi {
  constructor(private api: AxiosInstance) {}

  private path(organizationId: string, rest = ''): string {
    return `/v1/organizations/${organizationId}/secrets${rest}`
  }

  private agentPath(organizationId: string, agentId: string, rest: string): string {
    return `/v1/organizations/${organizationId}/agents/${agentId}${rest}`
  }

  async list(organizationId: string): Promise<OrganizationSecret[]> {
    const { data } = await this.api.get<OrganizationSecret[]>(this.path(organizationId))
    return data
  }

  async create(
    organizationId: string,
    payload: OrganizationSecretCreateIn,
  ): Promise<OrganizationSecret> {
    const { data } = await this.api.post<OrganizationSecret>(this.path(organizationId), payload)
    return data
  }

  async get(organizationId: string, secretId: string): Promise<OrganizationSecret> {
    const { data } = await this.api.get<OrganizationSecret>(
      this.path(organizationId, `/${secretId}`),
    )
    return data
  }

  async update(
    organizationId: string,
    secretId: string,
    payload: OrganizationSecretUpdateIn,
  ): Promise<OrganizationSecret> {
    const { data } = await this.api.patch<OrganizationSecret>(
      this.path(organizationId, `/${secretId}`),
      payload,
    )
    return data
  }

  async delete(organizationId: string, secretId: string): Promise<void> {
    await this.api.delete(this.path(organizationId, `/${secretId}`))
  }

  async listGiven(organizationId: string, agentId: string): Promise<GivenSecret[]> {
    const { data } = await this.api.get<GivenSecret[]>(
      this.agentPath(organizationId, agentId, '/secrets'),
    )
    return data
  }

  async give(organizationId: string, agentId: string, secretIds: string[]): Promise<GivenSecret[]> {
    const { data } = await this.api.post<GivenSecret[]>(
      this.agentPath(organizationId, agentId, '/secrets'),
      { secret_ids: secretIds },
    )
    return data
  }

  async take(organizationId: string, agentId: string, secretId: string): Promise<void> {
    await this.api.delete(this.agentPath(organizationId, agentId, `/secrets/${secretId}`))
  }

  async listOwn(organizationId: string, agentId: string): Promise<OwnSecret[]> {
    const { data } = await this.api.get<OwnSecret[]>(
      this.agentPath(organizationId, agentId, '/own-secrets'),
    )
    return data
  }

  async createOwn(
    organizationId: string,
    agentId: string,
    payload: SecretCreateIn,
  ): Promise<OwnSecret> {
    const { data } = await this.api.post<OwnSecret>(
      this.agentPath(organizationId, agentId, '/own-secrets'),
      payload,
    )
    return data
  }

  async updateOwn(
    organizationId: string,
    agentId: string,
    secretId: string,
    payload: SecretUpdateIn,
  ): Promise<OwnSecret> {
    const { data } = await this.api.patch<OwnSecret>(
      this.agentPath(organizationId, agentId, `/own-secrets/${secretId}`),
      payload,
    )
    return data
  }

  async deleteOwn(organizationId: string, agentId: string, secretId: string): Promise<void> {
    await this.api.delete(this.agentPath(organizationId, agentId, `/own-secrets/${secretId}`))
  }
}
