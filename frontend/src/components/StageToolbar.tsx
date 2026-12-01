import type { GaussianStatus } from '../hooks/useGaussianHighlights'

interface StageToolbarProps {
  splatGlow: boolean
  splatGlowStatus: GaussianStatus
  splatGlowDetail: string | null
  highlightedSplats: number
  splatGlowTruncated: boolean
  onToggleSplatGlow: () => void
  showBoxes: boolean
  showLabels: boolean
  showLasers: boolean
  hasHighlights: boolean
  onToggleBoxes: () => void
  onToggleLabels: () => void
  onToggleLasers: () => void
  onClearHighlights: () => void
}

function splatGlowTitle(props: StageToolbarProps): string {
  switch (props.splatGlowStatus) {
    case 'unavailable':
      return `Splat highlighting is unavailable: ${props.splatGlowDetail ?? 'unknown reason'}`
    case 'indexing':
      return 'Working out which splats belong to which object (once per scene)'
    case 'waiting':
      return 'Splat highlighting starts once the scene and its objects have loaded'
    case 'off':
      return 'Tint the splats of highlighted objects (off: boxes only)'
    default: {
      const tinted = props.highlightedSplats > 0 ? ` ${props.highlightedSplats.toLocaleString()} splats tinted${props.splatGlowTruncated ? ' (very large selection, cut short)' : ''}.` : ''
      return `Tint the splats of highlighted objects. A splat belongs to the smallest annotation box that contains its centre.${tinted}`
    }
  }
}

/** Viewer display controls. Each button does exactly what its label says; none of them query anything. */
export function StageToolbar(props: StageToolbarProps) {
  return (
    <div className="stage-toolbar" role="toolbar" aria-label="Viewer display controls">
      <button
        type="button"
        className={`tool-btn${props.showBoxes ? ' on' : ''}`}
        aria-pressed={props.showBoxes}
        onClick={props.onToggleBoxes}
        title="Show every object's bounding box (B)"
      >
        X-Ray <kbd>B</kbd>
      </button>
      <button
        type="button"
        className={`tool-btn${props.showLabels ? ' on' : ''}`}
        aria-pressed={props.showLabels}
        onClick={props.onToggleLabels}
        title="Name labels on selected and highlighted objects"
      >
        Labels
      </button>
      <button
        type="button"
        className={`tool-btn${props.showLasers ? ' on' : ''}`}
        aria-pressed={props.showLasers}
        onClick={props.onToggleLasers}
        title="Relationship lines from the last answer"
      >
        Lasers
      </button>
      <button
        type="button"
        className={`tool-btn${props.splatGlow && props.splatGlowStatus === 'ready' ? ' on' : ''}`}
        aria-pressed={props.splatGlow}
        disabled={props.splatGlowStatus === 'unavailable'}
        onClick={props.onToggleSplatGlow}
        title={splatGlowTitle(props)}
      >
        {props.splatGlowStatus === 'indexing' ? 'Splats: indexing…' : props.splatGlowStatus === 'unavailable' ? 'Splats: unavailable' : 'Splat glow'}
      </button>
      <button
        type="button"
        className="tool-btn"
        onClick={props.onClearHighlights}
        disabled={!props.hasHighlights}
        title="Clear the highlights and lines from the last answer"
      >
        Clear
      </button>
    </div>
  )
}