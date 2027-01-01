import { useCallback, useEffect, useRef, useState } from 'react'

// Connects to the Python engine and reconnects if it restarts.
export function useTracking(onFrame) {
  const [connected, setConnected] = useState(false)
  const socketRef = useRef(null)

  useEffect(() => {
    let socket
    let retry
    let stopped = false

    function connect() {
      socket = new WebSocket('ws://127.0.0.1:8791')
      socketRef.current = socket
      socket.onopen = () => !stopped && setConnected(true)
      socket.onmessage = (event) => !stopped && onFrame(JSON.parse(event.data))
      socket.onclose = () => {
        if (stopped) return
        setConnected(false)
        retry = setTimeout(connect, 1000)
      }
    }

    connect()
    return () => {
      stopped = true
      clearTimeout(retry)
      socket.close()
    }
  }, [onFrame])

  const send = useCallback((message) => {
    const socket = socketRef.current
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
  }, [])

  return { connected, send }
}
