import React, { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  Bookmark,
  BookOpen,
  Check,
  FileText,
  Headphones,
  Layers,
  MessageSquare,
  Moon,
  Palette,
  Radar,
  RefreshCw,
  Search,
  Settings,
  Share2,
  Sun,
} from 'lucide-react'
import FeedView from './components/FeedView'
import LibraryView from './components/LibraryView'
import RadarView from './components/RadarView'
import ReaderView from './components/ReaderView'
import {
  CommandPaletteModal,
  CompareModal,
  ExportModal,
  ImagePreviewModal,
  SettingsModal,
  WikiIntelModal,
} from './components/Modals'

const THEMES = ['light', 'dark', 'ink']
const FEED_CACHE_KEY = 'pw_feed_cache_v1'
const PREFETCH_CHANNELS = ['top', 'llm', 'agent', 'security', 'code']
const VALID_CHANNELS = new Set(['all', 'top', 'llm', 'agent', 'security', 'code'])
const VALID_LIB_TABS = new Set(['cached', 'saved', 'ingested'])

function parseHashRoute() {
  const raw = (window.location.hash || '').replace(/^#\/?/, '')
  const [seg1, seg2] = raw.split('/').map((s) => decodeURIComponent(s || ''))
  if (seg1 === 'library') {
    return { view: 'library', libTab: VALID_LIB_TABS.has(seg2) ? seg2 : 'cached' }
  }
  if (seg1 === 'radar') {
    return { view: 'radar' }
  }
  if (seg1 === 'paper' && seg2) {
    return { view: 'reader', paperId: seg2 }
  }
  if (seg1 === 'feed') {
    return { view: 'feed', channel: VALID_CHANNELS.has(seg2) ? seg2 : 'all' }
  }
  return { view: 'feed', channel: 'all' }
}

function buildHashRoute(view, feedChannel, libTab, paperId) {
  if (view === 'library') return `#/library/${libTab || 'cached'}`
  if (view === 'radar') return '#/radar'
  if (view === 'reader' && paperId) return `#/paper/${encodeURIComponent(paperId)}`
  return `#/feed/${feedChannel || 'all'}`
}

function readLocalFeedCache() {
  try {
    const raw = localStorage.getItem(FEED_CACHE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

let _feedCacheTimer = null
let _pendingFeedCache = null

function flushLocalFeedCache() {
  _feedCacheTimer = null
  const cacheObj = _pendingFeedCache
  _pendingFeedCache = null
  if (!cacheObj) return
  const doWrite = () => {
    try {
      const slim = {}
      for (const [k, v] of Object.entries(cacheObj)) {
        if (v && Array.isArray(v.papers) && v.papers.length > 0) {
          slim[k] = { papers: v.papers.slice(0, 30), page: v.page || 2 }
        }
      }
      localStorage.setItem(FEED_CACHE_KEY, JSON.stringify(slim))
    } catch {}
  }
  if (typeof window !== 'undefined' && typeof window.requestIdleCallback === 'function') {
    window.requestIdleCallback(doWrite, { timeout: 2000 })
  } else {
    doWrite()
  }
}

function writeLocalFeedCache(cacheObj) {
  _pendingFeedCache = cacheObj
  if (_feedCacheTimer) clearTimeout(_feedCacheTimer)
  _feedCacheTimer = setTimeout(flushLocalFeedCache, 1200)
}

export default function App() {
  const initRouteRef = useRef(null)
  if (initRouteRef.current === null) {
    initRouteRef.current = parseHashRoute()
  }
  const [theme, setTheme] = useState(() => localStorage.getItem('pw_theme') || 'light')
  const [view, setView] = useState(() => initRouteRef.current.view || 'feed') // 'feed' | 'library' | 'radar' | 'reader'
  const [libTab, setLibTab] = useState(() => initRouteRef.current.libTab || 'cached') // 'cached' | 'saved' | 'ingested'
  const [filterQuery, setFilterQuery] = useState('')

  const [statusMeta, setStatusMeta] = useState({ model: '—', notes_count: 0 })
  const [cachedPapers, setCachedPapers] = useState([])
  const [savedPapers, setSavedPapers] = useState([])
  const [selectedIds, setSelectedIds] = useState(new Set())

  const initialCache = useRef(null)
  if (initialCache.current === null) {
    initialCache.current = readLocalFeedCache()
  }

  const initCh = initRouteRef.current.channel || 'all'
  const [feedPapers, setFeedPapers] = useState(() => initialCache.current?.[initCh]?.papers || initialCache.current?.all?.papers || [])
  const [feedChannel, setFeedChannel] = useState(initCh)
  const [feedPage, setFeedPage] = useState(() => initialCache.current?.[initCh]?.page || initialCache.current?.all?.page || 1)
  const [feedLoading, setFeedLoading] = useState(() => !(initialCache.current?.[initCh]?.papers?.length > 0))
  const enrichingRef = useRef(new Set())
  const preloadedThumbsRef = useRef(new Set())
  const loadingMoreRef = useRef(false)
  const channelCacheRef = useRef(initialCache.current || {}) // channel -> { papers, page }
  const channelReqRef = useRef(0)
  const activeChannelRef = useRef(initCh)

  const [radarData, setRadarData] = useState(null)
  const [radarLoading, setRadarLoading] = useState(false)

  const [currentPaper, setCurrentPaper] = useState(null)
  const [qaHistory, setQaHistory] = useState([])
  const [banner, setBanner] = useState(null)
  const [toast, setToast] = useState('')

  const [audioUrl, setAudioUrl] = useState('')
  const [audioBusy, setAudioBusy] = useState(false)
  const audioRef = useRef(null)

  const [cmdOpen, setCmdOpen] = useState(false)
  const [wikiOpen, setWikiOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [compareState, setCompareState] = useState({ open: false, loading: false, data: null })
  const [previewImg, setPreviewImg] = useState(null)

  useEffect(() => {
    document.body.setAttribute('data-theme', theme)
    localStorage.setItem('pw_theme', theme)
  }, [theme])

  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((v) => !v)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function showToast(msg) {
    setToast(msg)
    setTimeout(() => setToast((cur) => (cur === msg ? '' : cur)), 3400)
  }

  function cycleTheme() {
    setTheme((t) => THEMES[(THEMES.indexOf(t) + 1) % THEMES.length])
  }

  async function refreshStatus() {
    try {
      const res = await fetch('/api/status')
      const d = await res.json()
      setCachedPapers(d.cached_papers || [])
      setStatusMeta({ model: d.model || '—', notes_count: d.notes_count || 0 })
    } catch {}
  }

  async function refreshSaved() {
    try {
      const res = await fetch('/api/saved')
      if (!res.ok) return
      const d = await res.json()
      setSavedPapers(d.papers || [])
    } catch {}
  }

  async function prefetchAllChannels() {
    const queue = PREFETCH_CHANNELS.filter((ch) => !(channelCacheRef.current[ch]?.papers?.length > 0))
    const workers = [0, 1].map(async () => {
      while (queue.length > 0) {
        const ch = queue.shift()
        if (!ch || channelCacheRef.current[ch]?.papers?.length > 0) continue
        try {
          const res = await fetch('/api/feed/more', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ page: 1, channel: ch, exclude_ids: [] }),
          })
          if (!res.ok) continue
          const d = await res.json()
          const list = d.papers || []
          if (list.length > 0) {
            channelCacheRef.current[ch] = { papers: list, page: 2 }
            writeLocalFeedCache(channelCacheRef.current)
          }
        } catch {}
      }
    })
    await Promise.all(workers)
  }

  async function loadInitialFeed() {
    const hasLocal = channelCacheRef.current.all?.papers?.length > 0
    if (!hasLocal) setFeedLoading(true)
    try {
      const res = await fetch('/api/feed/latest')
      const d = await res.json()
      if (d?.papers?.length) {
        if (activeChannelRef.current === 'all') {
          setFeedPapers(d.papers)
          setFeedPage(2)
        }
        channelCacheRef.current.all = { papers: d.papers, page: 2 }
        writeLocalFeedCache(channelCacheRef.current)
      } else if (!hasLocal) {
        await refreshFeedPool()
      }
    } catch {
      if (!hasLocal) await refreshFeedPool()
    } finally {
      if (activeChannelRef.current === 'all') setFeedLoading(false)
      setTimeout(() => prefetchAllChannels(), 3500)
    }
  }

  async function refreshFeedPool() {
    setFeedLoading(true)
    activeChannelRef.current = 'all'
    setFeedChannel('all')
    channelCacheRef.current = {}
    try {
      const res = await fetch('/api/feed/refresh', { method: 'POST' })
      const d = await res.json()
      const list = d.papers || []
      setFeedPapers(list)
      setFeedPage(2)
      channelCacheRef.current.all = { papers: list, page: 2 }
      writeLocalFeedCache(channelCacheRef.current)
    } catch (e) {
      showToast('拉取失败：' + e.message)
    } finally {
      setFeedLoading(false)
    }
  }

  async function selectChannel(ch) {
    activeChannelRef.current = ch
    setFeedChannel(ch)
    const reqId = ++channelReqRef.current

    // Instant 0ms switch if this channel is already cached in memory or localStorage!
    const cached = channelCacheRef.current[ch]
    if (cached && cached.papers && cached.papers.length > 0) {
      setFeedLoading(false)
      setFeedPapers([...cached.papers])
      setFeedPage(cached.page || 2)
      return
    }

    if (ch === 'all') {
      loadInitialFeed()
      return
    }
    setFeedLoading(true)
    setFeedPapers([])
    try {
      const res = await fetch('/api/feed/more', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ page: 1, channel: ch, exclude_ids: [] }),
      })
      const d = await res.json()
      const list = d.papers || []
      channelCacheRef.current[ch] = { papers: list, page: 2 }
      writeLocalFeedCache(channelCacheRef.current)
      if (channelReqRef.current !== reqId) return
      setFeedPapers(list)
      setFeedPage(2)
    } finally {
      if (channelReqRef.current === reqId) setFeedLoading(false)
    }
  }

  async function loadMoreFeed() {
    if (loadingMoreRef.current) return
    loadingMoreRef.current = true
    const ch = feedChannel
    try {
      const exclude = feedPapers.map((p) => p.arxiv_id).filter(Boolean)
      const res = await fetch('/api/feed/more', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ page: feedPage, channel: ch, exclude_ids: exclude }),
      })
      const d = await res.json()
      if (d?.papers?.length) {
        setFeedPapers((prev) => {
          const next = [...prev, ...d.papers]
          channelCacheRef.current[ch] = { papers: next, page: feedPage + 1 }
          writeLocalFeedCache(channelCacheRef.current)
          return next
        })
        setFeedPage((p) => p + 1)
      }
    } finally {
      loadingMoreRef.current = false
    }
  }

  function enrichWindow(centerIdx) {
    const ch = activeChannelRef.current
    const list = channelCacheRef.current[ch]?.papers || feedPapers
    for (let i = centerIdx; i <= Math.min(centerIdx + 2, list.length - 1); i++) {
      const p = list[i]
      if (!p) continue
      // Pre-warm PDF Page-1 thumbnail for current + next 2 cards (deduplicated, zero LLM cost)
      if (p.arxiv_id && !preloadedThumbsRef.current.has(p.arxiv_id)) {
        preloadedThumbsRef.current.add(p.arxiv_id)
        const pre = new Image()
        pre.decoding = 'async'
        pre.src = `/api/thumb/${encodeURIComponent(p.arxiv_id)}?pdf_url=${encodeURIComponent(p.pdf_url || '')}`
      }
      if ((p.highlight && p.method && p.example && p.background) || enrichingRef.current.has(p.arxiv_id)) continue
      enrichingRef.current.add(p.arxiv_id)
      fetch('/api/feed/enrich', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          arxiv_id: p.arxiv_id,
          title: p.title || '',
          abstract: p.raw_abstract || p.problem || '',
        }),
      })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (!data || !data.highlight) return
          const updater = (arr) =>
            arr.map((item) => (item.arxiv_id === p.arxiv_id ? { ...item, ...data, enriched: true } : item))
          if (channelCacheRef.current[ch]?.papers) {
            channelCacheRef.current[ch].papers = updater(channelCacheRef.current[ch].papers)
            writeLocalFeedCache(channelCacheRef.current)
          }
          if (activeChannelRef.current === ch) {
            setFeedPapers((prev) => updater(prev))
          }
        })
        .catch(() => {})
        .finally(() => enrichingRef.current.delete(p.arxiv_id))
    }
  }

  const routeReadyRef = useRef(false)

  useEffect(() => {
    refreshStatus()
    refreshSaved()
    loadInitialFeed()

    const applyRoute = () => {
      const r = parseHashRoute()
      if (r.view === 'library') {
        setLibTab(r.libTab || 'cached')
        setView('library')
      } else if (r.view === 'radar') {
        setView('radar')
        loadRadar()
      } else if (r.view === 'reader' && r.paperId) {
        setCurrentPaper((cur) => {
          if (cur && cur.paper_id === r.paperId) {
            setView('reader')
            return cur
          }
          openCachedPaper(r.paperId)
          return cur
        })
      } else {
        setView('feed')
        if (r.channel && r.channel !== activeChannelRef.current) {
          selectChannel(r.channel)
        }
      }
    }

    if (window.location.hash) {
      applyRoute()
    } else {
      window.history.replaceState(null, '', '#/feed/all')
    }
    routeReadyRef.current = true

    window.addEventListener('hashchange', applyRoute)
    return () => window.removeEventListener('hashchange', applyRoute)
  }, [])

  useEffect(() => {
    if (!routeReadyRef.current) return
    if (view === 'reader' && !currentPaper?.paper_id) return
    const targetHash = buildHashRoute(view, feedChannel, libTab, currentPaper?.paper_id)
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash
    }
  }, [view, feedChannel, libTab, currentPaper?.paper_id])

  async function bookmarkPaper(p) {
    try {
      await fetch('/api/saved', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: p.arxiv_id || p.pdf_url || '',
          title: p.title || '',
          title_zh: p.title_zh || '',
          domain_tag: p.domain_tag || '',
          ccf_rank: p.ccf_rank || '',
          organization: p.organization || '',
          authors: p.authors || [],
          highlight: p.highlight || p.one_liner || p.problem || '',
          pdf_url: p.pdf_url || '',
        }),
      })
      showToast(`已收藏至想看书架：《${(p.title_zh || p.title || '').slice(0, 22)}》`)
      refreshSaved()
    } catch {}
  }

  async function openCachedPaper(paperId) {
    setAudioUrl('')
    try {
      const res = await fetch(`/api/papers/${encodeURIComponent(paperId)}`)
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '加载失败')
      setCurrentPaper(d)
      setQaHistory([])
      setView('reader')
    } catch (e) {
      showToast(e.message)
    }
  }

  async function analyzeArxiv(input, pdfUrl = '', titleHint = '', previewPaper = null) {
    const pid = String(input || '').trim()
    const instantPdfUrl = `/api/pdf/instant/${encodeURIComponent(pid)}?pdf_url=${encodeURIComponent(pdfUrl || '')}`
    setAudioUrl('')
    setQaHistory([])
    setBanner(null)
    // Scheme B: Enter ReaderView immediately so user can read the PDF while LLM deep-reads in background!
    setCurrentPaper({
      paper_id: pid,
      title: previewPaper?.title_zh || previewPaper?.title || titleHint || pid,
      pdf_url: instantPdfUrl,
      analyzing: true,
      analysis: {
        one_liner: previewPaper?.highlight || previewPaper?.title || '正在深度精读全篇，可先翻阅左侧原版 PDF...',
        problem_and_motivation: previewPaper?.problem || '',
        method_overview: previewPaper?.method || '',
        evaluation_summary: previewPaper?.conclusion || '',
        key_takeaways: previewPaper?.takeaway ? [previewPaper.takeaway] : [],
      },
    })
    setView('reader')
    try {
      const res = await fetch('/api/analyze/arxiv', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ arxiv_input: input, pdf_url: pdfUrl, title_hint: titleHint }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '解析失败')
      setCurrentPaper((cur) => (cur && cur.paper_id === pid ? { ...d, analyzing: false } : cur))
      refreshStatus()
    } catch (e) {
      setCurrentPaper((cur) => (cur && cur.paper_id === pid ? { ...cur, analyzing: false } : cur))
      setBanner({ type: 'error', text: '解析失败：' + e.message })
    }
  }

  async function uploadPdf(filesInput) {
    const fileList = Array.isArray(filesInput) ? filesInput : filesInput ? [filesInput] : []
    const pdfs = fileList.filter((f) => f && f.name && f.name.toLowerCase().endsWith('.pdf'))
    if (!pdfs.length) return
    const form = new FormData()
    for (const f of pdfs) form.append('files', f)
    setBanner({ type: 'info', text: `正在批量上传 ${pdfs.length} 篇 PDF 到「本地上传」分类...` })
    try {
      const res = await fetch('/api/upload/batch', { method: 'POST', body: form })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '上传失败')
      setBanner(null)
      await refreshSaved()
      setLibTab('saved')
      setView('library')
      showToast(`已上传 ${d.count || pdfs.length} 篇 PDF 至「想看书架 · 本地上传」（零额度消耗）`)
    } catch (e) {
      setBanner({ type: 'error', text: '批量上传失败：' + e.message })
    }
  }

  async function reanalyzeCurrentPaper() {
    if (!currentPaper?.paper_id || currentPaper.analyzing) return
    const pid = currentPaper.paper_id
    setCurrentPaper((cur) => (cur ? { ...cur, analyzing: true } : cur))
    showToast('正在用最新三遍精读模板重新解析...')
    try {
      const res = await fetch('/api/analyze/arxiv', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          arxiv_input: pid,
          pdf_url: currentPaper.pdf_url || '',
          title_hint: currentPaper.title || '',
          force_reanalyze: true,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '重读失败')
      setCurrentPaper((cur) => (cur && cur.paper_id === pid ? { ...d, analyzing: false } : cur))
      refreshStatus()
      showToast('已升级为最新三遍精读版本！')
    } catch (e) {
      setCurrentPaper((cur) => (cur && cur.paper_id === pid ? { ...cur, analyzing: false } : cur))
      showToast('重读失败：' + e.message)
    }
  }

  function copyBibtex() {
    if (!currentPaper) return
    const pid = String(currentPaper.paper_id || 'paper').replace(/[^a-zA-Z0-9._-]/g, '')
    const authors = (currentPaper.authors || []).join(' and ') || 'Unknown'
    const year = (currentPaper.published || '').slice(0, 4) || new Date().getFullYear()
    const title = (currentPaper.title || pid).replace(/[{}]/g, '')
    const bib = `@article{paperwiki_${pid.replace(/[^a-zA-Z0-9]/g, '_')},\n  title={${title}},\n  author={${authors}},\n  year={${year}},\n  eprint={${pid}},\n  archivePrefix={arXiv}\n}`
    navigator.clipboard?.writeText(bib).then(() => showToast('已复制 BibTeX 引用')).catch(() => showToast('复制失败'))
  }

  async function ingestCurrent() {
    if (!currentPaper) return
    setBanner({ type: 'info', text: '正在写入 Obsidian 笔记、更新主题 Wiki 并打 Git 快照...' })
    try {
      const res = await fetch('/api/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paper_id: currentPaper.paper_id, qa_highlights: qaHistory }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '入库失败')
      setCurrentPaper((p) => ({ ...p, ingested: true }))
      setBanner({ type: 'success', text: `已收录！笔记：${d.note_path} ｜ 专题：${d.wiki_path}` })
      refreshStatus()
    } catch (e) {
      setBanner({ type: 'error', text: '入库失败：' + e.message })
    }
  }

  async function playAudio() {
    if (!currentPaper || audioBusy) return
    setAudioBusy(true)
    try {
      const res = await fetch(`/api/audio/${encodeURIComponent(currentPaper.paper_id)}`, { method: 'POST' })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '语音合成失败')
      setAudioUrl(`${d.audio_url}?t=${Date.now()}`)
      setTimeout(() => audioRef.current?.play().catch(() => {}), 80)
    } catch (e) {
      showToast(e.message)
    } finally {
      setAudioBusy(false)
    }
  }

  async function openRadarView() {
    setView('radar')
    try {
      const res = await fetch('/api/radar/latest')
      const d = await res.json()
      if (d?.papers?.length) setRadarData(d)
    } catch {}
  }

  async function fetchRadar(mode) {
    setRadarLoading(true)
    try {
      const res = await fetch(`/api/radar/fetch?mode=${encodeURIComponent(mode)}`, { method: 'POST' })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '拉取失败')
      setRadarData(d)
    } catch (e) {
      showToast('拉取失败：' + e.message)
    } finally {
      setRadarLoading(false)
    }
  }

  async function runCompare() {
    const ids = Array.from(selectedIds)
    if (ids.length < 2) return
    setCompareState({ open: true, loading: true, data: null })
    try {
      const res = await fetch('/api/papers/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paper_ids: ids }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '对比失败')
      setCompareState({ open: true, loading: false, data: d })
    } catch (e) {
      setCompareState({ open: false, loading: false, data: null })
      showToast(e.message)
    }
  }

  async function saveCompareToObsidian() {
    const d = compareState.data
    if (!d?.markdown) return
    try {
      const res = await fetch('/api/papers/compare/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: d.topics?.[0] ? `${d.topics[0]}对比` : '多篇论文横向对比',
          paper_ids: d.paper_ids || [],
          markdown: d.markdown,
        }),
      })
      const out = await res.json()
      if (!res.ok) throw new Error(out.detail || '写入失败')
      showToast(`已存入 Obsidian Wiki：${out.path}`)
    } catch (e) {
      showToast(e.message)
    }
  }

  const ThemeIcon = theme === 'dark' ? Sun : theme === 'ink' ? Palette : Moon
  const themeName = theme === 'dark' ? '暗夜' : theme === 'ink' ? '黑金水墨' : '极简白'

  return (
    <div className="h-screen w-screen flex bg-canvas text-ink overflow-hidden">
      {/* Left Navigation Sidebar (Hidden while in Reader for maximum PDF width) */}
      {view !== 'reader' && (
        <aside className="hidden md:flex w-60 bg-rail ink-glass border-r border-line flex-col shrink-0">
          <div className="h-14 px-4 flex items-center justify-between">
            <button
              onClick={() => {
                setView('library')
                setLibTab('cached')
              }}
              className="flex items-center gap-2 font-semibold text-sm text-ink ink-serif"
            >
              <BookOpen className="w-4 h-4 text-brand" />
              <span>Paper Wiki</span>
            </button>
          </div>

          <button
            onClick={() => setCmdOpen(true)}
            className="mx-3 mb-3 h-8 px-2.5 rounded-lg border border-line bg-surface text-xs text-muted hover:text-ink flex items-center justify-between transition"
          >
            <span className="inline-flex items-center gap-1.5">
              <Search className="w-3.5 h-3.5" />
              <span>搜索或跳转...</span>
            </span>
            <kbd className="font-mono text-[10px] px-1 rounded bg-subtle border border-line">⌘K</kbd>
          </button>

          <nav className="flex-1 overflow-y-auto px-2.5 space-y-0.5 text-[13px]">
            <div className="px-2.5 pt-1 pb-1 text-[11px] font-medium text-muted">探索</div>
            <button
              onClick={() => setView('feed')}
              className={`w-full h-8 px-2.5 rounded-lg flex items-center gap-2.5 transition ${
                view === 'feed' ? 'bg-surface text-ink font-semibold border border-line' : 'text-prose hover:bg-subtle'
              }`}
            >
              <Layers className="w-4 h-4 text-muted" />
              <span>发现流</span>
            </button>
            <button
              onClick={openRadarView}
              className={`w-full h-8 px-2.5 rounded-lg flex items-center gap-2.5 transition ${
                view === 'radar' ? 'bg-surface text-ink font-semibold border border-line' : 'text-prose hover:bg-subtle'
              }`}
            >
              <Radar className="w-4 h-4 text-muted" />
              <span>今日雷达</span>
            </button>

            <div className="px-2.5 pt-4 pb-1 text-[11px] font-medium text-muted">论文库</div>
            {[
              ['cached', '全部已精读', FileText, cachedPapers.length],
              ['saved', '想看书架', Bookmark, savedPapers.length],
              ['ingested', '已入库 Obsidian', Check, cachedPapers.filter((p) => p.ingested).length],
            ].map(([k, label, Icon, count]) => {
              const active = view === 'library' && libTab === k
              return (
                <button
                  key={k}
                  onClick={() => {
                    setView('library')
                    setLibTab(k)
                  }}
                  className={`w-full h-8 px-2.5 rounded-lg flex items-center justify-between transition ${
                    active ? 'bg-surface text-ink font-semibold border border-line' : 'text-prose hover:bg-subtle'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className={`w-4 h-4 ${active ? 'text-brand' : 'text-muted'}`} />
                    <span>{label}</span>
                  </span>
                  <span className="font-mono text-[11px] text-muted">{count}</span>
                </button>
              )
            })}

            <div className="px-2.5 pt-4 pb-1 text-[11px] font-medium text-muted">工具</div>
            <button
              onClick={() => setWikiOpen(true)}
              className="w-full h-8 px-2.5 rounded-lg flex items-center gap-2.5 text-prose hover:bg-subtle transition"
            >
              <MessageSquare className="w-4 h-4 text-muted" />
              <span>知识库问答与周报</span>
            </button>
            <button
              onClick={() => setSettingsOpen(true)}
              className="w-full h-8 px-2.5 rounded-lg flex items-center gap-2.5 text-prose hover:bg-subtle transition"
            >
              <Settings className="w-4 h-4 text-muted" />
              <span>兴趣画像与设置</span>
            </button>
          </nav>

          <div className="px-3.5 py-2.5 border-t border-line flex items-center justify-between text-[11px] text-muted">
            <span className="font-mono truncate">{statusMeta.model} · {statusMeta.notes_count} 笔记</span>
            <button
              onClick={cycleTheme}
              title={`当前主题：${themeName}（点击切换）`}
              className="h-6 px-2 rounded-md hover:bg-subtle text-prose inline-flex items-center gap-1 shrink-0"
            >
              <ThemeIcon className="w-3.5 h-3.5" />
              <span>{themeName}</span>
            </button>
          </div>
        </aside>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Topbar */}
        <header className="h-14 px-5 border-b border-line bg-surface ink-glass flex items-center justify-between gap-4 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            {view === 'reader' && (
              <button
                onClick={() => {
                  setView('library')
                  setAudioUrl('')
                }}
                className="h-8 px-2.5 rounded-lg border border-line text-xs text-ink hover:bg-subtle inline-flex items-center gap-1 shrink-0"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>论文库</span>
              </button>
            )}
            <span className="text-sm font-semibold text-ink truncate ink-serif">
              {view === 'reader'
                ? currentPaper?.analysis?.title_zh || currentPaper?.title
                : view === 'radar'
                  ? '今日精选雷达'
                  : libTab === 'saved'
                    ? '想看书架'
                    : libTab === 'ingested'
                      ? '已入库 Obsidian'
                      : '全部已精读'}
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {view === 'library' && (
              <>
                <input
                  value={filterQuery}
                  onChange={(e) => setFilterQuery(e.target.value)}
                  placeholder="筛选标题、主题或 ID..."
                  className="h-8 w-48 px-3 rounded-lg border border-line bg-subtle text-xs text-ink outline-none focus:border-brand"
                />
                <button
                  onClick={() => setView('feed')}
                  className="h-8 px-3 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90"
                >
                  发现流
                </button>
              </>
            )}

            {view === 'radar' && (
              <>
                <button
                  onClick={() => fetchRadar('venues')}
                  disabled={radarLoading}
                  className="h-8 px-3 rounded-lg border border-line text-xs text-ink hover:bg-subtle"
                >
                  权威顶会
                </button>
                <button
                  onClick={() => fetchRadar('all')}
                  disabled={radarLoading}
                  className="h-8 px-3.5 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90"
                >
                  综合拉取
                </button>
              </>
            )}

            {view === 'reader' && currentPaper && (
              <>
                <button
                  onClick={copyBibtex}
                  title="一键复制标准 BibTeX 引用"
                  className="h-8 px-2.5 rounded-lg border border-line text-xs text-prose hover:text-ink hover:bg-subtle inline-flex items-center gap-1"
                >
                  <span className="font-mono text-[11px]">BibTeX</span>
                </button>
                <button
                  onClick={reanalyzeCurrentPaper}
                  disabled={currentPaper.analyzing}
                  title="用最新三遍精读模板重新解析这篇论文"
                  className="h-8 px-2.5 rounded-lg border border-line text-xs text-prose hover:text-ink hover:bg-subtle disabled:opacity-50 inline-flex items-center gap-1"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${currentPaper.analyzing ? 'animate-spin text-brand' : ''}`} />
                  <span>重读</span>
                </button>
                <button
                  onClick={playAudio}
                  disabled={audioBusy}
                  className="h-8 px-3 rounded-lg border border-line text-xs text-ink hover:bg-subtle inline-flex items-center gap-1.5"
                >
                  <Headphones className="w-3.5 h-3.5" />
                  <span>{audioBusy ? '合成中...' : '语音导读'}</span>
                </button>
                <button
                  onClick={() => setExportOpen(true)}
                  className="h-8 px-3 rounded-lg border border-line text-xs text-ink hover:bg-subtle inline-flex items-center gap-1.5"
                >
                  <Share2 className="w-3.5 h-3.5" />
                  <span>导出 / 分享</span>
                </button>
                <button
                  onClick={ingestCurrent}
                  className="h-8 px-3.5 rounded-lg bg-emerald text-white text-xs font-medium hover:opacity-90"
                >
                  {currentPaper.ingested ? '已收录 · 再次同步' : '收录进 Obsidian'}
                </button>
              </>
            )}
          </div>
        </header>

        {/* Inline Audio Player Bar */}
        {audioUrl && (
          <div className="px-5 py-2 border-b border-line bg-subtle flex items-center gap-3 shrink-0">
            <span className="text-xs font-medium text-ink">中文语音导读</span>
            <audio ref={audioRef} src={audioUrl} controls className="h-8 flex-1 max-w-md" />
            <button onClick={() => setAudioUrl('')} className="text-xs text-muted hover:text-ink">
              关闭
            </button>
          </div>
        )}

        {/* Status Banner */}
        {banner && (
          <div
            className={`mx-6 mt-3 px-4 py-2 rounded-lg text-xs border shrink-0 ${
              banner.type === 'error'
                ? 'bg-[var(--rose-soft)] text-[var(--rose)] border-[var(--rose)]/30'
                : banner.type === 'success'
                  ? 'bg-[var(--emerald-soft)] text-emerald border-emerald/30'
                  : 'bg-[var(--brand-soft)] text-brand border-brand/30'
            }`}
          >
            {banner.text}
          </div>
        )}

        {view === 'library' && (
          <LibraryView
            tab={libTab}
            cachedPapers={cachedPapers}
            savedPapers={savedPapers}
            filterQuery={filterQuery}
            selectedIds={selectedIds}
            onToggleSelect={(id) =>
              setSelectedIds((prev) => {
                const next = new Set(prev)
                if (next.has(id)) next.delete(id)
                else if (next.size < 4) next.add(id)
                return next
              })
            }
            onClearSelect={() => setSelectedIds(new Set())}
            onCompare={runCompare}
            onOpenPaper={openCachedPaper}
            onAnalyzeArxiv={analyzeArxiv}
            onUploadPdf={uploadPdf}
            onStartAnalyzeSaved={(p) => analyzeArxiv(p.paper_id || p.pdf_url, p.pdf_url, p.title_zh || p.title, p)}
            onRemoveSaved={async (id) => {
              await fetch(`/api/saved/${encodeURIComponent(id)}`, { method: 'DELETE' })
              refreshSaved()
            }}
          />
        )}

        {view === 'radar' && (
          <RadarView
            data={radarData}
            loading={radarLoading}
            onFetch={fetchRadar}
            onBookmark={bookmarkPaper}
            onDeepRead={(p) => analyzeArxiv(p.arxiv_id || p.pdf_url, p.pdf_url, p.title_zh || p.title, p)}
          />
        )}

        {view === 'reader' && currentPaper && (
          <ReaderView
            paper={currentPaper}
            onOpenPaper={openCachedPaper}
            onOpenImage={(src, title) => setPreviewImg({ src, title })}
            onShowToast={showToast}
            qaHistory={qaHistory}
            setQaHistory={setQaHistory}
          />
        )}
      </div>

      {/* Fullscreen Discovery Feed */}
      {view === 'feed' && (
        <FeedView
          papers={feedPapers}
          channel={feedChannel}
          loading={feedLoading}
          savedCount={savedPapers.length}
          theme={theme}
          onCycleTheme={cycleTheme}
          onSelectChannel={selectChannel}
          onRefresh={refreshFeedPool}
          onLoadMore={loadMoreFeed}
          onBookmark={bookmarkPaper}
          onDeepRead={(p) => analyzeArxiv(p.arxiv_id || p.pdf_url, p.pdf_url, p.title_zh || p.title, p)}
          onOpenLibrary={() => setView('library')}
          onOpenCmd={() => setCmdOpen(true)}
          onOpenImage={(src, title) => setPreviewImg({ src, title })}
          onEnrichWindow={enrichWindow}
        />
      )}

      {/* Modals */}
      <CommandPaletteModal
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        cachedPapers={cachedPapers}
        onOpenPaper={openCachedPaper}
        onAnalyzeArxiv={analyzeArxiv}
        onBookmark={bookmarkPaper}
        onNavigate={(k) => {
          if (k === 'feed') setView('feed')
          else if (k === 'radar') openRadarView()
          else {
            setView('library')
            setLibTab(k)
          }
        }}
      />
      <WikiIntelModal open={wikiOpen} onClose={() => setWikiOpen(false)} />
      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} onShowToast={showToast} />
      <ExportModal open={exportOpen} onClose={() => setExportOpen(false)} paper={currentPaper} onShowToast={showToast} />
      <CompareModal
        open={compareState.open}
        onClose={() => setCompareState((s) => ({ ...s, open: false }))}
        data={compareState.data}
        loading={compareState.loading}
        onSaveToObsidian={saveCompareToObsidian}
        onShowToast={showToast}
      />
      <ImagePreviewModal image={previewImg} onClose={() => setPreviewImg(null)} />

      {/* Toast */}
      {toast && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-full bg-ink text-[var(--surface)] text-xs font-medium shadow-xl">
          {toast}
        </div>
      )}
    </div>
  )
}
