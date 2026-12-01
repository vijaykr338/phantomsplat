import { describe, expect, it } from 'vitest'
import { parseHash, sceneHash } from './useSceneRoute'

describe('hash routes', () => {
  it('opens the library for an empty or unknown hash', () => {
    for (const hash of ['', '#', '#/', '#/elsewhere', '#/scene/', '#/scene']) {
      expect(parseHash(hash)).toEqual({ sceneId: null, demo: false })
    }
  })

  it('reads a scene id and the demo flag', () => {
    expect(parseHash('#/scene/0001_839920')).toEqual({ sceneId: '0001_839920', demo: false })
    expect(parseHash('#/scene/0001_839920?demo=1')).toEqual({ sceneId: '0001_839920', demo: true })
    expect(parseHash('#/scene/0001_839920?demo=0')).toEqual({ sceneId: '0001_839920', demo: false })
  })

  it('rejects ids that are not plain folder names (the backend would reject them too)', () => {
    for (const bad of ['#/scene/..', '#/scene/a%2Fb', '#/scene/a b', `#/scene/${'x'.repeat(65)}`, '#/scene/%E0%A4%A']) {
      expect(parseHash(bad).sceneId).toBeNull()
    }
  })

  it('round-trips through sceneHash', () => {
    for (const demo of [true, false]) {
      expect(parseHash(sceneHash('0007_840137', demo))).toEqual({ sceneId: '0007_840137', demo })
    }
  })
})