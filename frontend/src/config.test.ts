import { describe, expect, it } from 'vitest'
import { joinUrl, normaliseBaseUrl } from './config'

describe('backend URL configuration', () => {
  it('trims whitespace and trailing slashes from the configured base URL', () => {
    expect(normaliseBaseUrl(' https://api.example.com/ ')).toBe('https://api.example.com')
    expect(normaliseBaseUrl('https://api.example.com///')).toBe('https://api.example.com')
    expect(normaliseBaseUrl('http://localhost:8000')).toBe('http://localhost:8000')
  })

  it('treats a missing or blank value as "same origin" (the dev proxy)', () => {
    expect(normaliseBaseUrl(undefined)).toBe('')
    expect(normaliseBaseUrl('   ')).toBe('')
  })

  it('joins the base URL and a path with exactly one slash', () => {
    expect(joinUrl('https://api.example.com', '/api/scenes')).toBe('https://api.example.com/api/scenes')
    expect(joinUrl('https://api.example.com', 'health')).toBe('https://api.example.com/health')
    expect(joinUrl('', '/health')).toBe('/health')
  })
})