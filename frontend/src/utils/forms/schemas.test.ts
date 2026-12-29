import { describe, expect, it } from 'vitest'
import {
  resetPasswordSchema,
  signInSchema,
  signUpSchema,
  userChangePasswordSchema,
} from './schemas'

const validPassword = 'a'.repeat(8)
const rangeMessage = 'Password must be between 8 and 128 characters'

describe.each([
  {
    name: 'sign in',
    schema: signInSchema,
    values: { email: 'user@example.com', password: validPassword },
    fields: ['password'],
  },
  {
    name: 'sign up',
    schema: signUpSchema,
    values: { username: 'Test User', email: 'user@example.com', password: validPassword },
    fields: ['password'],
  },
  {
    name: 'reset password',
    schema: resetPasswordSchema,
    values: { password: validPassword, password_confirm: validPassword },
    fields: ['password', 'password_confirm'],
  },
  {
    name: 'change password',
    schema: userChangePasswordSchema,
    values: {
      current_password: validPassword,
      new_password: validPassword,
      confirmPassword: validPassword,
    },
    fields: ['current_password', 'new_password', 'confirmPassword'],
  },
])('$name password validation', ({ schema, values, fields }) => {
  it.each([8, 128])('accepts matching passwords of length %i', (length) => {
    const passwords = Object.fromEntries(fields.map((field) => [field, 'a'.repeat(length)]))
    const result = schema.safeParse({ ...values, ...passwords })

    expect(result.success).toBe(true)
  })

  describe.each(fields)('%s', (field) => {
    it.each([0, 7, 129])('rejects length %i with the allowed range', (length) => {
      const result = schema.safeParse({ ...values, [field]: 'a'.repeat(length) })

      expect(result.error?.issues).toEqual(
        expect.arrayContaining([expect.objectContaining({ path: [field], message: rangeMessage })]),
      )
    })
  })
})

it.each([
  {
    schema: resetPasswordSchema,
    values: { password: validPassword, password_confirm: 'different-password' },
    field: 'password_confirm',
  },
  {
    schema: userChangePasswordSchema,
    values: {
      current_password: validPassword,
      new_password: validPassword,
      confirmPassword: 'different-password',
    },
    field: 'confirmPassword',
  },
])('requires matching confirmation in $field', ({ schema, values, field }) => {
  const result = schema.safeParse(values)

  expect(result.error?.issues).toEqual([
    expect.objectContaining({ path: [field], message: 'Passwords must match' }),
  ])
})
