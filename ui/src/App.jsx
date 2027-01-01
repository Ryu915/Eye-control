import { useCallback, useEffect, useRef, useState } from 'react'
import Calibration from './Calibration'
import { drawFace } from './drawFace'
import Results from './Results'
import { enterFullscreen, leaveFullscreen } from './stage'
import { useTracking } from './useTracking'
import './App.css'

const ENGINE_VERSION = 9 // matches VERSION in engine/main.py

export default function App() {
  const canvasRef = useRef(null)
  const [frame, setFrame] = useState(null)
  const [view, setView] = useState('home') // home, calibrate or results
  const [runId, setRunId] = useState(null)
  const [lesson, setLesson] = useState(null) // which short lesson, or null for everything
  const [blocked, setBlocked] = useState(false)
  const lastAction = useRef(null)
  const onAction = useRef(null)

  const onFrame = useCallback((next) => {
    setFrame(next)
    // Skip whatever happened before this page connected.
    const action = next.action
    if (action && lastAction.current !== null && action.id !== lastAction.current) {
      onAction.current?.(action.kind)
    }
    lastAction.current = action?.id ?? null
    if (!canvasRef.current) return // the preview isn't on screen
    const image = new Image()
    image.onload = () => {
      if (canvasRef.current) drawFace(canvasRef.current, image, next.points)
    }
    image.src = `data:image/jpeg;base64,${next.image}`
  }, [])

  const { connected, send } = useTracking(onFrame)

  const onFinish = useCallback((id) => {
    setRunId(id)
    setView('results')
  }, [])

  const goHome = useCallback(() => {
    leaveFullscreen()
    setView('home')
  }, [])

  // Esc is only a safety exit; closing your eyes does the same.
  useEffect(() => {
    const onChange = () => { if (!document.fullscreenElement) setView('home') }
    const onKey = (event) => { if (event.key === 'Escape') goHome() }
    document.addEventListener('fullscreenchange', onChange)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('fullscreenchange', onChange)
      document.removeEventListener('keydown', onKey)
    }
  }, [goHome])

  // Losing the engine would leave these screens stuck, so go home.
  useEffect(() => {
    if (connected) return
    leaveFullscreen()
    lastAction.current = null
  }, [connected])

  // Dots cover the exact screen, so gaze positions match it later.
  async function calibrate(missing = null) {
    try {
      await enterFullscreen()
      setBlocked(false)
      setLesson(missing)
      setView('calibrate')
    } catch {
      setBlocked(true)
    }
  }

  function navigate(on) {
    goHome()
    send({ type: 'navigate', on })
  }

  // Highlighting needs your squint, closed eyes and chin, so learn them first if needed.
  function begin() {
    if (frame.canClick && frame.canSteer) navigate(true)
    else calibrate(frame.canClick ? 'chin' : frame.canSteer ? 'face' : 'both')
  }

  const result = frame?.calibration?.id === runId ? frame.calibration : null

  // Closing your eyes: "continue" does the main thing on each screen.
  useEffect(() => {
    onAction.current = (kind) => {
      if (view === 'calibrate') goHome()
      else if (kind === 'calibrate' || !frame?.calibrated || (view === 'results' && result?.error)) calibrate()
      else begin()
    }
  })

  // The engine stopped, so there's nothing to show in the other views.
  if (!connected && view !== 'home') setView('home')

  if (view === 'calibrate') return <Calibration send={send} onFinish={lesson ? goHome : onFinish} lesson={lesson} />
  if (view === 'results') {
    return (
      <Results
        result={result}
        onRetry={() => setView('calibrate')}
        onNavigate={begin}
        onClose={goHome}
      />
    )
  }
  const live = connected && frame
  const faceFound = live && frame.points.length > 0
  let status = 'Face found'
  if (!connected) status = 'Engine not connected'
  else if (!frame) status = 'Waiting for video'
  else if (!faceFound) status = 'No face found'

  return (
    <main>
      <h1>Eye Control</h1>
      <div className="preview">
        <canvas ref={canvasRef} width="640" height="360" hidden={!live} />
        {!live && (
          <p>{connected ? 'Waiting for video…' : <>Start the engine: <code>uv run python main.py</code></>}</p>
        )}
      </div>
      <dl>
        <div><dt>Status</dt><dd>{status}</dd></div>
        <div><dt>Frames per second</dt><dd>{live ? frame.fps.toFixed(0) : '–'}</dd></div>
        <div><dt>Tracking time</dt><dd>{live ? `${frame.trackingMs.toFixed(1)} ms` : '–'}</dd></div>
      </dl>
      <section>
        <p>
          {frame?.navigating && frame.watching && (
            'Watching only. Work as usual with your mouse and keyboard. Nothing is clicked for you, and what you type is never recorded.'
          )}
          {frame?.navigating && !frame.watching && (
            'Rest your eyes near what you want, and that part of the screen opens bigger. Look at it there, and push your chin to correct the choice. '
            + 'Tilt your head to close the bigger view. '
            + 'To scroll, look at the bottom or top of the screen and hold your mouth open. Tilt your head left to go back, right to go forward. '
            + (frame.canClick ? 'Squint to click. ' : 'Clicking is off until you calibrate your squint. ')
            + 'Close your eyes until the first sound to stop.'
          )}
          {!frame?.navigating && (frame?.calibrated
            ? 'Close your eyes until the first sound to start highlighting, or the second to calibrate again.'
            : 'Close your eyes until you hear a sound, then open them to calibrate. It takes about three minutes.')}
        </p>
        <div className="actions">
          <button className="primary" disabled={!faceFound} onClick={() => calibrate()}>
            {frame?.calibrated ? 'Calibrate again' : 'Calibrate'}
          </button>
          {frame?.calibrated && (
            <button disabled={!faceFound} onClick={() => (frame.navigating ? navigate(false) : begin())}>
              {frame.watching
                ? (frame.navigating ? 'Stop watching' : 'Start watching')
                : (frame.navigating ? 'Stop highlighting' : 'Start highlighting')}
            </button>
          )}
        </div>
        {live && frame.version !== ENGINE_VERSION && (
          <p role="alert">The engine is running old code. Stop it with Ctrl+C and start it again.</p>
        )}
        {!frame?.navigating && frame?.calibration?.lesson && frame.calibration.error && (
          <p role="alert">{frame.calibration.error}</p>
        )}
        {frame?.needsAccess && (
          <p role="alert">
            Allow your terminal app in System Settings &gt; Privacy &amp; Security &gt; Accessibility, then try again.
          </p>
        )}
        {blocked && <p role="alert">Your browser blocked fullscreen. Allow it for this page, then try again.</p>}
      </section>
    </main>
  )
}
