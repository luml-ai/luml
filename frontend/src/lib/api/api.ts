import axios from 'axios'
import type { AxiosInstance } from 'axios'
import type {
  IGetUserResponse,
  IPostRefreshTokenResponse,
  IPostSignInRequest,
  IPostSignInResponse,
  IPostSignupRequest,
  IPostSignupResponse,
  ITerms,
  TDeleteAccountResponse,
  IPostChangePasswordResponse,
  IPostChangePasswordRequest,
  TPostLogoutResponse,
  IUpdateUserRequest,
  IChangeEmailRequest,
  IPostForgotPasswordRequest,
  IPostForgotPasswordResponse,
  IGetGoogleLoginRequest,
  IOAuthSignUpPending,
  IPostOAuthSignUpRequest,
  TOAuthProvider,
  IResetPasswordRequest,
  Organization,
  Invitation,
  CreateOrganizationPayload,
  CreateOrganizationResponse,
  OrganizationDetails,
  Member,
  OwnershipTransfer,
  OwnershipTransferDetails,
  UpdateMemberPayload,
  BaseDetailResponse,
  CreateInvitePayload,
  CreateOrbitPayload,
  Orbit,
  AddMemberToOrbitPayload,
  OrbitDetails,
  OrbitMember,
  UpdateOrbitPayload,
  IGetMicrosoftLoginRequest,
} from './api.interfaces'
import { installInterceptors } from './api.interceptors'
import type { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { BucketSecretsApi } from './bucket-secrets'
import { OrbitCollectionsApi } from './orbit-collections'
import { ArtifactsApi } from './artifacts'
import { ApiKeysApi } from './api-keys'
import { SatellitesApi } from './satellites'
import { OrbitSecretsApi } from './orbit-secrets'
import { DeploymentsApi } from './deployments'
import { MonitoringApi } from './monitoring'
import { OrbitTracksApi } from './orbit-tracks'
import { LineageApi } from './lineage'
import { LiveSessionsApi } from './live-sessions'
import { RelaysApi } from './relays'
import { AgentsApi } from './agents'
import { FlowsApi } from './flows'
import { OrganizationSkillsApi } from './organization-skills'
import { AgentSecretsApi } from './agent-secrets'

export class ApiClass {
  private api: AxiosInstance
  public bucketSecrets: BucketSecretsApi
  public orbitCollections: OrbitCollectionsApi
  public artifacts: ArtifactsApi
  public apiKeys: ApiKeysApi
  public satellites: SatellitesApi
  public orbitSecrets: OrbitSecretsApi
  public deployments: DeploymentsApi
  public monitoring: MonitoringApi
  public orbitTracks: OrbitTracksApi
  public lineage: LineageApi
  public liveSessions: LiveSessionsApi
  public relays: RelaysApi
  public agents: AgentsApi
  public flows: FlowsApi
  public organizationSkills: OrganizationSkillsApi
  public agentSecrets: AgentSecretsApi

  constructor() {
    this.api = axios.create({
      baseURL: import.meta.env.VITE_API_URL,
      timeout: 10000,
      withCredentials: true,
    })

    installInterceptors(this.api)

    this.bucketSecrets = new BucketSecretsApi(this.api)
    this.orbitCollections = new OrbitCollectionsApi(this.api)
    this.artifacts = new ArtifactsApi(this.api)
    this.apiKeys = new ApiKeysApi(this.api)
    this.satellites = new SatellitesApi(this.api)
    this.orbitSecrets = new OrbitSecretsApi(this.api)
    this.deployments = new DeploymentsApi(this.api)
    this.monitoring = new MonitoringApi(this.api)
    this.orbitTracks = new OrbitTracksApi(this.api)
    this.lineage = new LineageApi(this.api)
    this.liveSessions = new LiveSessionsApi(this.api)
    this.relays = new RelaysApi(this.api)
    this.agents = new AgentsApi(this.api)
    this.flows = new FlowsApi(this.api)
    this.organizationSkills = new OrganizationSkillsApi(this.api)
    this.agentSecrets = new AgentSecretsApi(this.api)
  }

  public async signUp(data: IPostSignupRequest): Promise<IPostSignupResponse> {
    const { data: responseData } = await this.api.post('/v1/auth/signup', data, {
      skipInterceptors: true,
    })

    return responseData
  }

  public async getTerms(): Promise<ITerms | null> {
    const { data } = await this.api.get('/v1/auth/terms', { skipInterceptors: true })

    return data
  }

  public async acceptTerms(version: string): Promise<void> {
    await this.api.post('/v1/auth/terms/accept', { version })
  }

  public async signIn(data: IPostSignInRequest): Promise<IPostSignInResponse> {
    const { data: responseData } = await this.api.post('/v1/auth/signin', data, {
      skipInterceptors: true,
    })

    return responseData
  }

  public async googleLogin(
    params: IGetGoogleLoginRequest,
  ): Promise<IPostSignInResponse | IOAuthSignUpPending> {
    const { data } = await this.api.get('/v1/auth/google/callback', {
      skipInterceptors: true,
      params,
    })

    return data
  }

  public async microsoftLogin(
    params: IGetMicrosoftLoginRequest,
  ): Promise<IPostSignInResponse | IOAuthSignUpPending> {
    const { data } = await this.api.get('/v1/auth/microsoft/callback', {
      skipInterceptors: true,
      params,
    })

    return data
  }

  public async oauthSignUp(
    provider: TOAuthProvider,
    data: IPostOAuthSignUpRequest,
  ): Promise<IPostSignInResponse> {
    const { data: responseData } = await this.api.post(
      `/v1/auth/${provider}/callback/signup`,
      data,
      { skipInterceptors: true },
    )

    return responseData
  }

  public async refreshToken(): Promise<IPostRefreshTokenResponse> {
    const { data: responseData } = await this.api.post(
      '/v1/auth/refresh',
      {},
      {
        skipInterceptors: true,
      },
    )

    return responseData
  }

  public async forgotPassword(
    data: IPostForgotPasswordRequest,
  ): Promise<IPostForgotPasswordResponse> {
    const { data: responseData } = await this.api.post('/v1/auth/forgot-password', data, {
      skipInterceptors: true,
    })

    return responseData
  }

  public async getMe(): Promise<IGetUserResponse> {
    const { data: responseData } = await this.api.get('/v1/auth/users/me', {
      sessionCheck: true,
    })

    return responseData
  }

  public async changePassword(
    data: IPostChangePasswordRequest,
  ): Promise<IPostChangePasswordResponse> {
    const { data: responseData } = await this.api.post('/v1/auth/change-password', data)

    return responseData
  }

  public async changeEmail(data: IChangeEmailRequest): Promise<BaseDetailResponse> {
    const { data: responseData } = await this.api.post('/v1/auth/change-email', data)
    return responseData
  }

  public async updateUser(data: IUpdateUserRequest): Promise<IPostChangePasswordResponse> {
    const { data: responseData } = await this.api.patch('/v1/auth/users/me', data)

    return responseData
  }

  public async deleteUser(): Promise<TDeleteAccountResponse> {
    const { data: responseData } = await this.api.delete('/v1/auth/users/me')

    return responseData
  }

  public async logout(): Promise<TPostLogoutResponse> {
    const { data: responseData } = await this.api.post(
      '/v1/auth/logout',
      {},
      { skipInterceptors: true },
    )
    return responseData
  }

  public async resetPassword(data: IResetPasswordRequest) {
    await this.api.post('/v1/auth/reset-password', data)
  }

  public async getInvitations() {
    const { data: responseData } = await this.api.get<Invitation[]>('/v1/users/me/invitations')
    return responseData
  }

  public async createInvite(organizationId: string, data: CreateInvitePayload) {
    const { data: responseData } = await this.api.post<Invitation>(
      `/v1/organizations/${organizationId}/invitations`,
      data,
    )
    return responseData
  }

  public async acceptInvitation(inviteId: string) {
    await this.api.post(`/v1/users/me/invitations/${inviteId}/accept`)
  }

  public async rejectInvitation(inviteId: string) {
    await this.api.post(`/v1/users/me/invitations/${inviteId}/reject`)
  }

  public async cancelInvitation(organizationId: string, inviteId: string) {
    await this.api.delete(`/v1/organizations/${organizationId}/invitations/${inviteId}`)
  }

  public async getOrganizations() {
    const { data: responseData } = await this.api.get<Organization[]>('/v1/users/me/organizations')
    return responseData
  }

  public async createOrganization(data: CreateOrganizationPayload) {
    const { data: responseData } = await this.api.post<CreateOrganizationResponse>(
      '/v1/organizations',
      data,
    )
    return responseData
  }

  public async updateOrganization(organizationId: string, data: CreateOrganizationPayload) {
    const { data: responseData } = await this.api.patch<OrganizationDetails>(
      `/v1/organizations/${organizationId}`,
      data,
    )
    return responseData
  }

  public async deleteOrganization(organizationId: string) {
    await this.api.delete(`/v1/organizations/${organizationId}`)
  }

  public async leaveOrganization(organizationId: string) {
    await this.api.delete(`/v1/organizations/${organizationId}/leave`)
  }

  public async getOrganization(id: string) {
    const { data: responseData } = await this.api.get<OrganizationDetails>(
      `/v1/organizations/${id}`,
    )
    return responseData
  }

  public async getOrganizationMembers(organizationId: string) {
    const { data: responseData } = await this.api.get<Member[]>(
      `/v1/organizations/${organizationId}/members`,
    )
    return responseData
  }

  public async requestOrganizationOwnership(
    organizationId: string,
    memberId: string,
    details: OwnershipTransferDetails = {},
  ) {
    const { data: responseData } = await this.api.post<OwnershipTransfer>(
      `/v1/organizations/${organizationId}/ownership-transfers`,
      { ...details, member_id: memberId },
    )
    return responseData
  }

  public async getPendingOwnershipTransfer(organizationId: string) {
    const { data } = await this.api.get<OwnershipTransfer | null>(
      `/v1/organizations/${organizationId}/ownership-transfers/pending`,
    )
    return data
  }

  public async cancelOwnershipTransfer(organizationId: string, transferId: string) {
    await this.api.post(
      `/v1/organizations/${organizationId}/ownership-transfers/${transferId}/cancel`,
    )
  }

  public async getOwnershipTransfers() {
    const { data } = await this.api.get<OwnershipTransfer[]>(
      '/v1/users/me/invitations/ownership-transfers',
    )
    return data
  }

  public async respondToOwnershipTransfer(
    transfer: OwnershipTransfer,
    action: 'accept' | 'decline',
  ) {
    const { data } = await this.api.post<OwnershipTransfer>(
      `/v1/users/me/invitations/ownership-transfers/${transfer.organization_id}/${transfer.id}/${action}`,
    )
    return data
  }

  public async readOwnershipTransferNotices(organizationId: string) {
    const { data } = await this.api.post<OwnershipTransfer[]>(
      `/v1/organizations/${organizationId}/ownership-transfer-notices/read`,
    )
    return data
  }

  public async updateOrganizationMember(
    organizationId: string,
    memberId: string,
    data: UpdateMemberPayload,
  ) {
    const { data: responseData } = await this.api.patch<Member>(
      `/v1/organizations/${organizationId}/members/${memberId}`,
      data,
    )
    return responseData
  }

  public async deleteMemberFormOrganization(organizationId: string, memberId: string) {
    const { data: responseData } = await this.api.delete<BaseDetailResponse>(
      `/v1/organizations/${organizationId}/members/${memberId}`,
    )
    return responseData
  }

  public async getOrganizationOrbits(organizationId: string) {
    const { data: responseData } = await this.api.get<Orbit[]>(
      `/v1/organizations/${organizationId}/orbits`,
    )
    return responseData
  }

  public async createOrbit(organization_id: string, data: CreateOrbitPayload) {
    const { data: responseData } = await this.api.post<Orbit>(
      `/v1/organizations/${organization_id}/orbits`,
      data,
    )
    return responseData
  }

  public async getOrbitDetails(organizationId: string, orbitId: string) {
    const { data: responseData } = await this.api.get<OrbitDetails>(
      `/v1/organizations/${organizationId}/orbits/${orbitId}`,
    )
    return responseData
  }

  public async updateOrbit(organizationId: string, data: UpdateOrbitPayload) {
    const { data: responseData } = await this.api.patch<Orbit>(
      `/v1/organizations/${organizationId}/orbits/${data.id}`,
      data,
    )
    return responseData
  }

  public async deleteOrbit(organizationId: string, orbitId: string) {
    const { data: responseData } = await this.api.delete<BaseDetailResponse>(
      `/v1/organizations/${organizationId}/orbits/${orbitId}`,
    )
    return responseData
  }

  public async getOrbitMembers(organizationId: string, orbitId: string) {
    const { data: responseData } = await this.api.get<OrbitMember>(
      `/v1/organizations/${organizationId}/orbits/${orbitId}/members`,
    )
    return responseData
  }

  public async addMemberToOrbit(organizationId: string, data: AddMemberToOrbitPayload) {
    const { data: responseData } = await this.api.post<OrbitMember>(
      `/v1/organizations/${organizationId}/orbits/${data.orbit_id}/members`,
      data,
    )
    return responseData
  }

  public async updateOrbitMember(
    organizationId: string,
    orbitId: string,
    data: { id: string; role: OrbitRoleEnum },
  ) {
    const { data: responseData } = await this.api.patch<OrbitMember>(
      `/v1/organizations/${organizationId}/orbits/${orbitId}/members/${data.id}`,
      data,
    )
    return responseData
  }

  public async deleteOrbitMember(organizationId: string, orbitId: string, memberId: string) {
    const { data: responseData } = await this.api.delete<BaseDetailResponse>(
      `/v1/organizations/${organizationId}/orbits/${orbitId}/members/${memberId}`,
    )
    return responseData
  }
}
