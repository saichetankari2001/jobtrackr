// @vitest-environment node
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

// CloudFront Functions are plain scripts with a global `handler`, not modules, so load the file as-is.
type Request = { uri: string }
const source = readFileSync(new URL('./spa-rewrite.js', import.meta.url), 'utf8')
const handler = new Function(`${source}; return handler`)() as (event: { request: Request }) => Request

describe('SPA rewrite (CloudFront Function)', () => {
  it.each([
    ['/insights', '/index.html'],
    ['/', '/index.html'],
    ['/some/deep/link', '/index.html'],
    ['/assets/index-abc123.js', '/assets/index-abc123.js'],
    ['/favicon.svg', '/favicon.svg'],
  ])('%s → %s', (uri, expected) => {
    expect(handler({ request: { uri } }).uri).toBe(expected)
  })
})
