import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react'
import {
  querySpatialApi,
  type HighlightGroup,
  type HistoryEntry as ApiHistoryEntry,
  type QueryResponse,
  type SpatialEvidence,
  type QueryResult,
} from '../api/ragApi'
import type { GroundTruthAnnotation } from '../ground-truth/types'
import { CameraDistanceSlider } from './CameraDistanceSlider'
import { ApiError, describeApiError } from '../api/http'
import { SpatialEvidenceCard } from './SpatialEvidenceCard'
import {
  clampSuggestionsHeight,
  readSuggestionsHeight,
  SUGGESTIONS_HEIGHT_MAX,
  SUGGESTIONS_HEIGHT_MIN,
  SUGGESTIONS_HEIGHT_STEP,
  writeSuggestionsHeight,
} from '../chatLayout'

export interface HistoryEntry {
  role: 'user' | 'assistant'
  content: string
  timestamp: number
  scene_id: string
  results?: QueryResult[]
  status?: QueryResponse['status']
  clarification?: QueryResponse['clarification']
  highlight_groups?: HighlightGroup[]
  spatial_evidence?: SpatialEvidence | null
}

export interface PhantomChatProps {
  selectedObjectId: string | null
  selectedObjectLabel: string | null
  annotations: GroundTruthAnnotation[]
  onResults: (response: QueryResponse) => void
  onFlyTo: (annotation: GroundTruthAnnotation) => void
  /** Active scene. Entries are tagged with it and only same-scene turns are sent as history. */
  sceneId?: string
  /** How far back the camera stands when an answer points it at an object (1 = default). */
  cameraDistance?: number
  onCameraDistanceChange?: (value: number) => void
  onCameraDistanceCommit?: (value: number) => void
}

interface Preset {
  label: string
  question: string
  /** Needs a table selected first: the question says "this table". */
  needsTable?: boolean
  /** Needs any object selected first: the answer is measured from the selection. */
  needsSelection?: boolean
}

// Example questions offered as one-click chips. They are ordinary questions sent to the real backend; nothing in the
// answer is prepared in advance.
const PRESETS: Preset[] = [
  { label: 'All seating arrangements', question: 'Identify all seating arrangements.' },
  { label: 'Objects on this table', question: 'How many objects are on this table?', needsTable: true },
  { label: 'Table with the most chairs', question: 'Find the table with the most chairs around it.' },
  { label: 'Closest decorative painting', question: 'Find the closest decorative painting.', needsSelection: true },
  { label: 'Tables with the most objects', question: 'Find tables which have most amount of objects.' },
  { label: 'All tables in the scene', question: 'Find all tables present in the scene.' },
]

const MAX_HISTORY_ENTRIES = 20


function describeError(reason: unknown): string {
  // Timeouts, unreachable servers and HTTP errors are all shown as what they are, never as "no results".
  if (reason instanceof ApiError) return describeApiError(reason)
  // fetch() rejects with a TypeError when the backend cannot be reached.
  if (reason instanceof TypeError) {
    return 'Backend unreachable. Check that the spatial query server is running.'
  }
  if (reason instanceof Error) return reason.message
  return 'Unable to query the spatial engine.'
}

export function PhantomChat({
  selectedObjectId,
  selectedObjectLabel,
  annotations,
  onResults,
  onFlyTo,
  sceneId = '',
  cameraDistance,
  onCameraDistanceChange,
  onCameraDistanceCommit,
}: PhantomChatProps) {
  const [inputText, setInputText] = useState('')
  const [historyEntries, setHistoryEntries] = useState<HistoryEntry[]>([])
  const [busy, setBusy] = useState(false)
  const [inlineError, setInlineError] = useState<string | null>(null)
  const busyRef = useRef(false)
  // Height of the example-questions area; dragged with the handle above it and remembered between visits.
  const [suggestionsHeight, setSuggestionsHeight] = useState(readSuggestionsHeight)
  const resizeDrag = useRef<{ startY: number; startHeight: number } | null>(null)
  // The object the last answer was about (its focus, or its single reference object), for follow-ups like
  // 
  const historyRef = useRef<HTMLDivElement>(null)
  // The object the last answer was about (its focus, or its single reference object), so a follow-up like
  // "what is on that table" can refer back to it. Sent to the backend as context.previous_object_id.
  const previousObjectRef = useRef<string | null>(null)

  const sceneEntries = useMemo(
    () => historyEntries.filter((entry) => entry.scene_id === sceneId),
    [historyEntries, sceneId],
  )

  const annotationById = useMemo(
    () => new Map(annotations.map((annotation) => [annotation.id, annotation])),
    [annotations],
  )

  // Keep the newest turn visible without scrolling the page.
  useEffect(() => {
    const container = historyRef.current
    if (container) container.scrollTop = container.scrollHeight
  }, [sceneEntries, inlineError, busy])

  useEffect(() => {
    writeSuggestionsHeight(suggestionsHeight)
  }, [suggestionsHeight])

  // Dragging the handle up makes the area taller. Pointer capture keeps the drag alive outside the handle.
  const handleResizeDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    resizeDrag.current = { startY: event.clientY, startHeight: suggestionsHeight }
  }
  const handleResizeMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = resizeDrag.current
    if (!drag) return
    setSuggestionsHeight(clampSuggestionsHeight(drag.startHeight + (drag.startY - event.clientY)))
  }
  const handleResizeEnd = (event: ReactPointerEvent<HTMLDivElement>) => {
    resizeDrag.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
  }
  const handleResizeKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const next =
      event.key === 'ArrowUp' ? suggestionsHeight + SUGGESTIONS_HEIGHT_STEP
      : event.key === 'ArrowDown' ? suggestionsHeight - SUGGESTIONS_HEIGHT_STEP
      : event.key === 'Home' ? SUGGESTIONS_HEIGHT_MAX
      : event.key === 'End' ? SUGGESTIONS_HEIGHT_MIN
      : null
    if (next === null) return
    event.preventDefault()
    setSuggestionsHeight(clampSuggestionsHeight(next))
  }

  const submitQuestion = async (rawQuestion: string) => {
    const question = rawQuestion.trim()
    if (!question || busyRef.current) return

    busyRef.current = true
    setBusy(true)
    setInlineError(null)
    setInputText('')

    const questionTimestamp = Date.now()
    const history: ApiHistoryEntry[] = sceneEntries.map((entry) => ({
      role: entry.role,
      content: entry.content,
      scene_id: entry.scene_id,
    }))
    // scene_id makes the backend answer from this scene's catalogue, whichever scene it served last.
    const context = {
      ...(sceneId ? { scene_id: sceneId } : {}),
      ...(selectedObjectId !== null ? { selected_object_id: selectedObjectId } : {}),
      ...(previousObjectRef.current ? { previous_object_id: previousObjectRef.current } : {}),
    }

    let response: QueryResponse
    try {
      response = await querySpatialApi(question, context, history)
    } catch (reason) {
      setInlineError(describeError(reason))
      // Give the question back so the user can retry without retyping it.
      setInputText((current) => (current === '' ? question : current))
      return
    } finally {
      busyRef.current = false
      setBusy(false)
    }

    const userEntry: HistoryEntry = {
      role: 'user',
      content: question,
      timestamp: questionTimestamp,
      scene_id: sceneId,
    }
    const assistantEntry: HistoryEntry = {
      role: 'assistant',
      content: response.answer,
      timestamp: Date.now(),
      scene_id: sceneId,
      results: response.results,
      status: response.status,
      clarification: response.clarification,
      highlight_groups: response.highlight_groups,
      spatial_evidence: response.spatial_evidence,
    }
    const referenceIds = response.highlight_groups?.find((group) => group.group_id === 'reference')?.object_ids ?? []
    previousObjectRef.current = response.focus_ids?.[0] ?? (referenceIds.length === 1 ? referenceIds[0] : null)
    setHistoryEntries((prev) => [...prev, userEntry, assistantEntry].slice(-MAX_HISTORY_ENTRIES))
    onResults(response)
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    void submitQuestion(inputText)
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter submits; Shift+Enter inserts a newline. Ignore Enter used to confirm IME input.
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void submitQuestion(inputText)
    }
  }

  const handleSuggestionClick = (query: string) => {
    setInputText(query)
    void submitQuestion(query)
  }

  const handleResultClick = (result: QueryResult) => {
    const annotation = annotationById.get(result.object_id)
    if (annotation) onFlyTo(annotation)
  }

  const handleClarificationClick = (index: number, optionObjectId: string) => {
    // The clarification belongs to the assistant turn; its question is the user turn before it.
    const originalQuestion = sceneEntries[index - 1]?.content
    if (!originalQuestion) return
    void submitQuestion(`${originalQuestion} (${optionObjectId})`)
  }

  const formatTime = (timestamp: number) =>
    new Date(timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

  const renderResults = (results: QueryResult[], groups: HighlightGroup[] | undefined) => {
    // Chips use the colour the viewer draws the same object in, so chat and scene agree.
    const colors = new Map<string, string>()
    for (const group of groups ?? []) {
      for (const id of group.object_ids) if (!colors.has(id)) colors.set(id, group.color)
    }
    return (
    <div className="chat-results">
      {results.map((result, resultIndex) => {
        const annotated = annotationById.has(result.object_id)
        const color = colors.get(result.object_id)
        const distanceText = result.distance === null ? '' : ` · ${result.distance.toFixed(2)} m`
        return (
          <button
            type="button"
            className="chip"
            key={`${result.object_id}-${resultIndex}`}
            disabled={!annotated}
            title={annotated ? undefined : 'No matching annotation in this scene'}
            style={color ? { borderColor: color } : undefined}
            onClick={() => handleResultClick(result)}
          >
            {color && <span className="swatch-dot" style={{ background: color }} />}
            {`${result.label} #${result.object_id}${distanceText}`}
          </button>
        )
      })}
    </div>
    )
  }

  const renderClarification = (
    index: number,
    clarification: NonNullable<QueryResponse['clarification']>,
  ) => (
    <div className="chat-clarification">
      <span>{clarification.question}</span>
      {clarification.options.map((option, optionIndex) => (
        <button
          type="button"
          className="chip"
          key={`${option.object_id}-${optionIndex}`}
          disabled={busy}
          onClick={() => handleClarificationClick(index, option.object_id)}
        >
          {`${option.label ?? 'object'} #${option.object_id}`}
        </button>
      ))}
    </div>
  )

  return (
    <aside className="chat-panel glass">
      <div className="panel-title">
        <div>
          <p className="eyebrow">Phantom Chat</p>
          <h2>Conversational assistant</h2>
        </div>
        <span className="viewer-badge">Multi-turn aware</span>
      </div>

      {selectedObjectId !== null && (
        <div className="chat-context">
          {`Context: ${selectedObjectLabel ?? selectedObjectId} · #${selectedObjectId}`}
        </div>
      )}

      {cameraDistance !== undefined && onCameraDistanceChange && (
        <CameraDistanceSlider
          value={cameraDistance}
          onChange={onCameraDistanceChange}
          onCommit={onCameraDistanceCommit ?? (() => undefined)}
        />
      )}

      <div className="chat-history" ref={historyRef}>
        {sceneEntries.length === 0 && !busy && (
          <p className="chat-empty-text">Ask about the scene, or pick a suggested query below.</p>
        )}

        {sceneEntries.map((entry, index) => (
          <div
            key={`${entry.timestamp}-${index}`}
            className={`chat-turn ${entry.role === 'user' ? 'user-turn' : 'assistant-turn'}`}
          >
            <div className="chat-turn-header">
              <span className="chat-turn-role">{entry.role === 'user' ? 'You' : 'Assistant'}</span>
              <span className="chat-turn-time">{formatTime(entry.timestamp)}</span>
            </div>
            <div className="chat-turn-content">{entry.content}</div>
            {entry.results && entry.results.length > 0 && renderResults(entry.results, entry.highlight_groups)}
            {entry.role === 'assistant' && entry.status !== undefined && (
              <SpatialEvidenceCard evidence={entry.spatial_evidence} groups={entry.highlight_groups} />
            )}
            {entry.status === 'ambiguous' &&
              entry.clarification &&
              entry.clarification.options.length > 0 &&
              renderClarification(index, entry.clarification)}
          </div>
        ))}

        {busy && (
          <div className="chat-turn assistant-turn chat-loading" role="status">
            <div className="chat-turn-header">
              <span className="chat-turn-role">Assistant</span>
            </div>
            <div className="chat-turn-content">Querying…</div>
          </div>
        )}

        {inlineError && (
          <div className="chat-turn assistant-turn">
            <div className="chat-turn-header">
              <span className="chat-turn-role">Assistant</span>
            </div>
            <div className="chat-error" role="alert">
              {inlineError}
            </div>
          </div>
        )}
      </div>

      <div
        className="chat-suggestions-resizer"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize example questions"
        aria-valuenow={suggestionsHeight}
        aria-valuemin={SUGGESTIONS_HEIGHT_MIN}
        aria-valuemax={SUGGESTIONS_HEIGHT_MAX}
        tabIndex={0}
        title="Drag to resize the example questions"
        onPointerDown={handleResizeDown}
        onPointerMove={handleResizeMove}
        onPointerUp={handleResizeEnd}
        onPointerCancel={handleResizeEnd}
        onKeyDown={handleResizeKey}
      />
      <div
        className="chat-suggestions"
        role="group"
        aria-label="Example questions"
        style={{ height: suggestionsHeight }}
      >
        {PRESETS.map((preset) => {
          const missingTable = preset.needsTable === true && !/table/i.test(selectedObjectLabel ?? '')
          const missingSelection = preset.needsSelection === true && !selectedObjectLabel
          const missing = missingTable || missingSelection
          return (
            <button
              type="button"
              className="chip"
              key={preset.question}
              disabled={busy || missing}
              title={
                missingTable
                  ? 'Select a table in the scene or the object list first'
                  : missingSelection
                    ? 'Select an object in the scene or the object list first'
                    : preset.question
              }
              onClick={() => handleSuggestionClick(preset.question)}
            >
              {preset.label}
              {missingTable ? ' (select a table)' : missingSelection ? ' (select an object)' : ''}
            </button>
          )
        })}
      </div>

      <form className="chat-form" onSubmit={handleSubmit}>
        <textarea
          value={inputText}
          onChange={(event) => setInputText(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about the scene..."
          aria-label="Ask about the scene"
          rows={2}
        />
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? 'Querying…' : 'Ask'}
        </button>
      </form>
    </aside>
  )
}
