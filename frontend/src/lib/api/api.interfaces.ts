import type { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { OrganizationRoleEnum } from '@/components/organizations/organization.interfaces'
import type { OrganizationAgent } from './agents/interfaces'

export interface BaseDetailResponse {
  detail: string
}

export interface IPostSignupRequest {
  email: string
  password: string
  full_name?: string
  terms_version?: string
}

export interface ITerms {
  version: string
  terms_url: string
  privacy_policy_url: string
}

export interface IPostSignupResponse {
  detail: string
}

export interface IPostSignInRequest {
  email: string
  password: string
  grant_type?: string
  scope?: string
  client_id?: string
  client_secret?: string
}

export interface IPostSignInResponse {
  detail: string
  user_id: number
}

export interface IPostRefreshTokenRequest {
  refresh_token: string
}

export interface IPostRefreshTokenResponse {
  detail: string
}

export interface IPostChangePasswordRequest {
  current_password: string
  new_password: string
}

export interface IChangeEmailRequest {
  new_email: string
  current_password: string
}

export interface IPostChangePasswordResponse {
  detail: string
}

export type TDeleteAccountResponse = string

export interface IGetUserResponse {
  email: string
  full_name: string
  disabled: boolean
  auth_method: 'EMAIL' | 'GOOGLE' | 'MICROSOFT'
  photo: string
  id: string
  terms_acceptance_required?: boolean
  has_api_key: boolean
}

export interface IPostLogoutRequest {
  refresh_token: string
}

export type TPostLogoutResponse = {
  detail: string
}

export interface IUpdateUserRequest {
  full_name?: string
}

export interface IPostForgotPasswordRequest {
  email: string
}

export interface IPostForgotPasswordResponse {
  detail: string
}

export interface IGetGoogleLoginRequest {
  code: string
  state: string
}

export interface IGetMicrosoftLoginRequest {
  code: string
  state: string
}

export type TOAuthProvider = 'google' | 'microsoft'

export interface IOAuthSignUpPending {
  detail: string
  signup_token: string
  email: string
}

export interface IPostOAuthSignUpRequest {
  signup_token: string
  terms_version: string
}

export interface IResetPasswordRequest {
  reset_token: string
  new_password: string
}

export interface Organization {
  id: string
  name: string
  logo: string | null
  role: OrganizationRoleEnum
  created_at: Date
  updated_at: Date
  members_count: number
  permissions: OrganizationPermissions
}

export interface Invitation {
  id: string
  email: string
  role: OrganizationRoleEnum
  organization_id: string
  invited_by_user: Omit<IGetUserResponse, 'auth_method'>
  created_at: Date
  organization: Omit<Organization, 'role'>
}

export interface CreateOrganizationPayload {
  name: string
  logo?: string | null
}

export interface CreateOrganizationResponse {
  id: string
  name: string
  logo: string
  created_at: Date
  updated_at: Date
}

export interface OrganizationLimitUsage {
  name: string
  label: string
  used: number | null
  limit: number
}

export interface OrganizationDetails extends Omit<Organization, 'role'> {
  usage_limits: OrganizationLimitUsage[]
  invites: Omit<Invitation, 'organization'>[]
  members: Member[]
  orbits: Orbit[]
  members_limit: number
  orbits_limit: number
  total_orbits: number
  total_members: number
  members_by_role: Record<OrganizationRoleEnum, number>
  satellites_limit: number
  artifacts_limit: number
  managed_relay_sessions_limit: number
  own_relay_sessions_limit: number
  total_satellites: number
  total_artifacts: number
  /** The bucket that holds the organization's skills; null until chosen. */
  skills_bucket_secret_id?: string | null
}

export interface Member {
  id: string
  organization_id: string
  role: OrganizationRoleEnum
  user: Omit<IGetUserResponse, 'auth_method'>
  created_at: Date
  updated_at: Date | null
}

export interface UpdateMemberPayload {
  role: OrganizationRoleEnum
}

export interface CreateInvitePayload {
  email: string
  role: OrganizationRoleEnum
}

export interface Orbit {
  id: string
  name: string
  organization_id: string
  total_members: number
  created_at: Date
  updated_at: Date | null
  bucket_secret_id: string
  relay_id: string | null
  total_collections: number
  role: OrbitRoleEnum
  permissions: OrbitPermissions
  total_artifacts: number
}

export interface CreateOrbitPayload {
  name: string
  bucket_secret_id: string
  relay_id?: string | null
  agent_ids?: string[]
  members: {
    user_id: string
    role: OrbitRoleEnum
  }[]
  notify: boolean
}

export interface UpdateOrbitPayload {
  id: string
  name: string
  bucket_secret_id: string
  relay_id?: string | null
}

export interface AddMemberToOrbitPayload {
  user_id: string
  orbit_id: string
  role: OrbitRoleEnum
}

export interface OrbitDetails extends Orbit {
  members: OrbitMember[]
  agents: OrganizationAgent[]
}

export interface OrbitMember extends Omit<Member, 'organization_id' | 'role'> {
  orbit_id: string
  role: OrbitRoleEnum
}

export interface OrganizationPermissions {
  organization: [
    PermissionEnum.read,
    PermissionEnum.update,
    PermissionEnum.delete,
    PermissionEnum.leave,
  ]
  organization_user: Omit<PermissionEnum, PermissionEnum.deploy>
  organization_invite: Omit<PermissionEnum, PermissionEnum.update & PermissionEnum.deploy>
  billing: [PermissionEnum.read, PermissionEnum.update]
  orbit: PermissionEnum[]
  agent?: PermissionEnum[]
  relay?: PermissionEnum[]
  skill?: PermissionEnum[]
  agent_secret?: PermissionEnum[]
}

export interface OrbitPermissions {
  orbit: Omit<PermissionEnum, PermissionEnum.deploy>
  orbit_user?: PermissionEnum[]
  artifact: PermissionEnum
  collection: PermissionEnum
  track: PermissionEnum
  deployment?: PermissionEnum[]
  satellite?: PermissionEnum[]
  orbit_secret?: PermissionEnum[]
}

export enum PermissionEnum {
  list = 'list',
  read = 'read',
  create = 'create',
  update = 'update',
  delete = 'delete',
  deploy = 'deploy',
  leave = 'leave',
}

export type OwnershipTransferDetails = Record<string, unknown>

export interface OwnershipTransfer {
  email_delivery_failed?: boolean
  id: string
  organization_id: string
  organization_name: string
  recipient_email: string
  sender_email: string
  status: string
  created_at: string
  expires_at: string
}
