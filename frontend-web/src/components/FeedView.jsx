import React, { useEffect, useRef, useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  Bookmark,
  BookOpen,
  ExternalLink,
  HelpCircle,
  LayoutGrid,
  RefreshCw,
  Search,
  Share2,
  Sparkles,
  Square,
  Sun,
  Moon,
  Palette,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'
import { downloadShareCardPng, extractCodeUrl, renderRichText } from '../lib/format'

const CHANNELS = [
  { key: 'all', label: '全部前沿' },
  { key: 'top', label: 'CCF-A & 顶会' },
  { key: 'llm', label: '大厂 & LLM' },
  { key: 'agent', label: 'Agent 架构' },
  { key: 'security', label: '安全攻防' },
  { key: 'code', label: '开源代码' },
]

export default function FeedView({
  papers,
  channel,
  loading,
  savedCount,
  theme,
  onCycleTheme,
  onSelectChannel,
  onRefresh,
  onLoadMore,
  onBookmark,
  onDeepRead,
  onOpenLibrary,
  onOpenCmd,
  onOpenImage,
  onEnrichWindow,
}) {
  const channelIdxRef = useRef((() => {
    try {
      const raw = localStorage.getItem('pw_channel_idx_v1')
      return raw ? JSON.parse(raw) : {}
    } catch {
      return {}
    }
  })())
  const [currentIdx, setCurrentIdx] = useState(() => channelIdxRef.current[channel] || 0)
  const [layoutMode, setLayoutMode] = useState(() => localStorage.getItem('pw_feed_layout') || 'immersive') // 'immersive' | 'grid'
  const [navDir, setNavDir] = useState('down')
  const wheelStateRef = useRef({ lastTs: 0, lastAbs: 0, lockedUntil: 0 })
  const seenReportedRef = useRef(new Set())
  const [skipToast, setSkipToast] = useState('')
  const touchRef = useRef({ active: false, idx: -1, startX: 0, startY: 0, startAtTop: true, startAtBottom: true })
  const [thumbStatus, setThumbStatus] = useState({}) // arxiv_id -> 'loaded' | 'error'

  function toggleLayoutMode() {
    setLayoutMode((m) => {
      const next = m === 'grid' ? 'immersive' : 'grid'
      try {
        localStorage.setItem('pw_feed_layout', next)
      } catch {}
      return next
    })
  }
  const [jargonBox, setJargonBox] = useState({}) // arxiv_id -> { term, text, loading }
  const jargonReqRef = useRef({}) // arxiv_id -> latest request sequence id

  async function explainTerm(p, term) {
    if (!term || !p?.arxiv_id) return
    if (jargonBox[p.arxiv_id]?.term === term && !jargonBox[p.arxiv_id]?.loading) {
      jargonReqRef.current[p.arxiv_id] = (jargonReqRef.current[p.arxiv_id] || 0) + 1
      setJargonBox((prev) => ({ ...prev, [p.arxiv_id]: null }))
      return
    }
    const reqId = (jargonReqRef.current[p.arxiv_id] || 0) + 1
    jargonReqRef.current[p.arxiv_id] = reqId
    setJargonBox((prev) => ({ ...prev, [p.arxiv_id]: { term, text: '正在查询百科...', loading: true } }))
    try {
      const res = await fetch('/api/feed/jargon', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ term, paper_title: p.title || '' }),
      })
      const d = await res.json()
      if (jargonReqRef.current[p.arxiv_id] !== reqId) return
      setJargonBox((prev) => ({
        ...prev,
        [p.arxiv_id]: { term, text: d.explanation || '', source: d.source || '', url: d.url || '', loading: false },
      }))
    } catch {
      if (jargonReqRef.current[p.arxiv_id] !== reqId) return
      setJargonBox((prev) => ({ ...prev, [p.arxiv_id]: { term, text: '查询失败，请稍后重试', loading: false } }))
    }
  }

  useEffect(() => {
    const saved = channelIdxRef.current[channel] || 0
    const nextIdx = papers.length > 0 ? Math.max(0, Math.min(saved, papers.length - 1)) : saved
    setCurrentIdx(nextIdx)
    setNavDir('down')
    if (papers.length > 0) onEnrichWindow(nextIdx)
  }, [channel])

  useEffect(() => {
    if (papers.length > 0) {
      if (currentIdx >= papers.length) {
        const clamped = papers.length - 1
        setCurrentIdx(clamped)
        onEnrichWindow(clamped)
      } else {
        onEnrichWindow(currentIdx)
      }
      if (currentIdx >= papers.length - 3) onLoadMore()
    }
  }, [currentIdx, papers.length])

  // Dwell >= 2s auto-report "seen" so future refreshes don't repeat papers
  useEffect(() => {
    const p = papers[currentIdx]
    if (!p?.arxiv_id || seenReportedRef.current.has(p.arxiv_id)) return
    const timer = setTimeout(() => {
      if (seenReportedRef.current.has(p.arxiv_id)) return
      seenReportedRef.current.add(p.arxiv_id)
      fetch('/api/feed/interact', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: p.arxiv_id,
          action: 'seen',
          domain_tag: p.domain_tag || '',
          organization: p.organization || '',
          title: p.title || '',
        }),
      }).catch(() => {})
    }, 2000)
    return () => clearTimeout(timer)
  }, [currentIdx, papers])

  function skipPaper(p) {
    if (!p?.arxiv_id) return
    seenReportedRef.current.add(p.arxiv_id)
    fetch('/api/feed/interact', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        paper_id: p.arxiv_id,
        action: 'skip',
        domain_tag: p.domain_tag || '',
        organization: p.organization || '',
        title: p.title || '',
      }),
    }).catch(() => {})
    const tag = p.domain_tag || '该类'
    const msg = `已减少「${tag}」推荐`
    setSkipToast(msg)
    setTimeout(() => setSkipToast((cur) => (cur === msg ? '' : cur)), 2200)
  }

  function boostPaper(p) {
    if (!p?.arxiv_id) return
    seenReportedRef.current.add(p.arxiv_id)
    fetch('/api/feed/interact', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        paper_id: p.arxiv_id,
        action: 'like',
        domain_tag: p.domain_tag || '',
        organization: p.organization || '',
        title: p.title || '',
      }),
    }).catch(() => {})
    const tag = p.domain_tag || '该类'
    const msg = `已增加「${tag}」类推荐`
    setSkipToast(msg)
    setTimeout(() => setSkipToast((cur) => (cur === msg ? '' : cur)), 2200)
  }

  useEffect(() => {
    const onKey = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        scrollToSlide(currentIdx + 1)
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        scrollToSlide(currentIdx - 1)
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        if (papers[currentIdx]) {
          onBookmark(papers[currentIdx])
          scrollToSlide(currentIdx + 1)
        }
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault()
        if (papers[currentIdx]) {
          skipPaper(papers[currentIdx])
          scrollToSlide(currentIdx + 1)
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [currentIdx, papers])

  function scrollToSlide(idx) {
    if (!papers.length) return
    const clamped = Math.max(0, Math.min(idx, papers.length - 1))
    if (clamped === currentIdx) return
    setNavDir(clamped > currentIdx ? 'down' : 'up')
    setCurrentIdx(clamped)
    channelIdxRef.current[channel] = clamped
    try {
      localStorage.setItem('pw_channel_idx_v1', JSON.stringify(channelIdxRef.current))
    } catch {}
  }

  function handleWheel(e) {
    const absY = Math.abs(e.deltaY)
    if (absY < 16) return
    // Nested Scroll Guard: let inner card scroll finish before switching slides
    const infoCol = e.target.closest?.('.feed-info-scroll')
    if (infoCol && infoCol.scrollHeight > infoCol.clientHeight + 2) {
      const atTop = infoCol.scrollTop <= 0 && e.deltaY < 0
      const atBottom = infoCol.scrollTop + infoCol.clientHeight >= infoCol.scrollHeight - 2 && e.deltaY > 0
      if (!atTop && !atBottom) return
    }
    e.preventDefault()
    const now = performance.now()
    const ws = wheelStateRef.current
    const dt = now - ws.lastTs
    const prevAbs = ws.lastAbs
    ws.lastTs = now
    ws.lastAbs = absY
    // Cooldown + trackpad inertia tail suppression (ignore decaying inertia after a swipe)
    if (now < ws.lockedUntil) return
    if (dt < 140 && absY <= prevAbs * 1.15 && absY < 45) return
    ws.lockedUntil = now + 420
    scrollToSlide(currentIdx + (e.deltaY > 0 ? 1 : -1))
  }

  function onPointerDown(e, idx) {
    if (e.pointerType !== 'touch' || e.target.closest('button, a, input')) return
    const infoCol = e.target.closest?.('.feed-info-scroll')
    const canScroll = Boolean(infoCol && infoCol.scrollHeight > infoCol.clientHeight + 4)
    touchRef.current = {
      active: true,
      idx,
      startX: e.clientX,
      startY: e.clientY,
      startAtTop: !canScroll || infoCol.scrollTop <= 4,
      startAtBottom: !canScroll || infoCol.scrollTop + infoCol.clientHeight >= infoCol.scrollHeight - 6,
    }
  }

  function onPointerMove() {}

  function onPointerUp(e) {
    if (!touchRef.current.active) return
    const { idx, startX, startY, startAtTop, startAtBottom } = touchRef.current
    touchRef.current.active = false
    const dx = (e?.clientX ?? startX) - startX
    const dy = (e?.clientY ?? startY) - startY
    if (Math.abs(dy) > 52 && Math.abs(dy) > Math.abs(dx) * 1.2) {
      if (dy < 0 && startAtBottom) scrollToSlide(idx + 1)
      else if (dy > 0 && startAtTop) scrollToSlide(idx - 1)
    }
  }

  const ThemeIcon = theme === 'dark' ? Sun : theme === 'ink' ? Palette : Moon

  return (
    <div className="fixed inset-0 z-40 flex flex-col bg-canvas ink-canvas">
      {/* Responsive Topbar: Single-Row on Desktop, Clean 2-Row on Mobile Portrait */}
      <header className="border-b border-line bg-surface ink-glass shrink-0">
        <div className="h-12 sm:h-14 px-3.5 sm:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 shrink-0">
            <button
              onClick={onOpenLibrary}
              className="flex items-center gap-2 text-ink font-semibold text-[15px] tracking-tight ink-serif hover:opacity-80 transition"
            >
              <BookOpen className="w-4 h-4 text-brand" />
              <span>Paper Wiki</span>
            </button>
            <button
              onClick={onOpenCmd}
              className="hidden md:inline-flex items-center gap-2 h-8 px-2.5 rounded-lg bg-subtle border border-line text-muted text-xs hover:text-ink hover:border-line-strong transition"
            >
              <Search className="w-3.5 h-3.5" />
              <span>搜索论文</span>
              <kbd className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-surface border border-line">⌘K</kbd>
            </button>
          </div>

          {/* Desktop Integrated Channel Tabs */}
          <nav className="hidden md:flex items-center gap-1 overflow-x-auto no-scrollbar">
            {CHANNELS.map((c) => {
              const active = channel === c.key
              return (
                <button
                  key={c.key}
                  onClick={() => onSelectChannel(c.key)}
                  className={`relative px-3 py-1.5 rounded-lg text-[13px] whitespace-nowrap transition-all duration-200 ${
                    active
                      ? 'bg-subtle text-ink font-semibold'
                      : 'text-muted hover:text-ink hover:bg-subtle/60'
                  }`}
                >
                  {c.label}
                  <span
                    className={`pointer-events-none absolute left-2.5 right-2.5 -bottom-[1px] h-[2px] rounded-full bg-brand transition-all duration-200 ${
                      active ? 'opacity-100 scale-x-100' : 'opacity-0 scale-x-50'
                    }`}
                  />
                </button>
              )
            })}
          </nav>

          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            <button
              onClick={onOpenCmd}
              title="搜索论文"
              className="md:hidden w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-subtle transition"
            >
              <Search className="w-4 h-4" />
            </button>
            <button
              onClick={toggleLayoutMode}
              title={layoutMode === 'grid' ? '切回单篇沉浸流' : '切到小红书式瀑布流（先挑后看）'}
              className="w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-subtle transition"
            >
              {layoutMode === 'grid' ? <Square className="w-4 h-4 text-brand" /> : <LayoutGrid className="w-4 h-4" />}
            </button>
            <button
              onClick={onRefresh}
              title="刷新论文池"
              className="w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-subtle transition"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-brand' : ''}`} />
            </button>
            <button
              onClick={onCycleTheme}
              title="切换主题（浅色 / 暗夜 / 黑金水墨）"
              className="w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-subtle transition"
            >
              <ThemeIcon className="w-4 h-4" />
            </button>
            <button
              onClick={onOpenLibrary}
              className="h-8 px-3 sm:px-3.5 rounded-lg bg-ink text-[var(--surface)] text-xs font-medium hover:opacity-90 transition flex items-center gap-1.5"
            >
              <span>工作台</span>
              {savedCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-brand text-white text-[10px] font-semibold">
                  {savedCount}
                </span>
              )}
            </button>
          </div>
        </div>

        {/* Mobile Dedicated Horizontal-Scroll Channel Bar */}
        <nav className="md:hidden flex items-center gap-1.5 px-3 pb-2.5 overflow-x-auto no-scrollbar">
          {CHANNELS.map((c) => {
            const active = channel === c.key
            return (
              <button
                key={c.key}
                onClick={() => onSelectChannel(c.key)}
                className={`px-3 py-1 rounded-full text-xs whitespace-nowrap transition-all shrink-0 ${
                  active
                    ? 'bg-brand text-white font-semibold'
                    : 'bg-subtle/75 text-prose hover:bg-subtle'
                }`}
              >
                {c.label}
              </button>
            )
          })}
        </nav>
      </header>

      {/* Silky Cross-Fade Stage (Zero Scroll-Snap Stutter!) */}
      <div
        onWheel={handleWheel}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        className="flex-1 overflow-hidden relative"
      >
        {loading && papers.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center px-6">
            <Sparkles className="w-6 h-6 text-brand mb-3 animate-pulse" />
            <div className="text-base font-semibold text-ink">正在拉取前沿论文发现流...</div>
            <p className="text-sm text-muted mt-1">约 2~3 秒出满屏论文卡片</p>
          </div>
        ) : papers.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center px-6">
            <div className="text-base font-semibold text-ink mb-2">暂无论文</div>
            <button
              onClick={toggleLayoutMode}
              title={layoutMode === 'grid' ? '切回单篇沉浸流' : '切到小红书式瀑布流（先挑后看）'}
              className="w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-ink hover:bg-subtle transition"
            >
              {layoutMode === 'grid' ? <Square className="w-4 h-4 text-brand" /> : <LayoutGrid className="w-4 h-4" />}
            </button>
            <button
              onClick={onRefresh}
              className="h-9 px-4 rounded-lg bg-brand text-white text-sm font-medium hover:opacity-90"
            >
              拉取今日论文流
            </button>
          </div>
        ) : layoutMode === 'grid' ? (
          <div
            onScroll={(e) => {
              const el = e.currentTarget
              if (el.scrollTop + el.clientHeight >= el.scrollHeight - 280) onLoadMore()
            }}
            className="h-full overflow-y-auto px-3 sm:px-6 py-4 sm:py-6"
          >
            <div className="max-w-[1360px] mx-auto grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4 gap-3 sm:gap-4 pb-12">
              {papers.map((p, i) => {
                const thumbUrl = `/api/thumb/${encodeURIComponent(p.arxiv_id || '')}?pdf_url=${encodeURIComponent(p.pdf_url || '')}`
                const isTop = Boolean(p.ccf_rank && (p.ccf_rank === 'CCF-A' || p.ccf_rank.includes('ICLR')))
                return (
                  <div
                    key={`${p.arxiv_id}-${i}`}
                    onClick={() => {
                      setCurrentIdx(i)
                      channelIdxRef.current[channel] = i
                      setLayoutMode('immersive')
                      try {
                        localStorage.setItem('pw_feed_layout', 'immersive')
                      } catch {}
                    }}
                    className="group rounded-2xl border border-line bg-surface ink-glass-card overflow-hidden flex flex-col cursor-pointer hover:border-brand/50 hover:shadow-md transition"
                  >
                    <div className="relative aspect-[3/4] bg-[var(--pdf-bg)] overflow-hidden flex items-center justify-center p-2.5">
                      {thumbStatus[p.arxiv_id] === 'error' ? (
                        <div className="w-full h-full rounded bg-surface border border-line/80 p-4 flex flex-col justify-between text-left">
                          <div className="pt-6 space-y-2">
                            <div className="text-[13px] font-bold text-ink ink-serif leading-snug line-clamp-4">
                              {p.title_zh || p.title}
                            </div>
                            <div className="text-[11px] text-muted line-clamp-2">
                              {p.organization || (p.authors || []).slice(0, 2).join(', ') || p.arxiv_id}
                            </div>
                          </div>
                          <div className="text-[10.5px] font-mono text-muted/80 border-t border-line/60 pt-2 truncate">
                            {p.venue || p.source || 'arXiv'} · {p.arxiv_id}
                          </div>
                        </div>
                      ) : (
                        <img
                          src={thumbUrl}
                          alt={p.title}
                          loading="lazy"
                          decoding="async"
                          className="w-full h-full object-contain rounded bg-white shadow-sm group-hover:scale-[1.02] transition-transform duration-300"
                          onError={() => setThumbStatus((s) => ({ ...s, [p.arxiv_id]: 'error' }))}
                        />
                      )}
                      <div className="absolute top-2.5 left-2.5 flex items-center gap-1">
                        {isTop && (
                          <span className="px-1.5 py-0.5 rounded bg-brand text-white text-[10px] font-semibold">
                            {p.ccf_rank}
                          </span>
                        )}
                        <span className="px-1.5 py-0.5 rounded bg-surface/90 backdrop-blur border border-line text-[10px] font-medium text-ink">
                          {p.domain_tag || 'LLM前沿'}
                        </span>
                      </div>
                    </div>
                    <div className="p-3 flex-1 flex flex-col justify-between gap-2">
                      <div>
                        <h3 className="text-[13px] font-semibold text-ink ink-serif leading-snug line-clamp-2">
                          {p.title_zh || p.title}
                        </h3>
                        {(p.highlight || p.problem) && (
                          <p className="text-[11.5px] text-muted mt-1.5 line-clamp-2 leading-relaxed">
                            {String(p.highlight || p.problem).replace(/\*\*/g, '')}
                          </p>
                        )}
                      </div>
                      <div className="flex items-center justify-between pt-1.5 border-t border-line/60 text-[11px] text-muted">
                        <span className="truncate">{p.venue || p.source || 'arXiv'}</span>
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            onBookmark(p)
                          }}
                          title="收藏至书架"
                          className="p-1 rounded hover:bg-subtle hover:text-brand shrink-0"
                        >
                          <Bookmark className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        ) : (
          [papers[currentIdx]].filter(Boolean).map((p) => {
            const idx = currentIdx
            const thumbUrl = `/api/thumb/${encodeURIComponent(p.arxiv_id || '')}?pdf_url=${encodeURIComponent(p.pdf_url || '')}`
            const isTop = Boolean(p.ccf_rank && (p.ccf_rank === 'CCF-A' || p.ccf_rank.includes('ICLR')))
            const kws = p.keywords || []
            const anchors = p.key_points && p.key_points.length ? p.key_points : kws

            return (
              <div
                key={`${p.arxiv_id}-${idx}`}
                className={`h-full flex items-stretch p-2.5 sm:p-4 md:p-6 ${
                  navDir === 'up' ? 'feed-enter-up' : 'feed-enter-down'
                }`}
              >
                <article
                  onPointerDown={(e) => onPointerDown(e, idx)}
                  style={{ contain: 'layout style' }}
                  className="relative w-full max-w-[1360px] mx-auto h-full rounded-2xl border border-line bg-surface ink-glass-card overflow-hidden grid grid-cols-1 lg:grid-cols-2"
                >
                  {skipToast && (
                    <div className="absolute bottom-6 left-1/2 -translate-x-1/2 z-30 px-4 py-1.5 rounded-full bg-[#1f1a14] text-white text-xs font-medium shadow-lg pointer-events-none">
                      {skipToast}
                    </div>
                  )}

                  {/* Left: Clean Gallery PDF Preview with Animated Paper Skeleton */}
                  <div className="hidden lg:flex relative items-center justify-center bg-[var(--pdf-bg)] border-r border-line p-8 overflow-hidden group">
                    {thumbStatus[p.arxiv_id] !== 'loaded' && thumbStatus[p.arxiv_id] !== 'error' && (
                      <div className="w-[76%] h-[88%] rounded-md bg-surface/90 border border-line p-8 flex flex-col gap-3 shadow-sm">
                        <div className="h-5 w-3/4 rounded skel mx-auto" />
                        <div className="h-3 w-1/2 rounded skel mx-auto mb-4" />
                        <div className="h-2.5 w-full rounded skel" />
                        <div className="h-2.5 w-11/12 rounded skel" />
                        <div className="h-2.5 w-10/12 rounded skel" />
                        <div className="flex-1 rounded-lg skel mt-4" />
                        <div className="text-[11px] text-center text-muted mt-1">正在渲染论文第 1 页高清预览...</div>
                      </div>
                    )}
                    {thumbStatus[p.arxiv_id] === 'error' ? (
                      <div className="text-center px-8">
                        <div className="text-lg font-semibold text-ink ink-serif mb-2">{p.title_zh || p.title}</div>
                        <div className="text-xs font-mono text-muted">{p.arxiv_id} · 点击「立即精读」查看完整 PDF</div>
                      </div>
                    ) : (
                      <img
                        src={thumbUrl}
                        alt={p.title}
                        loading={idx <= currentIdx + 2 ? 'eager' : 'lazy'}
                        decoding="async"
                        draggable={false}
                        onLoad={() => setThumbStatus((s) => ({ ...s, [p.arxiv_id]: 'loaded' }))}
                        onError={() => setThumbStatus((s) => ({ ...s, [p.arxiv_id]: 'error' }))}
                        onClick={() => onOpenImage(thumbUrl, p.title_zh || p.title)}
                        className={`h-full w-auto max-w-full object-contain rounded-md bg-white shadow-[0_14px_34px_-10px_rgba(15,23,42,0.22),0_2px_6px_rgba(15,23,42,0.08)] ring-1 ring-black/5 cursor-zoom-in transition-all duration-300 hover:scale-[1.012] ${
                          thumbStatus[p.arxiv_id] === 'loaded' ? 'opacity-100' : 'opacity-0 absolute'
                        }`}
                      />
                    )}
                    {thumbStatus[p.arxiv_id] === 'loaded' && (
                      <div className="absolute bottom-4 right-4 px-3 py-1 rounded-full bg-surface/90 backdrop-blur border border-line text-[11px] text-prose shadow-sm opacity-0 group-hover:opacity-100 transition duration-200 pointer-events-none">
                        点击查看大图
                      </div>
                    )}
                  </div>

                  {/* Right: Zero-Box-in-Box Editorial Dossier with Sticky Footer */}
                  <div className="flex flex-col min-h-0 overflow-hidden">
                    <div className="feed-info-scroll flex-1 min-h-0 overflow-y-auto no-scrollbar px-4 pt-4 pb-4 sm:px-7 sm:pt-6 md:px-10 md:pt-7">
                    {/* Quiet Metadata Line */}
                    <div className="flex items-center justify-between gap-3 mb-3">
                      <div className="flex items-center gap-2 flex-wrap text-xs">
                        {isTop && (
                          <span className="px-2 py-0.5 rounded-md bg-brand text-white font-semibold">
                            {p.ccf_rank}
                          </span>
                        )}
                        <span className="font-medium text-brand">{p.domain_tag || 'LLM 前沿'}</span>
                        {p.paper_kind && <span className="text-muted">· {p.paper_kind}</span>}
                        <span className="text-muted">· {p.venue || p.source || p.ccf_rank || 'arXiv'}</span>
                        {p.upvotes > 0 && <span className="text-muted">· HF {p.upvotes}</span>}
                      </div>
                      <div className="flex items-center gap-2.5 shrink-0">
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            onOpenImage(thumbUrl, p.title_zh || p.title)
                          }}
                          className="lg:hidden px-2 py-0.5 rounded-md border border-line text-[11px] text-prose hover:bg-subtle"
                        >
                          看封面
                        </button>
                        {p.github_url && (
                          <a
                            href={p.github_url}
                            target="_blank"
                            rel="noreferrer"
                            onClick={(e) => e.stopPropagation()}
                            className="inline-flex items-center gap-1 text-xs font-medium text-emerald hover:underline"
                          >
                            <span>GitHub{p.github_stars ? ` ${p.github_stars}` : ''}</span>
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                        {theme === 'ink' && (
                          <span
                            aria-hidden="true"
                            className="pointer-events-none select-none px-1.5 py-0.5 rounded-[4px] border border-[#9e3b2b]/55 text-[#9e3b2b]/80 text-[10.5px] font-semibold leading-none tracking-tight ink-serif rotate-[2deg] bg-[#9e3b2b]/[0.04]"
                          >
                            {isTop ? '顶会' : extractCodeUrl(p) ? '开源' : '前沿'}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Title & Authors */}
                    <h2 className="text-[22px] md:text-[24px] font-semibold tracking-tight leading-snug text-ink ink-serif">
                      {p.title_zh || p.title}
                    </h2>
                    <div className="text-xs text-muted mt-1.5 leading-relaxed">
                      {p.title}
                      {p.arxiv_id ? ` · ${p.arxiv_id}` : ''}
                    </div>
                    {(p.organization || (p.authors && p.authors.length > 0)) && (
                      <div className="text-xs text-muted mt-1 mb-5">
                        {p.organization && <span className="font-semibold text-ink">{p.organization} · </span>}
                        {(p.authors || []).slice(0, 5).join(', ')}
                      </div>
                    )}

                    {/* Body: Either Shimmer Skeleton or Clean Editorial Hierarchy */}
                    {!p.highlight && !p.method ? (
                      <div className="space-y-3 py-2 flex-1">
                        <div className="h-4 w-11/12 rounded skel" />
                        <div className="h-3.5 w-full rounded skel" />
                        <div className="h-3.5 w-4/5 rounded skel" />
                        <div className="h-3.5 w-10/12 rounded skel mt-5" />
                        <p className="text-xs text-muted pt-3 leading-relaxed">
                          {p.problem || p.raw_abstract}
                        </p>
                      </div>
                    ) : (
                      <div className="flex-1 space-y-5">
                        {/* Highlight Lead — Clean Left Accent, Zero Heavy Box */}
                        {p.highlight && (
                          <div className="pl-4 border-l-2 border-brand">
                            <p className="text-[15px] leading-relaxed font-medium text-ink">
                              {renderRichText(p.highlight, kws)}
                            </p>
                            {anchors.length > 0 && (
                              <div className="flex flex-wrap gap-x-3 gap-y-1 mt-2 text-xs text-brand font-medium">
                                {anchors.slice(0, 3).map((kp, i) => (
                                  <span key={i}>• {kp}</span>
                                ))}
                              </div>
                            )}
                          </div>
                        )}

                        {/* Concrete Example ("举个栗子") */}
                        {p.example && (
                          <div className="text-[13.5px] leading-relaxed text-prose bg-subtle/75 rounded-xl px-4 py-3">
                            <span className="font-semibold text-ink mr-2">举个栗子</span>
                            {renderRichText(p.example.replace(/^举个栗子[：:]\s*/, ''), kws)}
                          </div>
                        )}

                        {/* Before → After Technical Position */}
                        {p.before_after && (
                          <div className="text-[13px] leading-relaxed text-prose px-1">
                            <span className="font-semibold text-brand mr-2">技术坐标</span>
                            {renderRichText(p.before_after)}
                          </div>
                        )}

                        {/* Clean Swiss Typographic Specs — Zero Duplication */}
                        <div className="divide-y divide-line border-t border-line">
                          {p.background && (
                            <div className="grid grid-cols-1 sm:grid-cols-[64px_1fr] gap-1 sm:gap-3 py-3 sm:py-3.5 items-baseline">
                              <span className="text-xs font-semibold text-muted">00 背景</span>
                              <p className="text-[14px] leading-7 text-prose">
                                {renderRichText(p.background, kws)}
                              </p>
                            </div>
                          )}
                          <div className="grid grid-cols-1 sm:grid-cols-[64px_1fr] gap-1 sm:gap-3 py-3 sm:py-3.5 items-baseline">
                            <span className="text-xs font-semibold text-[var(--rose)]">01 问题</span>
                            <p className="text-[14px] leading-7 text-prose">
                              {renderRichText(p.problem, kws)}
                            </p>
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-[64px_1fr] gap-1 sm:gap-3 py-3 sm:py-3.5 items-baseline">
                            <span className="text-xs font-semibold text-brand">02 方法</span>
                            {p.method_steps && p.method_steps.length > 0 ? (
                              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                                {p.method_steps.slice(0, 3).map((st, si) => (
                                  <div key={si} className="rounded-lg bg-subtle/70 px-3 py-2 text-[13px] leading-6 text-prose">
                                    <span className="font-mono font-semibold text-brand mr-1.5">0{si + 1}</span>
                                    {st.replace(/^第[123一二三]步[：:]\s*/, '')}
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <p className="text-[14px] leading-7 text-prose">
                                {renderRichText(p.method, kws)}
                              </p>
                            )}
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-[64px_1fr] gap-1 sm:gap-3 py-3 sm:py-3.5 items-baseline">
                            <span className="text-xs font-semibold text-emerald">03 结论</span>
                            <p className="text-[14px] leading-7 text-prose">
                              {renderRichText(p.conclusion, kws)}
                            </p>
                          </div>
                        </div>

                        {p.takeaway && (
                          <div className="text-[13px] text-prose leading-relaxed">
                            <span className="font-semibold text-ink mr-2">可带走的启发</span>
                            {renderRichText(p.takeaway.replace(/^可带走的启发[：:]\s*/, ''))}
                          </div>
                        )}

                        {(p.sharp_take || p.worth_reading) && (
                          <div className="text-[13px] text-prose leading-relaxed">
                            <span className="font-semibold text-emerald mr-2">
                              {p.sharp_take ? '锐评' : '速判'}
                            </span>
                            {renderRichText((p.sharp_take || p.worth_reading).replace(/^硬核锐评[：:]\s*/, ''))}
                          </div>
                        )}

                        {/* Interactive Jargon Pills ("黑话秒懂") */}
                        {kws.length > 0 && (
                          <div onPointerDown={(e) => e.stopPropagation()} className="pt-1 space-y-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-[11px] text-muted inline-flex items-center gap-1 mr-1">
                                <HelpCircle className="w-3 h-3" />
                                <span>黑话秒懂</span>
                              </span>
                              {kws.slice(0, 4).map((kw) => (
                                <button
                                  key={kw}
                                  onClick={() => explainTerm(p, kw)}
                                  className={`px-2.5 py-0.5 rounded-full text-[11.5px] border transition ${
                                    jargonBox[p.arxiv_id]?.term === kw
                                      ? 'bg-brand text-white border-brand'
                                      : 'bg-subtle/70 border-line text-prose hover:border-brand hover:text-brand'
                                  }`}
                                >
                                  {kw}
                                </button>
                              ))}
                            </div>
                            {jargonBox[p.arxiv_id] && (
                              <div className="rounded-lg bg-subtle/90 border border-line px-3 py-2 text-xs leading-6 text-prose flex items-start justify-between gap-2">
                                <div>
                                  <strong className="text-ink mr-1.5">{jargonBox[p.arxiv_id].term}：</strong>
                                  {jargonBox[p.arxiv_id].text}
                                </div>
                                {jargonBox[p.arxiv_id].url && (
                                  <a
                                    href={jargonBox[p.arxiv_id].url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="text-brand hover:underline shrink-0 inline-flex items-center gap-0.5"
                                  >
                                    <span>{jargonBox[p.arxiv_id].source || '查看'}</span>
                                    <ExternalLink className="w-3 h-3" />
                                  </a>
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}

                    </div>

                    {/* Clean Sticky Editorial Footer (Always Visible Without Scrolling!) */}
                    <div className="shrink-0 px-4 sm:px-7 md:px-10 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] border-t border-line/80 bg-surface flex items-center justify-between gap-2">
                      <div className="inline-flex items-center rounded-full border border-line/80 bg-subtle/40 p-0.5">
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            scrollToSlide(idx - 1)
                          }}
                          disabled={idx === 0}
                          className="h-7 px-2.5 rounded-full inline-flex items-center gap-1 text-xs text-prose hover:bg-surface hover:text-ink disabled:opacity-30 transition"
                          title="上一篇（快捷键 ↑）"
                        >
                          <ArrowUp className="w-3.5 h-3.5" />
                          <span className="hidden sm:inline">上一篇</span>
                        </button>
                        <span className="w-px h-3.5 bg-line/80" />
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            scrollToSlide(idx + 1)
                          }}
                          className="h-7 px-2.5 rounded-full inline-flex items-center gap-1 text-xs text-prose hover:bg-surface hover:text-ink transition"
                          title="下一篇（快捷键 ↓）"
                        >
                          <ArrowDown className="w-3.5 h-3.5" />
                          <span className="hidden sm:inline">下一篇</span>
                        </button>
                      </div>
                      <div className="flex items-center gap-1 sm:gap-1.5">
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            boostPaper(p)
                          }}
                          title="多推这类论文（提高该领域权重）"
                          className="h-8 px-2.5 rounded-full text-xs text-muted hover:text-brand hover:bg-[var(--brand-soft)] transition inline-flex items-center gap-1"
                        >
                          <ThumbsUp className="w-3.5 h-3.5" />
                          <span className="hidden sm:inline">多推</span>
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            skipPaper(p)
                            scrollToSlide(idx + 1)
                          }}
                          title="减少此类推荐（快捷键 ←）"
                          className="h-8 px-2.5 rounded-full text-xs text-muted hover:text-ink hover:bg-subtle transition inline-flex items-center gap-1"
                        >
                          <ThumbsDown className="w-3.5 h-3.5" />
                          <span className="hidden sm:inline">少推</span>
                        </button>
                        {extractCodeUrl(p) && (
                          <a
                            href={extractCodeUrl(p)}
                            target="_blank"
                            rel="noreferrer"
                            onClick={(e) => e.stopPropagation()}
                            title="打开官方开源代码仓库"
                            className="h-8 px-2.5 rounded-full text-xs text-muted hover:text-brand hover:bg-subtle transition inline-flex items-center gap-1"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                            <span className="hidden sm:inline">Code</span>
                          </a>
                        )}
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            downloadShareCardPng(
                              {
                                id: p.arxiv_id,
                                badge: [p.ccf_rank, p.domain_tag].filter(Boolean).join(' · '),
                                titleZh: p.title_zh || p.title,
                                subtitle: `${p.title || ''} · ${p.arxiv_id || ''}`,
                                highlight: p.highlight || '',
                                example: p.example || '',
                                problem: p.problem || '',
                                method: p.method || '',
                                conclusion: p.conclusion || '',
                                sharpTake: p.sharp_take || p.worth_reading || '',
                              },
                              theme
                            )
                          }}
                          title="生成分享图"
                          className="h-8 px-2.5 rounded-full text-xs text-muted hover:text-ink hover:bg-subtle transition inline-flex items-center gap-1"
                        >
                          <Share2 className="w-3.5 h-3.5" />
                          <span className="hidden sm:inline">分享</span>
                        </button>
                        <span className="hidden sm:inline-block w-px h-4 bg-line/80 mx-1" />
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            onBookmark(p)
                            scrollToSlide(idx + 1)
                          }}
                          className="h-8 px-3 rounded-full bg-subtle/90 text-xs font-medium text-ink hover:bg-subtle transition inline-flex items-center gap-1"
                        >
                          <Bookmark className="w-3.5 h-3.5" />
                          <span>收藏</span>
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation()
                            onDeepRead(p)
                          }}
                          className="h-8 px-4 rounded-full bg-brand text-white text-xs font-semibold shadow-sm hover:opacity-95 active:scale-[0.98] transition"
                        >
                          立即精读
                        </button>
                      </div>
                    </div>
                  </div>
                </article>
              </div>
            )
          })
        )}
      </div>
      {/* Floating Wide-Screen Right Vertical Action Rail (TikTok-style) */}
      {papers.length > 0 && (
        <div className="hidden 2xl:flex fixed right-7 top-1/2 -translate-y-1/2 z-50 flex-col items-center gap-3">
          <button
            onClick={() => scrollToSlide(currentIdx - 1)}
            disabled={currentIdx === 0}
            title="上一篇 (↑)"
            className="w-11 h-11 rounded-full bg-surface/85 ink-glass border border-line shadow-md flex items-center justify-center text-ink hover:border-brand hover:text-brand disabled:opacity-35 transition"
          >
            <ArrowUp className="w-4 h-4" />
          </button>
          <button
            onClick={() => {
              if (papers[currentIdx]) {
                onBookmark(papers[currentIdx])
                scrollToSlide(currentIdx + 1)
              }
            }}
            title="收藏至书架 (→)"
            className="w-11 h-11 rounded-full bg-surface/85 ink-glass border border-line shadow-md flex items-center justify-center text-ink hover:border-brand hover:text-brand transition"
          >
            <Bookmark className="w-4 h-4" />
          </button>
          <button
            onClick={() => papers[currentIdx] && onDeepRead(papers[currentIdx])}
            title="立即进入双栏精读"
            className="w-11 h-11 rounded-full bg-brand text-white shadow-md flex items-center justify-center hover:opacity-90 transition"
          >
            <BookOpen className="w-4 h-4" />
          </button>
          <button
            onClick={() => scrollToSlide(currentIdx + 1)}
            title="下一篇 (↓)"
            className="w-11 h-11 rounded-full bg-surface/85 ink-glass border border-line shadow-md flex items-center justify-center text-ink hover:border-brand hover:text-brand transition"
          >
            <ArrowDown className="w-4 h-4" />
          </button>
        </div>
      )}
    </div>
  )
}
