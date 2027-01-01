// Landmark numbers come from MediaPipe's fixed 478-point face map.
const EYES = [
  [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246],
  [263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466],
]
// Each iris is a center point followed by four points around its edge.
const IRISES = [
  [468, 469, 470, 471, 472],
  [473, 474, 475, 476, 477],
]

export function drawFace(canvas, image, points) {
  canvas.width = image.width
  canvas.height = image.height
  const ctx = canvas.getContext('2d')
  ctx.drawImage(image, 0, 0)
  if (!points.length) return

  const at = (i) => [points[i][0] * canvas.width, points[i][1] * canvas.height]

  ctx.fillStyle = 'rgba(255, 255, 255, 0.45)'
  for (let i = 0; i < 468; i++) {
    const [x, y] = at(i)
    ctx.fillRect(x - 0.5, y - 0.5, 1, 1)
  }

  ctx.lineWidth = 1.5
  ctx.strokeStyle = '#5eead4'
  for (const eye of EYES) {
    ctx.beginPath()
    eye.forEach((i) => ctx.lineTo(...at(i)))
    ctx.closePath()
    ctx.stroke()
  }

  ctx.strokeStyle = ctx.fillStyle = '#fbbf24'
  for (const [center, ...edge] of IRISES) {
    const [cx, cy] = at(center)
    const distances = edge.map((i) => Math.hypot(at(i)[0] - cx, at(i)[1] - cy))
    const radius = distances.reduce((a, b) => a + b) / edge.length
    ctx.beginPath()
    ctx.arc(cx, cy, radius, 0, Math.PI * 2)
    ctx.stroke()
    ctx.fillRect(cx - 1, cy - 1, 2, 2)
  }
}
