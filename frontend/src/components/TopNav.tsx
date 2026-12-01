interface TopNavProps {
  sceneName: string
  backendConnected: boolean | null
  splatReady: boolean
  onReset: () => void
  /** Back to the scene library. */
  onOpenLibrary?: () => void
  /** Present in demo mode: clears selection, highlights, camera and conversation. */
  onResetDemo?: () => void
}

export function TopNav({ sceneName, backendConnected, splatReady, onReset, onOpenLibrary, onResetDemo }: TopNavProps) {
  const backendState =
    backendConnected === null ? 'pending' : backendConnected ? 'ok' : 'error'
  const backendText =
    backendConnected === null ? 'Backend connecting' : backendConnected ? 'Backend connected' : 'Backend unavailable'

  return (
    <header className="topbar">
      <div className="topbar__brand">
        <span className="topbar__logo" aria-hidden="true" />
        <div>
          <h1>PhantomSplat</h1>
          <p>See beyond the scene</p>
        </div>
      </div>

      <p className="topbar__scene" title={sceneName}>{sceneName}</p>

      <div className="topbar__actions">
        <span className={`pill pill--${backendState}`} role="status">
          <span className="pill__dot" />
          {backendText}
        </span>
        <span className={`pill pill--${splatReady ? 'ok' : 'pending'}`} role="status">
          <span className="pill__dot" />
          {splatReady ? 'Scene ready' : 'Scene loading'}
        </span>
        {onResetDemo && (
          <button type="button" className="btn" onClick={onResetDemo} title="Clear the selection, highlights and conversation and return to the start">
            ↺ Reset demo
          </button>
        )}
        {onOpenLibrary && (
          <button type="button" className="btn" onClick={onOpenLibrary} title="Choose a different scene">
            ⊞ Scenes
          </button>
        )}
        <button type="button" className="btn" onClick={onReset}>
          ⟲ Reset view
        </button>
      </div>
    </header>
  )
}
