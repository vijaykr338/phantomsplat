// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import fc from 'fast-check'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GroundTruthAnnotation } from '../ground-truth/types'
import { SceneExplorer } from './SceneExplorer'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const CONTENT_ID = 'scene-explorer-content'

function annotation(id: string, label: string): GroundTruthAnnotation {
  return {
    id,
    label,
    sourceCorners: [],
    min: [0, 0, 0],
    max: [1, 1, 1],
    center: [0.5, 0.5, 0.5],
    bottomCenter: [0.5, 0, 0.5],
    dimensions: [1, 1, 1],
  }
}

interface ExplorerState {
  annotations: GroundTruthAnnotation[]
  loading: boolean
  error: string | null
}

const STATES: Record<string, ExplorerState> = {
  populated: { annotations: [annotation('1', 'table'), annotation('2', 'chair')], loading: false, error: null },
  loading: { annotations: [], loading: true, error: null },
  error: { annotations: [], loading: false, error: 'boom' },
  empty: { annotations: [], loading: false, error: null },
}

let container: HTMLDivElement
let root: Root

function elementFor(
  collapsed: boolean,
  onToggleCollapsed: () => void,
  state: ExplorerState = STATES.populated,
) {
  return (
    <SceneExplorer
      {...state}
      selectedId={null}
      onSelect={() => {}}
      onFocus={() => {}}
      collapsed={collapsed}
      onToggleCollapsed={onToggleCollapsed}
    />
  )
}

function render(collapsed: boolean, onToggleCollapsed: () => void = () => {}, state?: ExplorerState) {
  act(() => {
    root.render(elementFor(collapsed, onToggleCollapsed, state))
  })
}

function toggle(): HTMLButtonElement {
  const button = container.querySelector<HTMLButtonElement>('button.explorer-toggle')
  if (button === null) throw new Error('Explorer toggle not found')
  return button
}

function content(): HTMLElement {
  const wrapper = container.querySelector<HTMLElement>(`#${CONTENT_ID}`)
  if (wrapper === null) throw new Error('Content wrapper not found')
  return wrapper
}

beforeEach(() => {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(() => {
  act(() => root.unmount())
  container.remove()
})

describe('SceneExplorer toggle', () => {
  it('Property 8: aria-expanded and aria-label correspond to collapsed', () => {
    // **Validates: Requirements 8.2, 8.3, 9.5**
    fc.assert(
      fc.property(
        fc.boolean(),
        fc.constantFrom(...Object.keys(STATES)),
        (collapsed, stateName) => {
          render(collapsed, () => {}, STATES[stateName])
          const button = toggle()
          expect(button.getAttribute('aria-expanded')).toBe(String(!collapsed))
          expect(button.getAttribute('aria-label')).toBe(
            collapsed ? 'Expand Scene Explorer' : 'Collapse Scene Explorer',
          )
        },
      ),
      { numRuns: 50 },
    )
  })

  it('shows the expected aria values in both states', () => {
    render(false)
    expect(toggle().getAttribute('aria-expanded')).toBe('true')
    expect(toggle().getAttribute('aria-label')).toBe('Collapse Scene Explorer')
    render(true)
    expect(toggle().getAttribute('aria-expanded')).toBe('false')
    expect(toggle().getAttribute('aria-label')).toBe('Expand Scene Explorer')
  })

  it('is a button with type="button" (8.1)', () => {
    render(false)
    expect(toggle().tagName).toBe('BUTTON')
    expect(toggle().getAttribute('type')).toBe('button')
  })

  it('aria-controls equals the content wrapper id (8.4)', () => {
    for (const collapsed of [false, true]) {
      render(collapsed)
      expect(toggle().getAttribute('aria-controls')).toBe(CONTENT_ID)
      expect(content().id).toBe(CONTENT_ID)
    }
  })

  it('calls onToggleCollapsed when clicked (8.5)', () => {
    const onToggle = vi.fn()
    render(false, onToggle)
    act(() => {
      toggle().click()
    })
    expect(onToggle).toHaveBeenCalledTimes(1)
  })

  it('keeps focus on the toggle after re-rendering with the flipped prop (8.6)', () => {
    let collapsed = false
    const onToggle = () => {
      collapsed = !collapsed
      root.render(elementFor(collapsed, onToggle))
    }
    render(collapsed, onToggle)
    const before = toggle()
    act(() => before.focus())
    expect(document.activeElement).toBe(before)

    act(() => {
      before.click()
    })
    expect(collapsed).toBe(true)
    expect(toggle().getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(toggle())
    expect(toggle()).toBe(before)

    act(() => {
      toggle().click()
    })
    expect(collapsed).toBe(false)
    expect(toggle().getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement).toBe(toggle())
  })

  it('sets hidden on the content wrapper exactly when collapsed (8.7)', () => {
    for (const stateName of Object.keys(STATES)) {
      render(false, () => {}, STATES[stateName])
      expect(content().hidden).toBe(false)
      expect(content().hasAttribute('hidden')).toBe(false)
      render(true, () => {}, STATES[stateName])
      expect(content().hidden).toBe(true)
      expect(content().hasAttribute('hidden')).toBe(true)
    }
  })
})
