const place = ([x, y]) => ({ left: `${x * 100}%`, top: `${y * 100}%` })
const cm = (value) => `${value.toFixed(1)} cm`

export default function Results({ result, onRetry, onNavigate, onClose }) {
  if (!result) {
    return <div className="stage"><div className="panel"><p>Working out the results…</p></div></div>
  }

  if (result.error) {
    return (
      <div className="stage">
        <div className="panel">
          <h2>Calibration didn’t work</h2>
          <p>{result.error}</p>
          <p className="tip">Close your eyes until the first sound to try again.</p>
          <div className="actions">
            <button className="primary" onClick={onRetry}>Try again</button>
            <button onClick={onClose}>Close</button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="stage">
      <svg className="misses">
        {result.dots.map(({ target, guess }, i) => (
          <line
            key={i}
            x1={`${target[0] * 100}%`} y1={`${target[1] * 100}%`}
            x2={`${guess[0] * 100}%`} y2={`${guess[1] * 100}%`}
          />
        ))}
      </svg>
      {result.dots.map(({ target, guess }, i) => (
        <div key={i}>
          <div className="mark real" style={place(target)} />
          <div className="mark guess" style={place(guess)} />
        </div>
      ))}
      <div className="panel">
        <h2>Average miss: {cm(result.missCm)}</h2>
        <p><span className="key real" /> where the dot was <span className="key guess" /> where it thought you looked</p>
        <dl>
          <div><dt>Head moving</dt><dd>{result.movingCm === null ? 'Not enough data' : cm(result.movingCm)}</dd></div>
          <div><dt>Sideways</dt><dd>{cm(result.sidewaysCm)}</dd></div>
          <div><dt>Up/down</dt><dd>{cm(result.verticalCm)}</dd></div>
          <div><dt>Worst dot</dt><dd>{cm(result.worstCm)}</dd></div>
          <div><dt>Shake</dt><dd>{cm(result.shakeCm)}</dd></div>
        </dl>
        {!result.faceLearned && (
          <p className="warning">It couldn’t learn your squint and closed eyes, so clicking is off for now. Starting will repeat that part.</p>
        )}
        <p className="tip">Close your eyes until the first sound to start highlighting, or the second to calibrate again.</p>
        <div className="actions">
          <button className="primary" onClick={onNavigate}>Start highlighting</button>
          <button onClick={onRetry}>Calibrate again</button>
          <button onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  )
}
