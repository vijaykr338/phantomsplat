export type StepStatus = 'pending' | 'active' | 'done' | 'error'

export interface LoadStep {
  id: string
  label: string
  status: StepStatus
  /** A short line under the label: what is happening, or what went wrong. */
  detail?: string
  /** 0..1 for a determinate bar, null for an indeterminate one, undefined for none. */
  progress?: number | null
}

interface LoadingScreenProps {
  title: string
  steps: LoadStep[]
  error?: string | null
  onRetry?: () => void
  onBack?: () => void
  /** Render over the viewer instead of the whole page. */
  overlay?: boolean
}

const ICONS: Record<StepStatus, string> = { pending: '·', active: '', done: '✓', error: '✕' }

/** The loading sequence: connect, fetch links, load the scene, load annotations, ready. Never a frozen-looking spinner. */
export function LoadingScreen({ title, steps, error, onRetry, onBack, overlay = false }: LoadingScreenProps) {
  return (
    <div className={`load-screen${overlay ? ' load-screen--overlay' : ''}`} role="status" aria-live="polite" aria-label={title}>
      <div className="load-screen__card">
        <div className="splash__wordmark">PhantomSplat</div>
        <p className="load-screen__title">{title}</p>
        <ol className="load-steps">
          {steps.map((step) => (
            <li key={step.id} className={`load-step load-step--${step.status}`}>
              <span className="load-step__icon" aria-hidden="true">
                {step.status === 'active' ? <span className="load-step__spinner" /> : ICONS[step.status]}
              </span>
              <span className="load-step__text">
                <span className="load-step__label">{step.label}</span>
                {step.detail && <span className="load-step__detail">{step.detail}</span>}
                {step.status === 'active' && step.progress !== undefined && (
                  <span className="load-bar" aria-hidden="true">
                    <span
                      className={`load-bar__fill${step.progress === null ? ' load-bar__fill--indeterminate' : ''}`}
                      style={step.progress === null ? undefined : { width: `${Math.round(step.progress * 100)}%` }}
                    />
                  </span>
                )}
              </span>
            </li>
          ))}
        </ol>
        {error && (
          <div className="load-screen__error" role="alert">
            <p>{error}</p>
            <div className="load-screen__actions">
              {onRetry && (
                <button type="button" className="btn primary" onClick={onRetry}>
                  Try again
                </button>
              )}
              {onBack && (
                <button type="button" className="btn" onClick={onBack}>
                  Back to scenes
                </button>
              )}
            </div>
          </div>
        )}
        {!error && onBack && (
          <button type="button" className="load-screen__cancel" onClick={onBack}>
            Cancel
          </button>
        )}
      </div>
    </div>
  )
}