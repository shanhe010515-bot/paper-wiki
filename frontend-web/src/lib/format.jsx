import React from 'react'

export function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/**
 * Render clean inline emphasis (**bold**, 【tag】, numbers, optional card keywords)
 * as safe React nodes without noisy boxes.
 */
export function renderRichText(text, keywords = []) {
  const raw = String(text || '')
  if (!raw) return null
  const parts = raw.split(/(\*\*[^*]{2,48}\*\*|【[^】]{2,20}】|[+-<>≤≥]?\d+(?:\.\d+)?(?:%|x\b|倍|万|亿|[KMBT]\b(?:\/\d+[KMBT]\b)*))/g)
  return parts.map((seg, i) => {
    if (!seg) return null
    if (seg.startsWith('**') && seg.endsWith('**')) {
      return (
        <strong key={i} className="font-semibold text-ink">
          {seg.slice(2, -2)}
        </strong>
      )
    }
    if (seg.startsWith('【') && seg.endsWith('】')) {
      return (
        <strong key={i} className="font-semibold text-ink">
          {seg}
        </strong>
      )
    }
    if (/^[+-<>≤≥]?\d+(?:\.\d+)?(?:%|x\b|倍|万|亿|[KMBT]\b(?:\/\d+[KMBT]\b)*)$/.test(seg)) {
      return (
        <span key={i} className="font-mono text-[0.92em] font-semibold text-brand bg-[var(--brand-soft)] px-1 py-0.5 rounded">
          {seg}
        </span>
      )
    }
    // Subtle underline for card keywords if present
    if (keywords && keywords.length) {
      const kws = keywords.filter((k) => k && k.length >= 2)
      if (kws.length) {
        const re = new RegExp(`(${kws.map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'g')
        const sub = seg.split(re)
        if (sub.length > 1) {
          return (
            <React.Fragment key={i}>
              {sub.map((s, j) =>
                kws.includes(s) ? (
                  <span key={j} className="font-medium text-ink underline decoration-[var(--brand)]/40 underline-offset-4">
                    {s}
                  </span>
                ) : (
                  s
                )
              )}
            </React.Fragment>
          )
        }
      }
    }
    return seg
  })
}

export function extractCodeUrl(paper) {
  if (!paper) return ''
  if (paper.code_url && /^https?:\/\//i.test(paper.code_url)) return paper.code_url
  if (paper.github_url && /^https?:\/\//i.test(paper.github_url)) return paper.github_url
  const hay = [
    paper.raw_abstract,
    paper.abstract,
    paper.one_liner,
    paper.method,
    paper.conclusion,
    paper.problem,
  ]
    .filter(Boolean)
    .join(' ')
  const m = hay.match(/https?:\/\/(?:github\.com|gitlab\.com|huggingface\.co\/(?:spaces|models))\/[^\s),.;"'>]+/i)
  return m ? m[0].replace(/[.,;)]+$/, '') : ''
}

export function downloadShareCardPng(card, theme = 'light') {
  const isInk = theme === 'ink'
  const isDark = theme === 'dark'
  const palette = isInk
    ? {
        bgOuter: '#1c1814',
        bgCard: '#f6f1e6',
        border: '#c9b38c',
        accent: '#8c6d32',
        accentSoft: 'rgba(140,109,50,0.10)',
        title: '#1f1a14',
        body: '#3b3329',
        muted: '#786b59',
        serif: '"Noto Serif SC", "Songti SC", Georgia, serif',
      }
    : isDark
      ? {
          bgOuter: '#0b0c0e',
          bgCard: '#141518',
          border: '#27292e',
          accent: '#818cf8',
          accentSoft: 'rgba(129,140,248,0.12)',
          title: '#f4f4f5',
          body: '#d4d4d8',
          muted: '#a1a1aa',
          serif: 'sans-serif',
        }
      : {
          bgOuter: '#fafafa',
          bgCard: '#ffffff',
          border: '#e4e4e7',
          accent: '#4f46e5',
          accentSoft: 'rgba(79,70,229,0.06)',
          title: '#111827',
          body: '#374151',
          muted: '#6b7280',
          serif: 'sans-serif',
        }

  const W = 960
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = 1120
  const ctx = canvas.getContext('2d')
  const wrap = (text, maxW, font) => {
    ctx.font = font
    const chars = String(text || '').replace(/\*\*/g, '').split('')
    const lines = []
    let line = ''
    for (const ch of chars) {
      if (ctx.measureText(line + ch).width > maxW && line) {
        lines.push(line)
        line = ch
      } else line += ch
    }
    if (line) lines.push(line)
    return lines
  }

  ctx.fillStyle = palette.bgOuter
  ctx.fillRect(0, 0, W, canvas.height)
  ctx.fillStyle = palette.bgCard
  ctx.strokeStyle = palette.border
  ctx.lineWidth = isInk ? 3 : 2
  ctx.beginPath()
  ctx.roundRect(40, 40, W - 80, canvas.height - 80, 20)
  ctx.fill()
  ctx.stroke()

  if (isInk) {
    ctx.strokeStyle = 'rgba(140,109,50,0.28)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.roundRect(54, 54, W - 108, canvas.height - 108, 14)
    ctx.stroke()
  }

  let y = 108
  ctx.fillStyle = palette.accent
  ctx.font = '600 19px sans-serif'
  ctx.fillText(`PAPER WIKI · ${card.badge || '前沿论文速读'}`, 84, y)
  y += 48
  ctx.fillStyle = palette.title
  for (const l of wrap(card.titleZh || card.title, W - 168, `700 34px ${palette.serif}`).slice(0, 3)) {
    ctx.fillText(l, 84, y)
    y += 46
  }
  ctx.fillStyle = palette.muted
  ctx.font = '400 17px sans-serif'
  ctx.fillText(String(card.subtitle || '').slice(0, 82), 84, y + 4)
  y += 42

  const hlLines = wrap(card.highlight || '', W - 210, '500 22px sans-serif').slice(0, 3)
  const hlH = Math.max(84, hlLines.length * 34 + 38)
  ctx.fillStyle = palette.accentSoft
  ctx.beginPath()
  ctx.roundRect(84, y, W - 168, hlH, 14)
  ctx.fill()
  ctx.fillStyle = palette.accent
  ctx.fillRect(84, y + 14, 4, hlH - 28)
  ctx.fillStyle = palette.title
  ctx.font = '500 22px sans-serif'
  hlLines.forEach((l, i) => ctx.fillText(l, 108, y + 40 + i * 34))
  y += hlH + 34

  const rows = [
    ['问题', card.problem],
    ['方法', card.method],
    ['结论', card.conclusion],
    ...(card.sharpTake ? [['锐评', card.sharpTake.replace(/^硬核锐评[：:]\s*/, '')]] : []),
  ].filter(([, v]) => v)

  for (const [label, val] of rows) {
    ctx.fillStyle = palette.accent
    ctx.font = '700 18px sans-serif'
    ctx.fillText(label, 84, y)
    ctx.fillStyle = palette.body
    const lines = wrap(val, W - 240, '400 19px sans-serif').slice(0, 3)
    lines.forEach((l, i) => ctx.fillText(l, 150, y + i * 29))
    y += Math.max(46, lines.length * 29 + 18)
  }

  ctx.fillStyle = palette.muted
  ctx.font = '400 15px sans-serif'
  ctx.fillText('Generated by Paper Wiki · 每日学术前沿与精读工作台', 84, canvas.height - 74)

  const link = document.createElement('a')
  link.download = `paper-wiki-${(card.id || 'card').replace(/[^a-zA-Z0-9._-]/g, '')}.png`
  link.href = canvas.toDataURL('image/png')
  link.click()
}
