import { useEffect, useState } from 'react'

const SETTLE_MS = 900 // time for your eyes to reach the dot
const RECORD_MS = 1100
const LAP_MS = 2500
const MOVING_MS = LAP_MS * 2
const MESSAGE_MS = 6000
const POSE_MS = 1300
const CHIN_SETTLE_MS = 800
const CHIN_MS = 900
const ARROWS = { center: '•', up: '↑', down: '↓', left: '←', right: '→' }

const still = (test) => ([x, y]) => ({ x, y, test, moving: false })
const moving = (test) => ([x, y]) => ({ x, y, test, moving: true })

const FACE_STEPS = [
  { title: 'Teach it your face', text: 'Do what each word says. For “Close”, keep your eyes shut until the sound.' },
  ...[
    'relax', 'close', 'relax', 'squint', 'smile', 'close',
    'relax', 'squint', 'relax', 'squint', 'close', 'relax',
  ].map((pose) => ({ x: 0.5, y: 0.5, pose })),
]

const CHIN_STEPS = [
  { title: 'Teach it your chin', text: 'Keep your eyes on the dot. Push your chin the way the arrow points and hold it there. Small, comfortable pushes are best.' },
  ...['up', 'down', 'left', 'right', 'up', 'down', 'left', 'right']
    .flatMap((way) => ['center', way])
    .map((way) => ({ x: 0.5, y: 0.5, pose: `chin ${way}`, arrow: ARROWS[way] })),
]

const ALL_STEPS = [
  { title: 'Look at each dot', text: 'Keep your head still.' },
  ...[
    [0.5, 0.5], [0.08, 0.08], [0.92, 0.08], [0.08, 0.92], [0.92, 0.92],
    [0.5, 0.08], [0.5, 0.92], [0.08, 0.5], [0.92, 0.5],
  ].map(still(false)),
  // The model never learns from test dots, so they give an honest score.
  ...[[0.3, 0.3], [0.75, 0.72], [0.7, 0.28], [0.25, 0.75], [0.5, 0.62]].map(still(true)),
  { title: 'Now look into the corners', text: 'Let your head turn toward each dot, the way it naturally does.' },
  ...[
    [0.04, 0.05], [0.96, 0.95], [0.96, 0.05], [0.04, 0.95], [0.04, 0.5], [0.96, 0.5],
  ].map(still(false)),
  ...[[0.1, 0.12], [0.9, 0.88]].map(still(true)),
  { title: 'Now move your head', text: 'Keep your eyes on the yellow dot. Draw tiny circles with your nose, as if tracing a coin.' },
  ...[[0.5, 0.5], [0.2, 0.25], [0.8, 0.75]].map(moving(false)),
  ...[[0.7, 0.35], [0.35, 0.6]].map(moving(true)),
  ...FACE_STEPS,
  ...CHIN_STEPS,
]

const LESSONS = { face: FACE_STEPS, chin: CHIN_STEPS, both: [...FACE_STEPS, ...CHIN_STEPS] }

export default function Calibration({ send, onFinish, lesson }) {
  const steps = lesson ? LESSONS[lesson] : ALL_STEPS
  const [index, setIndex] = useState(0)
  const [recording, setRecording] = useState(false)

  useEffect(() => {
    const id = Date.now()
    let timer
    let finished = false
    const wait = (ms) => new Promise((resolve) => { timer = setTimeout(resolve, ms) })

    async function run() {
      send({ type: 'start', id })
      for (let i = 0; i < steps.length; i++) {
        const step = steps[i]
        setIndex(i)
        setRecording(false)
        if (step.title) {
          await wait(MESSAGE_MS)
          continue
        }
        await wait(step.arrow ? CHIN_SETTLE_MS : SETTLE_MS)
        setRecording(true)
        if (step.pose) {
          send({ type: 'pose', id, pose: step.pose })
          await wait(step.arrow ? CHIN_MS : POSE_MS)
          send({ type: 'pose', id, pose: null, was: step.pose })
          continue
        }
        send({ type: 'dot', id, ...step })
        await wait(step.moving ? MOVING_MS : RECORD_MS)
        send({ type: 'dotEnd', id })
      }
      finished = true
      send({
        type: lesson ? 'finishLesson' : 'finish',
        id,
        screen: { width: window.screen.width, height: window.screen.height },
        page: { width: window.innerWidth, height: window.innerHeight },
      })
      onFinish(id)
    }

    run()
    return () => {
      clearTimeout(timer)
      if (!finished) send({ type: 'cancel', id })
    }
  }, [send, onFinish, steps, lesson])

  const step = steps[index]
  if (step.title) {
    return <div className="stage"><div className="message"><h2>{step.title}</h2><p>{step.text}</p></div></div>
  }
  const position = { left: `${step.x * 100}%`, top: `${step.y * 100}%` }
  const duration = step.arrow ? CHIN_MS : step.pose ? POSE_MS : step.moving ? MOVING_MS : RECORD_MS
  return (
    <div className="stage">
      {step.pose && <p className="pose">{step.arrow} {step.pose}</p>}
      {step.moving && <div key={`orbit${index}`} className="orbit" style={{ ...position, '--lap': `${LAP_MS}ms` }} />}
      <div
        key={index}
        className={recording ? 'target recording' : 'target'}
        style={{ ...position, '--record': `${duration}ms` }}
      />
    </div>
  )
}
