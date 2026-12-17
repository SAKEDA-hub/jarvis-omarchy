import QtQuick

// Futuristic Holographic J.A.R.V.I.S. Arc Reactor for Omarchy Dynamic Island.
Item {
  id: orb

  property string stateName: "idle"   // offline | idle | listening | thinking | speaking | awaiting_confirmation | error
  property bool alive: true
  property bool compact: false
  property real audioLevel: 0.0
  property color coreColor: !alive ? Theme.secondary
    : stateName === "listening" ? Theme.green
    : stateName === "thinking" ? "#F59E0B"
    : stateName === "awaiting_confirmation" || stateName === "error" ? Theme.red
    : "#38E2FF"

  property real phase: 0.0
  property real smoothLevel: 0.0

  implicitWidth: compact ? 24 : 112
  implicitHeight: implicitWidth

  Timer {
    interval: 33
    running: orb.visible && !Theme.reduceMotion && orb.alive
    repeat: true
    onTriggered: {
      var speed = orb.stateName === "thinking" ? 0.105
                : orb.stateName === "listening" ? 0.072
                : orb.stateName === "speaking" ? 0.084
                : 0.028
      orb.phase = (orb.phase + speed) % (Math.PI * 200)
      var synthetic = orb.stateName === "speaking"
          ? (0.38 + 0.30 * Math.abs(Math.sin(orb.phase * 3.4)))
          : orb.stateName === "listening"
          ? (0.28 + 0.32 * Math.abs(Math.sin(orb.phase * 2.6 + 0.7)) + orb.audioLevel * 0.45)
          : orb.stateName === "thinking"
          ? (0.20 + 0.16 * Math.abs(Math.sin(orb.phase * 4.2)))
          : 0.05
      orb.smoothLevel = orb.smoothLevel * 0.70 + Math.min(1.0, synthetic) * 0.30
      canvas.requestPaint()
    }
  }

  onCoreColorChanged: canvas.requestPaint()
  onStateNameChanged: canvas.requestPaint()
  onWidthChanged: canvas.requestPaint()

  Canvas {
    id: canvas
    anchors.fill: parent
    antialiasing: true

    onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      var w = width
      var h = height
      if (w <= 2 || h <= 2) return
      var cx = w / 2
      var cy = h / 2
      var c = orb.coreColor
      var baseR = Math.min(w, h) * (orb.compact ? 0.40 : 0.35)
      var pulse = 1.0 + orb.smoothLevel * (orb.compact ? 0.08 : 0.11) + Math.sin(orb.phase * 1.5) * 0.02

      // 1. Ambient holographic radial halo
      var grad = ctx.createRadialGradient(cx, cy, baseR * 0.12, cx, cy, baseR * 1.44 * pulse)
      grad.addColorStop(0.0, Qt.rgba(c.r, c.g, c.b, orb.compact ? 0.42 : 0.38))
      grad.addColorStop(0.50, Qt.rgba(c.r, c.g, c.b, 0.12))
      grad.addColorStop(1.0, Qt.rgba(c.r, c.g, c.b, 0.0))
      ctx.fillStyle = grad
      ctx.beginPath()
      ctx.arc(cx, cy, baseR * 1.44 * pulse, 0, Math.PI * 2)
      ctx.fill()

      // 2. Outermost precision telemetry ticks (full mode)
      if (!orb.compact) {
        var tickR = baseR * 1.28
        var tickRot = orb.phase * 0.22
        for (var t = 0; t < 24; ++t) {
          var tang = tickRot + (t / 24) * Math.PI * 2
          var major = (t % 3 === 0)
          var rIn = tickR - (major ? 4.8 : 2.4)
          ctx.strokeStyle = Qt.rgba(c.r, c.g, c.b, major ? 0.65 : 0.24)
          ctx.lineWidth = major ? 1.3 : 0.9
          ctx.beginPath()
          ctx.moveTo(cx + Math.cos(tang) * rIn, cy + Math.sin(tang) * rIn)
          ctx.lineTo(cx + Math.cos(tang) * tickR, cy + Math.sin(tang) * tickR)
          ctx.stroke()
        }
      }

      // 3. Outer segmented HUD ring (clockwise) + 2 glowing orbital nodes
      var outerSegs = orb.compact ? 4 : 8
      ctx.save()
      ctx.translate(cx, cy)
      ctx.rotate(orb.phase * 0.55)
      ctx.lineWidth = orb.compact ? 1.9 : 2.6
      ctx.lineCap = "round"
      for (var i = 0; i < outerSegs; ++i) {
        var a0 = i * (Math.PI * 2 / outerSegs) + 0.12
        var a1 = a0 + (Math.PI * 2 / outerSegs) - 0.30
        ctx.strokeStyle = Qt.rgba(c.r, c.g, c.b, (i % 2 === 0 ? 0.94 : 0.38))
        ctx.beginPath()
        ctx.arc(0, 0, baseR * 1.13, a0, a1)
        ctx.stroke()
      }
      ctx.restore()

      if (!orb.compact && orb.alive) {
        for (var n = 0; n < 2; ++n) {
          var nang = -orb.phase * 0.72 + n * Math.PI
          var nx = cx + Math.cos(nang) * (baseR * 1.13)
          var ny = cy + Math.sin(nang) * (baseR * 1.13)
          ctx.fillStyle = Qt.rgba(c.r, c.g, c.b, 0.45)
          ctx.beginPath()
          ctx.arc(nx, ny, 4.2, 0, Math.PI * 2)
          ctx.fill()
          ctx.fillStyle = "rgba(255, 255, 255, 0.95)"
          ctx.beginPath()
          ctx.arc(nx, ny, 1.8, 0, Math.PI * 2)
          ctx.fill()
        }
      }

      // 4. Counter-rotating technical inner ring
      var innerSegs = orb.compact ? 6 : 12
      ctx.save()
      ctx.translate(cx, cy)
      ctx.rotate(-orb.phase * 0.92)
      ctx.lineWidth = orb.compact ? 1.4 : 1.8
      ctx.lineCap = "round"
      for (var j = 0; j < innerSegs; ++j) {
        var b0 = j * (Math.PI * 2 / innerSegs) + 0.08
        var b1 = b0 + (Math.PI * 2 / innerSegs) - 0.22
        ctx.strokeStyle = Qt.rgba(c.r, c.g, c.b, 0.56)
        ctx.beginPath()
        ctx.arc(0, 0, baseR * 0.87, b0, b1)
        ctx.stroke()
      }
      ctx.restore()

      // 5. Reactive voice waveform harmonics (full mode)
      if (!orb.compact) {
        var bars = 28
        var rStart = baseR * 0.63
        ctx.strokeStyle = Qt.rgba(c.r, c.g, c.b, 0.78)
        ctx.lineWidth = 1.7
        ctx.lineCap = "round"
        for (var k = 0; k < bars; ++k) {
          var ang = (k / bars) * Math.PI * 2
          var wave = Math.abs(Math.sin(ang * 3.0 + orb.phase * 2.5))
          var len = 2.4 + wave * 9.5 * orb.smoothLevel + (orb.stateName === "listening" ? 2.5 : 0.6)
          ctx.beginPath()
          ctx.moveTo(cx + Math.cos(ang) * rStart, cy + Math.sin(ang) * rStart)
          ctx.lineTo(cx + Math.cos(ang) * (rStart + len), cy + Math.sin(ang) * (rStart + len))
          ctx.stroke()
        }
      }

      // 6. Radiant plasma core disc
      var coreR = baseR * 0.54 * pulse
      var coreGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR)
      coreGrad.addColorStop(0.0, "rgba(255, 255, 255, 0.96)")
      coreGrad.addColorStop(0.30, Qt.rgba(c.r, c.g, c.b, 0.90))
      coreGrad.addColorStop(0.80, Qt.rgba(c.r, c.g, c.b, 0.30))
      coreGrad.addColorStop(1.0, Qt.rgba(c.r, c.g, c.b, 0.08))
      ctx.fillStyle = coreGrad
      ctx.beginPath()
      ctx.arc(cx, cy, coreR, 0, Math.PI * 2)
      ctx.fill()

      ctx.strokeStyle = Qt.rgba(c.r, c.g, c.b, 0.95)
      ctx.lineWidth = orb.compact ? 1.2 : 1.7
      ctx.beginPath()
      ctx.arc(cx, cy, coreR, 0, Math.PI * 2)
      ctx.stroke()

      if (!orb.compact) {
        ctx.strokeStyle = "rgba(255, 255, 255, 0.35)"
        ctx.lineWidth = 0.9
        ctx.beginPath()
        ctx.arc(cx, cy, coreR * 0.76, 0, Math.PI * 2)
        ctx.stroke()
      }
    }
  }
}
