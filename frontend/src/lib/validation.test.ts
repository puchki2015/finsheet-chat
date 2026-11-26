import { describe, expect, it } from 'vitest'

import { loginSchema, signupSchema } from './validation'

describe('loginSchema', () => {
  it('accepts a valid email and any non-empty password', () => {
    expect(loginSchema.safeParse({ email: 'a@b.co', password: 'x' }).success).toBe(true)
  })

  it('trims the email', () => {
    const parsed = loginSchema.parse({ email: '  a@b.co  ', password: 'x' })
    expect(parsed.email).toBe('a@b.co')
  })

  it('rejects a malformed email and an empty password', () => {
    const result = loginSchema.safeParse({ email: 'nope', password: '' })
    expect(result.success).toBe(false)
    if (!result.success) {
      const fields = result.error.issues.map((i) => i.path[0])
      expect(fields).toContain('email')
      expect(fields).toContain('password')
    }
  })
})

describe('signupSchema', () => {
  const base = { email: 'a@b.co', password: 'abcdefg1', confirmPassword: 'abcdefg1' }

  it('accepts a strong matching password', () => {
    expect(signupSchema.safeParse(base).success).toBe(true)
  })

  it.each([
    ['too short', 'abc1'],
    ['no digit', 'abcdefgh'],
    ['no letter', '12345678'],
  ])('rejects a password that is %s', (_label, password) => {
    expect(signupSchema.safeParse({ ...base, password, confirmPassword: password }).success).toBe(false)
  })

  it('rejects mismatched confirmation and reports it on confirmPassword', () => {
    const result = signupSchema.safeParse({ ...base, confirmPassword: 'different1' })
    expect(result.success).toBe(false)
    if (!result.success) expect(result.error.issues[0]?.path).toEqual(['confirmPassword'])
  })
})
