# Eye Control

Use a Mac without a keyboard or mouse. Eye Control follows your eyes and face through the built-in webcam: look at something, and squint to click it.

It's an experiment, built and tuned on one MacBook Pro with one person. It works, but [it isn't precise yet](#how-accurate-is-it).

![A mail app with a teal box around one message, inside a larger gray area. A yellow dot shows where the eyes are looking.](docs/highlight.png)

The yellow dot is where you're looking, and the teal box is what a squint would click. The lines show where a chin push could move it.

## Controls

| Do this | To |
|---|---|
| Look around | Move the gray area and the teal box, which marks what a click would hit |
| Rest your eyes for about a second | Open an enlarged view of that part of the screen |
| Push your chin up, down, left or right, and back | Move the teal box one step |
| Squint | Click |
| Look at the bottom or top of the screen and hold your mouth open | Scroll down or up |
| Tilt your head left or right | Go back or forward, or close the enlarged view |
| Close your eyes until the first sound (1.5 s) | Start or stop |
| Close your eyes until the second sound (4 s) | Calibrate |

When your eyes rest, the enlarged view opens over that part of the screen:

![The same mail app, darkened, with an enlarged view on top. In it, the Reply all button has a teal box around it.](docs/enlarged.png)

*The screenshots show the app's own drawing and calibration screens, with simulated eyes and a made-up mail app.*

## Getting started

You need a Mac with a webcam, [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/) 22 or newer. uv installs Python 3.13 if it's missing. It has only been tried on macOS 27 with an Apple silicon Mac.

1. Start the page:

   ```sh
   cd ui
   npm install
   npm run dev
   ```

2. In a second terminal, start the engine:

   ```sh
   cd engine
   uv run python main.py
   ```

3. Allow your terminal app in **System Settings > Privacy & Security**:

   - **Camera**, to see your face
   - **Accessibility**, to find what's on screen and click it
   - **Screen & System Audio Recording**, for the enlarged view. Without it, everything else still works.

   Restart the engine after changing these.

4. Close your eyes until you hear a sound, then open them to calibrate. It takes about three minutes and teaches the app your gaze, squint and chin movements. Sit the way you normally do.

   | Look at each dot | Push your chin the way the arrow points |
   |---|---|
   | ![A dark screen with a yellow dot near the top left corner](docs/calibrate-gaze.png) | ![A dark screen with an up arrow, the words Chin Up, and a yellow dot in the middle](docs/calibrate-chin.png) |

### Options

Add these to `uv run python main.py`:

| Option | What it does |
|---|---|
| `--watch` | Only look on while you use the mouse and keyboard, to learn from your clicks. Nothing is clicked for you. |
| `--no-zoom` | Don't open the enlarged view |
| `--no-graph` | Don't draw the dots and lines between components |
| `--no-learn` | Don't correct the gaze dot from mouse clicks |
| `--no-record` | Don't record sessions |
| `--no-window` | Use a browser tab at `localhost:5191` instead of the app window |
| `--camera 1` | Use another camera |
| `--video file.mp4` | Use a video instead of the camera |

## How it works

```
webcam → face tracking → gaze position ─┐
                       → gestures ──────┤→ choice → click, scroll, back/forward
           components on screen ────────┘
```

- **Face tracking:** MediaPipe's Face Landmarker finds the face, irises and expressions in each frame.
- **Gaze:** a small regression model, fitted during calibration, turns eye and head measurements into a place on the screen. Mouse clicks can keep correcting it, since you nearly always look at what you click.
- **Components:** the macOS Accessibility API says which buttons, links and rows are near your gaze.
- **Choice:** the components form a graph. Each gets a score from where you've been looking and what kind of thing it is, and a chin push follows a connection to its neighbor.
- **Enlarged view:** the gaze error stays the same size however big things are, so choosing among bigger things goes better.

### Code

| Path | What's there |
|---|---|
| `engine/main.py` | Camera loop and startup |
| `engine/tracker.py`, `gaze.py`, `calibration.py`, `live.py` | Face tracking, gaze and calibration |
| `engine/squint.py`, `gestures.py`, `tilt.py`, `scroll.py` | Gestures |
| `engine/targets.py`, `graph.py`, `picker.py`, `zoom.py` | Finding and choosing components |
| `engine/overlay.py`, `window.py` | What's drawn on screen, and the app window |
| `engine/recorder.py`, `report.py`, `watch.py` | Session recordings |
| `ui/` | React page for the preview and calibration |

## How accurate is it?

A webcam is much less precise than a dedicated infrared eye tracker. The best calibration tests missed by 1.5 cm on average. In one 7-minute recording of everyday use, the gaze was typically about 4 cm from where the mouse clicked, and it's weakest near the edges and corners. That's wider than most buttons, which is why there's a chin push and an enlarged view.

It can also mistake ordinary movements for gestures, so keep an eye on what the teal box marks before you squint.

## Privacy

Everything runs on your Mac. No video or pictures are saved.

Calibration, mouse-click corrections and the last 10 recordings of each kind are kept in `engine/data/`, which git ignores. Recordings hold gaze and head positions, the kind and place of components, mouse positions in watch mode, and the names of the apps you used. They never hold text from the screen or what you type. See what one shows with `uv run python report.py`.

## Tests

```sh
cd engine && uv run pytest
cd ui && npm run lint
```

## Credits

Face tracking uses Google's [MediaPipe](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker). Its Face Landmarker model is included in `engine/models/`.
