export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024

const KIND_LABELS = { pdf: 'PDF', image: 'Bild', background: 'Hintergrund', logo: 'Logo', video: 'Video' }

export function mediaStatus(file) {
  if (file.status === 'processing') return 'Wird vorbereitet'
  if (file.status === 'failed') {
    const reason = (file.error || '').trim() || 'Grund unbekannt.'
    return `Fehlgeschlagen: ${reason}`
  }
  return 'Fertig'
}

export function fileMeta(file) {
  const parts = [KIND_LABELS[file.kind] ?? file.kind]
  if (file.animated) parts.push('Animiert')
  // A video is one page (its poster); the count would only confuse
  if (file.page_count > 0 && file.kind !== 'video') parts.push(file.page_count === 1 ? '1 Seite' : `${file.page_count} Seiten`)
  const orientation = file.orientation || file.pages?.[0]?.orientation
  if (orientation) parts.push(orientation === 'portrait' ? 'Hochformat' : 'Querformat')
  return parts.join(' · ')
}

const isPdf = (file) => file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '')
// Chromium on the Pi plays MP4 (H.264) and WebM; the server takes only these two
const isVideo = (file) => /\.(mp4|webm)$/i.test(file.name || '')

export const uploadKind = (file) => (isPdf(file) ? 'pdf' : isVideo(file) ? 'video' : 'image')

export function uploadProblem(file) {
  if ((file.type || '').startsWith('video/') && !isVideo(file)) {
    return `„${file.name}“: Videos bitte als MP4 oder WebM.`
  }
  if (!isPdf(file) && !isVideo(file) && !(file.type || '').startsWith('image/')) {
    return `„${file.name}“ ist kein PDF, kein Bild und kein Video.`
  }
  if (file.size > MAX_UPLOAD_BYTES) return `„${file.name}“ ist größer als 50 MB.`
  return null
}

const POSTER_LONG_EDGE = 1920

// First frame of a video as a PNG, made in the browser: the server needs no video decoder for it,
// and a video the browser cannot open is caught before the upload.
export function videoPoster(file, { timeoutMs = 15000 } = {}) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const video = document.createElement('video')
    let timer = null
    const done = (fn, value) => {
      clearTimeout(timer)
      video.removeAttribute('src')
      URL.revokeObjectURL(url)
      fn(value)
    }
    const fail = () => done(reject, new Error(`„${file.name}“ lässt sich im Browser nicht abspielen.`))
    timer = setTimeout(fail, timeoutMs)
    video.muted = true
    video.preload = 'auto'
    video.onerror = fail
    video.onloadeddata = () => { video.currentTime = Math.min(0.1, (video.duration || 0) / 2) }
    video.onseeked = () => {
      const w = video.videoWidth
      const h = video.videoHeight
      if (!w || !h) return fail()
      const scale = Math.min(1, POSTER_LONG_EDGE / Math.max(w, h))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(w * scale)
      canvas.height = Math.round(h * scale)
      canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height)
      canvas.toBlob((blob) => (blob ? done(resolve, blob) : fail()), 'image/png')
    }
    video.src = url
  })
}
