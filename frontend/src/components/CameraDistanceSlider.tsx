export const CAMERA_DISTANCE_MIN = 0.3
export const CAMERA_DISTANCE_MAX = 3
export const CAMERA_DISTANCE_DEFAULT = 1

interface CameraDistanceSliderProps {
  value: number
  onChange: (value: number) => void
  /** Called when the user lets go of the slider, so the camera can re-frame the selected object. */
  onCommit: (value: number) => void
}

/** How far back the camera stands when a chat answer points it at an object. 1.0x is the default framing. */
export function CameraDistanceSlider({ value, onChange, onCommit }: CameraDistanceSliderProps) {
  return (
    <div className="distance-slider">
      <label htmlFor="camera-distance">Camera distance</label>
      <div className="distance-slider__row">
        <span>Closer</span>
        <input
          id="camera-distance"
          type="range"
          min={CAMERA_DISTANCE_MIN}
          max={CAMERA_DISTANCE_MAX}
          step={0.1}
          value={value}
          onChange={(event) => onChange(Number(event.target.value))}
          onPointerUp={(event) => onCommit(Number(event.currentTarget.value))}
          onKeyUp={(event) => onCommit(Number(event.currentTarget.value))}
          aria-valuetext={`${value.toFixed(1)} times the default distance`}
        />
        <span>Farther</span>
        <output htmlFor="camera-distance">{value.toFixed(1)}×</output>
        <button
          type="button"
          className="swatch-reset"
          disabled={Math.abs(value - CAMERA_DISTANCE_DEFAULT) < 0.05}
          onClick={() => {
            onChange(CAMERA_DISTANCE_DEFAULT)
            onCommit(CAMERA_DISTANCE_DEFAULT)
          }}
        >
          Reset
        </button>
      </div>
    </div>
  )
}