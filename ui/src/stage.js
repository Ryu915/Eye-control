// Fullscreen that works hands-free in our app window (engine/window.py),
// and with a click in a normal browser tab.
const appWindow = window.webkit?.messageHandlers?.fullscreen

export async function enterFullscreen() {
  if (appWindow) appWindow.postMessage(true)
  else if (!document.fullscreenElement) await document.documentElement.requestFullscreen()
}

export function leaveFullscreen() {
  if (appWindow) appWindow.postMessage(false)
  else if (document.fullscreenElement) document.exitFullscreen()
}
