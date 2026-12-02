import { useMemo, useState, type ReactNode } from 'react'
import type { GroundTruthAnnotation } from '../ground-truth/types'
import { MANUAL_SWATCHES } from '../viewer/queryViz'

interface SceneExplorerProps {
  annotations: GroundTruthAnnotation[]
  selectedId: string | null
  loading: boolean
  error: string | null
  onSelect: (id: string) => void
  onFocus: (annotation: GroundTruthAnnotation) => void
  /** Manual colour per category label, drawn on that category's bounding boxes in the viewer. */
  categoryColors?: Readonly<Record<string, string>>
  onCategoryColor?: (label: string, color: string | null) => void
  /** Whether the explorer is collapsed to its slim rail. Owned by the viewer. */
  collapsed: boolean
  onToggleCollapsed: () => void
}

const CONTENT_ID = 'scene-explorer-content'

export function SceneExplorer(props: SceneExplorerProps) {
  const [search, setSearch] = useState('')
  const [label, setLabel] = useState('all')
  
  const uniqueLabels = useMemo(
    () => [...new Set(props.annotations.map((annotation) => annotation.label))].sort(),
    [props.annotations],
  )
  
  const filtered = useMemo(() => {
    if (props.loading || props.error !== null) {
      return []
    }
    return props.annotations.filter((annotation) =>
      (label === 'all' || annotation.label === label) &&
      `${annotation.label} ${annotation.id}`.toLowerCase().includes(search.toLowerCase()),
    )
  }, [props.annotations, props.loading, props.error, label, search])
  
  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const annotation of props.annotations) {
      counts[annotation.label] = (counts[annotation.label] || 0) + 1
    }
    return counts
  }, [props.annotations])
  
  const selectedAnnotation = useMemo(() => {
    return props.annotations.find((annotation) => annotation.id === props.selectedId)
  }, [props.annotations, props.selectedId])

  const { collapsed, onToggleCollapsed } = props
  const asideClass = `ground-truth-panel glass${collapsed ? ' ground-truth-panel--collapsed' : ''}`

  // One toggle element is rendered in every state, so keyboard focus stays on it across a toggle.
  const header = (title: ReactNode) => (
    <div className="panel-title">
      {!collapsed && title}
      <button
        type="button"
        className="explorer-toggle icon-btn"
        aria-expanded={!collapsed}
        aria-controls={CONTENT_ID}
        aria-label={collapsed ? 'Expand Scene Explorer' : 'Collapse Scene Explorer'}
        onClick={onToggleCollapsed}
      >
        {collapsed ? '»' : '«'}
      </button>
    </div>
  )

  const countedTitle = (
    <h2>Scene Explorer <span className="count">{props.annotations.length}</span></h2>
  )

  if (props.error !== null) {
    return (
      <aside className={asideClass}>
        {header(<h2>Scene Explorer</h2>)}
        <div id={CONTENT_ID} hidden={collapsed}>
          <div className="spatial-error">
            <strong>Error</strong>
            <p>{props.error}</p>
          </div>
        </div>
      </aside>
    )
  }

  if (props.loading) {
    return (
      <aside className={asideClass}>
        {header(countedTitle)}
        <div id={CONTENT_ID} hidden={collapsed}>
          <div className="ground-truth-list" style={{ opacity: 0.5 }}>
            {[1, 2, 3].map((i) => (
              <div key={i} className="ground-truth-row skeleton">
                <span>Loading...</span>
                <small>#{i}</small>
              </div>
            ))}
          </div>
        </div>
      </aside>
    )
  }

  if (props.annotations.length === 0) {
    return (
      <aside className={asideClass}>
        {header(<h2>Scene Explorer</h2>)}
        <div id={CONTENT_ID} hidden={collapsed}>
          <div className="empty-state">No objects loaded for this scene.</div>
        </div>
      </aside>
    )
  }

  return (
    <aside className={asideClass}>
      {header(countedTitle)}
      <div id={CONTENT_ID} hidden={collapsed}>
        {Object.keys(categoryCounts).length > 0 && (
          <ul className="category-summary" aria-label="Objects per category">
            {Object.entries(categoryCounts)
              .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
              .map(([cat, count]) => (
                <li key={cat}>
                  <button
                    type="button"
                    className={`tag${label === cat ? ' active' : ''}`}
                    onClick={() => setLabel(label === cat ? 'all' : cat)}
                    title={`Filter by ${cat}`}
                  >
                    {props.categoryColors?.[cat] && (
                      <span className="swatch-dot" style={{ background: props.categoryColors[cat] }} />
                    )}
                    {cat} <b>{count}</b>
                  </button>
                </li>
              ))}
          </ul>
        )}
        {props.onCategoryColor && label !== 'all' && (
          <div className="swatch-row" role="group" aria-label={`Colour for ${label}`}>
            <span>Colour {label}</span>
            {MANUAL_SWATCHES.map((color) => (
              <button
                key={color}
                type="button"
                className={`swatch${props.categoryColors?.[label] === color ? ' active' : ''}`}
                style={{ background: color }}
                aria-label={`Colour ${label} ${color}`}
                aria-pressed={props.categoryColors?.[label] === color}
                onClick={() => props.onCategoryColor?.(label, color)}
              />
            ))}
            <button
              type="button"
              className="swatch-reset"
              disabled={!props.categoryColors?.[label]}
              onClick={() => props.onCategoryColor?.(label, null)}
            >
              Reset
            </button>
          </div>
        )}
        <div className="ground-truth-filters">
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search label or ID"
            aria-label="Search objects"
          />
          <select value={label} onChange={(event) => setLabel(event.target.value)}>
            <option value="all">All categories</option>
            {uniqueLabels.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </div>
        <div className="ground-truth-list">
          {filtered.map((annotation) => (
            <button
              type="button"
              className={`ground-truth-row${annotation.id === props.selectedId ? ' selected' : ''}`}
              key={annotation.id}
              onClick={() => {
                props.onSelect(annotation.id)
                props.onFocus(annotation)
              }}
            >
              <span title={annotation.label}>{annotation.label}</span>
              <small>#{annotation.id}</small>
            </button>
          ))}
          {filtered.length === 0 && <p className="empty-state">No matching objects.</p>}
        </div>
        {selectedAnnotation && (
          <div className="ground-truth-details">
            <strong>{selectedAnnotation.label} · #{selectedAnnotation.id}</strong>
            <span>Centre: {selectedAnnotation.center.map((value) => value.toFixed(2)).join(', ')}</span>
            <span>Size: {selectedAnnotation.dimensions.map((value) => value.toFixed(2)).join(' × ')}</span>
          </div>
        )}
      </div>
    </aside>
  )
}
