import { z } from 'zod'
import type { Orbit } from '@/lib/api/api.interfaces'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'

export const tagsSchema = z.array(z.string().max(64)).max(50)
const passwordLengthMessage = 'Password must be between 8 and 128 characters'
const passwordSchema = z
  .string()
  .min(8, { message: passwordLengthMessage })
  .max(128, { message: passwordLengthMessage })

export const signInSchema = z.object({
  email: z.string().email({ message: 'Email is incorrect' }),
  password: passwordSchema,
})

export const signUpSchema = z.object({
  username: z.string().min(3, { message: 'Username is required.' }),
  email: z.string().email('Email incorrect'),
  password: passwordSchema,
})

export const forgotPasswordSchema = z.object({
  email: z.string().email({ message: 'Email is incorrect' }).max(254),
})

export const resetPasswordSchema = z
  .object({
    password: passwordSchema,
    password_confirm: passwordSchema,
  })
  .refine((data) => data.password === data.password_confirm, {
    message: 'Passwords must match',
    path: ['password_confirm'],
  })

export const userSettingSchema = z.object({
  username: z.string().min(3, { message: 'Name must be more 3 characters' }),
})

export const userChangeEmailSchema = z.object({
  new_email: z.string().trim().email({ message: 'Email is incorrect' }).max(254),
  current_password: passwordSchema,
})

export const userChangePasswordSchema = z
  .object({
    current_password: passwordSchema,
    new_password: passwordSchema,
    confirmPassword: passwordSchema,
  })
  .refine((data) => data.new_password === data.confirmPassword, {
    message: 'Passwords must match',
    path: ['confirmPassword'],
  })

export const orbitCreatorSchema = (orbitsList: Orbit[]) =>
  z.object({
    name: z
      .string()
      .min(1)
      .max(100)
      .refine((val) => !orbitsList.find((orbit) => orbit.name === val), {
        message: 'An Orbit with this name already exists',
      }),
    members: z.array(
      z.object({
        user_id: z.string(),
        role: z.enum(OrbitRoleEnum),
      }),
    ),
    bucket_secret_id: z.string(),
    relay_id: z.string().nullable(),
    notify: z.boolean(),
  })

export const createSecretSchema = z.object({
  name: z.string().trim().min(1, 'Name is required').max(255),
  value: z.string().trim().min(1, 'Secret value is required').max(8192),
  tags: tagsSchema.optional().default([]),
})

export const updateSecretSchema = z.object({
  name: z.string().max(255).optional(),
  value: z.string().trim().max(8192).optional(),
  tags: tagsSchema.optional().default([]),
})
