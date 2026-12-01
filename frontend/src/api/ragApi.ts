import { API_CONFIG_ERROR, apiUrl } from '../config'
import { ApiError, errorFromResponse, fetchWithTimeout, requestJson, withRetry } from './http'

/** Matches `DistanceMetric` in backend/app/models.py. */
export type DistanceMetric = 'center' | 'bbox_surface' | 'aabb_surface' | 'obb_surface'

export interface QueryResult {
  object_id: string
  label: string
  distance: number | null
  room_id: string | null
  distance_metric: DistanceMetric | null
  coordinate_space: 'viewer_world'
  reference_id: string | null
}

/** Matches `RelationEvidence` in backend/app/models.py. */
export interface RelationEvidence {
  subject_id: string
  predicate: string
  reference_id: string | null
  reference_b_id: string | null
  matched: boolean
  distance: number | null
  distance_metric: DistanceMetric | null
  threshold: number | null
  tolerance: number | null
  coordinate_space: 'viewer_world'
  geometry_method: string
  fallback: string | null
  measurements: Record<string, number>
  confidence: null
}

/** One prior turn sent to the backend. Matches `QueryRequest.history` in models.py. */
export interface HistoryEntry {
  role: 'user' | 'assistant'
  content: string
  scene_id: string
}

/** Matches `QueryAction` in backend/app/models.py (discriminated on `type`). */
export type QueryAction =
  | { type: 'HIGHLIGHT'; object_ids: string[] }
  | { type: 'FOCUS'; object_id: string }
  | { type: 'CLEAR' }

/** Context sent with a question. `scene_id` makes the backend answer from that scene's catalogue. */
export interface QueryContext {
  selected_object_id?: string | null
  /** The object the previous answer was about, so "that table" / "the same table" can refer back to it. */
  previous_object_id?: string
  scene_id?: string
}

/** Body of `POST /api/query`. Matches `QueryRequest` in backend/app/models.py. */
export interface QueryRequest {
  question: string
  context: QueryContext
  history?: HistoryEntry[]
}

/** Matches `HighlightGroup` in backend/app/models.py: objects sharing a semantic role, drawn in one colour. */
export type HighlightGroupId = 'reference' | 'surface' | 'associated' | 'matches' | 'ambiguous'

export interface HighlightGroup {
  group_id: HighlightGroupId
  label: string
  color: string
  object_ids: string[]
}

/** Matches `SpatialEdge`: one measured relation, drawn as a laser line from the reference to the subject. */
export interface SpatialEdge {
  source_id: string
  target_id: string
  predicate: string
  distance_m: number | null
  label: string
}

/** Matches `EvidenceStep`. `count` is null for a step that never ran. */
export interface EvidenceStep {
  id: string
  op: string
  detail: string
  type: string | null
  count: number | null
}

/** Matches `Measurement`. */
export interface Measurement {
  subject_id: string
  reference_id: string | null
  predicate: string
  matched: boolean
  distance_m: number | null
  distance_metric: string | null
  geometry_method: string
  threshold: number | null
  tolerance: number | null
  fallback: string | null
}

/** Matches `SpatialEvidence`: the receipts for an answer. */
export interface SpatialEvidence {
  intent: string | null
  plan_steps: EvidenceStep[]
  measurements: Measurement[]
  measurements_total: number
  geometry_methods: string[]
  fallbacks: string[]
  ambiguities: Record<string, unknown>
  stopped_at: string | null
}
export interface QueryResponse {
  status: 'success' | 'not_found' | 'ambiguous' | 'invalid'
  answer: string
  results: QueryResult[]
  actions: QueryAction[]
  clarification: {
    question: string
    options: { object_id: string; label?: string }[]
  } | null
  evidence: Record<string, unknown>
  plan?: unknown
  highlight_groups?: HighlightGroup[]
  spatial_edges?: SpatialEdge[]
  focus_ids?: string[]
  clear_previous?: boolean
  spatial_evidence?: SpatialEvidence | null
}

/** Matches `SeatingResult` in backend/app/models.py. */
export interface SeatingResult {
  table_id: string
  table_label: string
  chair_ids: string[]
  sofa_ids: string[]
  ambiguous_seat_ids: Record<string, { object_id: string; distance: number }[]>
  chair_count: number
  pattern:
    | 'no_seating'
    | 'one_sided'
    | 'two_sided'
    | 'three_sided'
    | 'four_sided'
    | 'surrounding'
    | 'irregular'
  distances: Record<string, number>
  distance_metric: DistanceMetric
  angular_coverage_deg: number
  largest_gap_deg: number
  side_counts: Record<'+u' | '-u' | '+v' | '-v' | 'corner', number>
}

/** Longest a question may take: LLM planning + geometry + LLM answer, each with its own backend timeout. */
const QUERY_TIMEOUT_MS = 150_000

export async function querySpatialApi(
  question: string,
  context: QueryContext = {},
  history: HistoryEntry[] = [],
): Promise<QueryResponse> {
  if (API_CONFIG_ERROR) throw new ApiError('config', API_CONFIG_ERROR)
  const body: QueryRequest = { question, context, history }
  // The browser never calls the LLM itself. POST /api/query is the call that makes the backend call it.
  const startedAt = performance.now()
  const elapsed = () => `${((performance.now() - startedAt) / 1000).toFixed(2)}s`
  console.info(`[llm] POST /api/query -> backend LLM planner + answer: question=${JSON.stringify(question.slice(0, 80))}, history=${history.length}`)
  let response: Response
  try {
    // A refused connection (a server that is just waking up) is retried once. A timeout is not: the backend may
    // still be working, and the user must see "took too long", never an empty result.
    response = await withRetry(
      () =>
        fetchWithTimeout(
          apiUrl('/api/query'),
          { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
          QUERY_TIMEOUT_MS,
        ),
      { attempts: 2, baseDelayMs: 1500, maxDelayMs: 1500, shouldRetry: (error) => error instanceof ApiError && error.kind === 'network' },
    )
  } catch (reason) {
    console.warn(`[llm] POST /api/query failed, backend unreachable (${elapsed()}):`, reason)
    throw reason
  }
  if (!response.ok) {
    console.warn(`[llm] POST /api/query failed, HTTP ${response.status} (${elapsed()})`)
    throw await errorFromResponse(response, 'Spatial query')
  }
  const result = (await response.json()) as QueryResponse
  console.info(`[llm] POST /api/query ok, HTTP ${response.status}, status=${result.status}, ${result.results.length} results (${elapsed()}); see the backend console for the LLM call lines`)
  return result
}

export function fetchSeating(): Promise<SeatingResult[]> {
  return requestJson<SeatingResult[]>('/api/scene/seating')
}

/** Resolves true only when /health answers 200 within `timeoutMs`. Never throws; failures resolve false. */
export async function probeBackend(timeoutMs = 5000): Promise<boolean> {
  try {
    await requestJson('/health', { timeoutMs })
    return true
  } catch {
    return false
  }
}