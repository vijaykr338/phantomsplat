import type { HighlightGroup, Measurement, SpatialEvidence } from '../api/ragApi'

const MEASUREMENT_ROWS = 12

const METHOD_NAMES: Record<string, string> = { obb_upright: 'OBB', aabb: 'AABB' }

function methodLabel(method: string): string {
  return METHOD_NAMES[method] ?? method
}

function distanceText(measurement: Measurement): string {
  if (measurement.distance_m === null) return '—'
  const metric = measurement.distance_metric ? ` (${measurement.distance_metric})` : ''
  return `${measurement.distance_m.toFixed(2)} m${metric}`
}

function candidateText(candidates: unknown): string {
  if (!Array.isArray(candidates)) return String(candidates)
  return candidates
    .map((item) =>
      typeof item === 'object' && item !== null && 'object_id' in item ? `#${String((item as { object_id: unknown }).object_id)}` : String(item),
    )
    .join(', ')
}

interface SpatialEvidenceCardProps {
  evidence: SpatialEvidence | null | undefined
  groups: HighlightGroup[] | undefined
}

/** "The receipts": the executed plan and the recorded geometry behind one answer. Renders only what the backend returned. */
export function SpatialEvidenceCard({ evidence, groups }: SpatialEvidenceCardProps) {
  if (!evidence) {
    return <p className="evidence-missing">No spatial evidence was returned for this answer.</p>
  }
  const rows = evidence.measurements.slice(0, MEASUREMENT_ROWS)
  const hidden = evidence.measurements_total - rows.length
  const ambiguities = Object.entries(evidence.ambiguities)
  const methods = evidence.geometry_methods.map(methodLabel).join(', ')

  return (
    <details className="evidence">
      <summary>
        <span>Spatial evidence</span>
        <span className="evidence__meta">
          {evidence.intent ?? 'query'} · {evidence.measurements_total} relation{evidence.measurements_total === 1 ? '' : 's'}
          {methods ? ` · ${methods}` : ''}
          {ambiguities.length > 0 ? ` · ${ambiguities.length} ambiguous` : ''}
        </span>
      </summary>

      {evidence.stopped_at && (
        <p className="evidence__warn" role="alert">
          Incomplete: the plan stopped at step “{evidence.stopped_at}”, which produced no results.
        </p>
      )}

      <section>
        <h4>Executed plan</h4>
        {evidence.plan_steps.length === 0 ? (
          <p className="evidence-missing">No plan steps recorded.</p>
        ) : (
          <ol className="evidence__steps">
            {evidence.plan_steps.map((step) => (
              <li key={step.id} className={step.count === null ? 'skipped' : step.count === 0 ? 'empty' : ''}>
                <code>{step.id}</code> {step.detail}
                <span className="evidence__count">
                  {step.count === null ? 'not run' : `${step.type ? `${step.type} · ` : ''}${step.count}`}
                </span>
              </li>
            ))}
          </ol>
        )}
      </section>

      {groups && groups.length > 0 && (
        <section>
          <h4>Highlight groups</h4>
          <ul className="evidence__groups">
            {groups.map((group) => (
              <li key={group.group_id}>
                <span className="swatch-dot" style={{ background: group.color }} />
                {group.label} <b>{group.object_ids.length}</b>
              </li>
            ))}
          </ul>
        </section>
      )}

      {rows.length > 0 && (
        <section>
          <h4>Measurements</h4>
          <div className="evidence__table-wrap">
            <table className="evidence__table">
              <thead>
                <tr>
                  <th>Relation</th>
                  <th>Distance</th>
                  <th>Geometry</th>
                  <th>Limit</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((m, index) => (
                  <tr key={`${m.subject_id}-${m.reference_id ?? ''}-${m.predicate}-${index}`} className={m.matched ? '' : 'unmatched'}>
                    <td>
                      #{m.subject_id} {m.predicate}
                      {m.reference_id ? ` #${m.reference_id}` : ''}
                    </td>
                    <td>{distanceText(m)}</td>
                    <td title={m.geometry_method}>
                      {methodLabel(m.geometry_method)}
                      {m.fallback ? ` · ${m.fallback}` : ''}
                    </td>
                    <td>{m.threshold !== null ? `${m.threshold} m` : m.tolerance !== null ? `±${m.tolerance}` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hidden > 0 && <p className="evidence-missing">+ {hidden} more relation{hidden === 1 ? '' : 's'} not shown.</p>}
        </section>
      )}

      {evidence.fallbacks.length > 0 && (
        <section>
          <h4>Fallbacks</h4>
          <p>{evidence.fallbacks.join(', ')}</p>
        </section>
      )}

      {ambiguities.length > 0 && (
        <section>
          <h4>Ambiguities</h4>
          <ul className="evidence__ambiguities">
            {ambiguities.map(([id, candidates]) => (
              <li key={id}>
                #{id} could belong to {candidateText(candidates)}
              </li>
            ))}
          </ul>
        </section>
      )}
    </details>
  )
}