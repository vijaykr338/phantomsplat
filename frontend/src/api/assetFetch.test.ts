import { afterEach, describe, expect, it, vi } from 'vitest'
import { AssetError, clearAssetCache, fetchAssetJson } from './assetFetch'

const ok = (body: unknown) => ({ ok: true, status: 200, json: () => Promise.resolve(body) }) as Response
const fail = (status: number) => ({ ok: false, status, json: () => Promise.resolve({}) }) as Response

afterEach(() => {
  clearAssetCache()
  vi.unstubAllGlobals()
})

describe('fetchAssetJson', () => {
  it('downloads a URL once even when two loaders ask at the same time (labels feed two loaders)', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(ok([{ ins_id: '1' }])))
    vi.stubGlobal('fetch', fetchMock)
    const [a, b] = await Promise.all([
      fetchAssetJson('https://storage.test/a/labels.json?sig=1', 'annotations'),
      fetchAssetJson('https://storage.test/a/labels.json?sig=1', 'annotations'),
    ])
    expect(a).toEqual(b)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('never serves one scene\'s data for another scene\'s URL', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(ok({ from: url }))))
    const first = await fetchAssetJson('https://storage.test/0001/labels.json?sig=1', 'a')
    const second = await fetchAssetJson('https://storage.test/0002/labels.json?sig=1', 'a')
    expect(first).toEqual({ from: 'https://storage.test/0001/labels.json?sig=1' })
    expect(second).toEqual({ from: 'https://storage.test/0002/labels.json?sig=1' })
  })

  it('does not cache a failure, so a retry really retries', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(fail(500)).mockResolvedValueOnce(ok({ fine: true }))
    vi.stubGlobal('fetch', fetchMock)
    await expect(fetchAssetJson('https://storage.test/x', 'file')).rejects.toBeInstanceOf(AssetError)
    await new Promise((resolve) => setTimeout(resolve, 0))
    await expect(fetchAssetJson('https://storage.test/x', 'file')).resolves.toEqual({ fine: true })
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('recognises an expired signed link (HTTP 403) so the caller can fetch a fresh one', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(fail(403)))
    const error = await fetchAssetJson('https://storage.test/expired', 'the annotations').catch((reason: unknown) => reason)
    expect(error).toBeInstanceOf(AssetError)
    expect((error as AssetError).expired).toBe(true)
    expect((error as AssetError).message).toContain('expired')
  })

  it('reports a missing file and a dropped connection as different problems', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(fail(404)))
    await expect(fetchAssetJson('https://storage.test/gone', 'the structure')).rejects.toMatchObject({ status: 404, expired: false })
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(fetchAssetJson('https://storage.test/offline', 'the structure')).rejects.toMatchObject({ status: null })
  })

  it('forgets everything when a scene is left', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(ok({ n: 1 })))
    vi.stubGlobal('fetch', fetchMock)
    await fetchAssetJson('https://storage.test/y', 'file')
    clearAssetCache()
    await fetchAssetJson('https://storage.test/y', 'file')
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
})