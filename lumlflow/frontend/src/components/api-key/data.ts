import z from 'zod'

export const API_KEY_SCHEMA = z
  .string({ message: 'API key cannot be empty' })
  .min(1, 'API key cannot be empty')
