import { useState } from 'react'
import type { Anchor } from '../anchors'
import { compareAnchor, sameLabelCandidates } from '../ground-truth/groundTruthComparison'
import type { GroundTruthAnnotation } from '../ground-truth/types'
import type { SceneCatalog } from '../engine/ingest/types'
import type { SpatialObject } from '../spatial/objectTypes'
import type { CameraSnapshot } from '../viewer/captureViews'
import { RegistrationToolbar } from './RegistrationToolbar'
import { RightSettingsSidebar } from './RightSettingsSidebar'

export interface DebugDrawerProps {
  anchors: Anchor[]
  open: boolean
  captures: CameraSnapshot[]
  captureBusy: boolean
  rotationX: number
  orientations: { label: string; value: number }[]
  registeredObjects: SpatialObject[]
  selectedRegisteredObjectId: string | null
  sceneCatalog: SceneCatalog | null
  groundTruthAnnotations: GroundTruthAnnotation[]
  selectedGroundTruthId: string | null
  selectedGroundTruthAnchorId: string | null
  onToggle: () => void
  onFlyTo: (anchor: Anchor) => void
  onLogView: () => void
  onRotationChange: (value: number) => void
  onCaptureCurrent: () => void
  onCaptureSaved: () => void
  onRestore: (snapshot: CameraSnapshot) => void
  onExportCatalog: () => void
  onBeginPlacement: (label: string) => void
  onFocusRegistered: (object: SpatialObject) => void
  onExportRegistered: () => void
  onSelectGroundTruth: (id: string | null) => void
  onSelectGroundTruthAnchor: (id: string | null) => void
}

export function DebugDrawer(props: DebugDrawerProps) {
  // The open state is owned by Viewer so it stays closed by default and survives re-renders.
  // Only the views section keeps local state, because RightSettingsSidebar has its own collapse header.
  const [viewsOpen, setViewsOpen] = useState(true)

  const anchorObject =
    props.registeredObjects.find((object) => object.object_id === props.selectedGroundTruthAnchorId) ?? null
  const selectedAnnotation =
    props.groundTruthAnnotations.find((annotation) => annotation.id === props.selectedGroundTruthId) ?? null
  const matchCandidates = anchorObject ? sameLabelCandidates(anchorObject, props.groundTruthAnnotations) : []

  return (
    <div className={`debug-drawer${props.open ? ' open' : ''}`}>
      {props.open && (
        <section id="debug-drawer-panel" className="debug-drawer-panel glass" aria-label="Debug tools">
          <div className="debug-drawer-head">
            <h3>Debug tools</h3>
            <button type="button" className="icon-btn" onClick={props.onToggle} aria-label="Close debug tools">
              ×
            </button>
          </div>

          <RegistrationToolbar
            objects={props.registeredObjects}
            selectedObjectId={props.selectedRegisteredObjectId}
            onBeginPlacement={props.onBeginPlacement}
            onFocus={props.onFocusRegistered}
            onExport={props.onExportRegistered}
          />

          <RightSettingsSidebar
            anchors={props.anchors}
            open={viewsOpen}
            captures={props.captures}
            captureBusy={props.captureBusy}
            rotationX={props.rotationX}
            orientations={props.orientations}
            onToggle={() => setViewsOpen((value) => !value)}
            onFlyTo={props.onFlyTo}
            onLogView={props.onLogView}
            onRotationChange={props.onRotationChange}
            onCaptureCurrent={props.onCaptureCurrent}
            onCaptureSaved={props.onCaptureSaved}
            onRestore={props.onRestore}
          />

          {props.registeredObjects.length > 0 && (
            <div className="ground-truth-compare">
              <p className="section-label">Compare anchor</p>
              <select
                value={props.selectedGroundTruthAnchorId ?? ''}
                onChange={(event) => props.onSelectGroundTruthAnchor(event.target.value || null)}
              >
                <option value="">Select registered object</option>
                {props.registeredObjects.map((object) => (
                  <option key={object.object_id} value={object.object_id}>
                    {object.label} · {object.object_id}
                  </option>
                ))}
              </select>
              {anchorObject && (
                <select
                  value={props.selectedGroundTruthId ?? ''}
                  onChange={(event) => props.onSelectGroundTruth(event.target.value || null)}
                >
                  <option value="">Select matching annotation</option>
                  {matchCandidates.map((annotation) => (
                    <option key={annotation.id} value={annotation.id}>
                      {annotation.label} · #{annotation.id}
                    </option>
                  ))}
                </select>
              )}
              {anchorObject && selectedAnnotation && (
                <strong className="anchor-error">
                  Error: {compareAnchor(anchorObject, selectedAnnotation).toFixed(3)} m
                </strong>
              )}
            </div>
          )}

          <button type="button" className="btn block" onClick={props.onExportCatalog}>
            Export processed catalogue
          </button>
        </section>
      )}

      <button
        type="button"
        className="debug-drawer-toggle"
        onClick={props.onToggle}
        aria-expanded={props.open}
        aria-controls="debug-drawer-panel"
      >
        Debug tools
      </button>
    </div>
  )
}
