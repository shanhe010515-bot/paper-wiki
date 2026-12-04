import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, List, Minus, Plus, Send, Sparkles } from 'lucide-react'
import { renderRichText } from '../lib/format'

const PdfScrollPage = React.memo(function PdfScrollPage({ pdfDoc, pageNumber, scale, defaultSize, registerRef }) {
  const wrapRef = useRef(null)
  const canvasRef = useRef(null)
  const textLayerRef = useRef(null)
  const [visible, setVisible] = useState(pageNumber <= 2)
  const [dims, setDims] = useState({ w: defaultSize.w * scale, h: defaultSize.h * scale })

  useEffect(() => {
    registerRef(pageNumber, wrapRef.current)
    return () => registerRef(pageNumber, null)
  }, [pageNumber, registerRef])

  useEffect(() => {
    setDims({ w: defaultSize.w * scale, h: defaultSize.h * scale })
  }, [defaultSize.w, defaultSize.h, scale])

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) setVisible(true)
      },
      { rootMargin: '500px 0px' }
    )
    obs.observe(el)
    return () => obs.disconnect()
  }, [])

  useEffect(() => {
    if (!visible || !pdfDoc || !canvasRef.current) return
    let cancelled = false
    let renderTask = null
    ;(async () => {
      try {
        const page = await pdfDoc.getPage(pageNumber)
        if (cancelled) return
        const vp = page.getViewport({ scale })
        setDims({ w: vp.width, h: vp.height })
        const canvas = canvasRef.current
        if (!canvas) return
        canvas.width = vp.width
        canvas.height = vp.height
        renderTask = page.render({ canvasContext: canvas.getContext('2d'), viewport: vp })
        await renderTask.promise
        if (cancelled) return

        const layer = textLayerRef.current
        if (layer) {
          layer.innerHTML = ''
          layer.style.width = `${vp.width}px`
          layer.style.height = `${vp.height}px`
          const tc = await page.getTextContent()
          if (cancelled) return
          const frag = document.createDocumentFragment()
          for (const item of tc.items) {
            if (!item.str) continue
            const tx = window.pdfjsLib.Util.transform(vp.transform, item.transform)
            const h = Math.hypot(tx[2], tx[3]) || item.height * scale || 10
            const span = document.createElement('span')
            span.textContent = item.str
            span.style.left = `${tx[4]}px`
            span.style.top = `${tx[5] - h}px`
            span.style.fontSize = `${h}px`
            span.style.fontFamily = 'sans-serif'
            frag.appendChild(span)
          }
          layer.appendChild(frag)
        }
      } catch {}
    })()
    return () => {
      cancelled = true
      try {
        renderTask?.cancel()
      } catch {}
    }
  }, [visible, pdfDoc, pageNumber, scale])

  return (
    <div
      ref={wrapRef}
      data-page={pageNumber}
      style={{ width: `${Math.round(dims.w)}px`, minHeight: `${Math.round(dims.h)}px`, contain: 'layout style paint' }}
      className="relative bg-white rounded-md shadow-[0_8px_28px_rgba(0,0,0,0.09)] overflow-hidden shrink-0"
    >
      <canvas ref={canvasRef} className="block" />
      <div ref={textLayerRef} className="pdf-text-layer" />
    </div>
  )
})

export default function ReaderView({
  paper,
  onOpenPaper,
  onOpenImage,
  onShowToast,
  qaHistory,
  setQaHistory,
}) {
  const [tab, setTab] = useState('overview')
  const [mobilePane, setMobilePane] = useState('notes') // 'pdf' | 'notes' on narrow screens
  const [splitPct, setSplitPct] = useState(50)
  const [pdfDoc, setPdfDoc] = useState(null)
  const [pageNum, setPageNum] = useState(1)
  const [numPages, setNumPages] = useState(1)
  const [scale, setScale] = useState(1.2)
  const [useFallback, setUseFallback] = useState(true) // Default to ultra-smooth native browser PDF viewer
  const [outlineOpen, setOutlineOpen] = useState(false)
  const [outlineItems, setOutlineItems] = useState([])
  const [selectedText, setSelectedText] = useState('')
  const [jumpNotice, setJumpNotice] = useState('')
  const [deepDives, setDeepDives] = useState({})
  const [noteText, setNoteText] = useState('')
  const [noteStatus, setNoteStatus] = useState('自动同步本地数据库与导出笔记')
  const [related, setRelated] = useState([])
  const [qaInput, setQaInput] = useState('')
  const [qaBusy, setQaBusy] = useState(false)
  const [mermaidSvg, setMermaidSvg] = useState('')
  const [prereqBox, setPrereqBox] = useState({}) // term -> { loading, text, url, source }
  const [sticker, setSticker] = useState(null) // { text, x, y, loading, answer }

  function handleRightMouseUp() {
    setTimeout(() => {
      const sel = window.getSelection()
      const txt = (sel ? sel.toString() : '').trim()
      const box = rightScrollRef.current
      if (!txt || txt.length < 2 || txt.length > 200 || !box || !sel.anchorNode || !box.contains(sel.anchorNode)) {
        return
      }
      try {
        const rect = sel.getRangeAt(0).getBoundingClientRect()
        const x = Math.max(16, Math.min(window.innerWidth - 340, rect.left))
        const y = Math.max(68, rect.top - 52)
        setSticker({ text: txt, x, y, loading: false, answer: '' })
      } catch {}
    }, 10)
  }

  async function askStickerExplain() {
    if (!sticker?.text || sticker.loading) return
    const term = sticker.text
    setSticker((s) => (s ? { ...s, loading: true, answer: '' } : null))
    try {
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper?.paper_id,
          question: `请用2~3句大白话中文讲透「${term}」在这篇论文里是什么意思。`,
          current_page: pageNum,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '解释失败')
      setSticker((s) => (s && s.text === term ? { ...s, loading: false, answer: d.answer || '暂无解释' } : s))
    } catch (e) {
      setSticker((s) => (s && s.text === term ? { ...s, loading: false, answer: '出错：' + e.message } : s))
    }
  }

  async function explainPrereq(term) {
    if (!term) return
    if (prereqBox[term] && !prereqBox[term].loading) {
      setPrereqBox((prev) => {
        const next = { ...prev }
        delete next[term]
        return next
      })
      return
    }
    setPrereqBox((prev) => ({ ...prev, [term]: { loading: true, text: '正在结合本文上下文解释...' } }))
    try {
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper?.paper_id,
          question: `请用2句大白话中文讲透「${term}」在AI/本论文里是什么意思，以及为什么读这篇论文前需要先懂它。`,
          current_page: pageNum,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '解释失败')
      setPrereqBox((prev) => ({
        ...prev,
        [term]: { loading: false, text: d.answer || '暂无解释' },
      }))
    } catch (e) {
      setPrereqBox((prev) => ({ ...prev, [term]: { loading: false, text: '解释失败：' + e.message } }))
    }
  }

  const [pageSize, setPageSize] = useState({ w: 612, h: 792 })
  const splitRef = useRef(null)
  const stageRef = useRef(null)
  const rightScrollRef = useRef(null)
  const tabScrollRef = useRef({})
  const pageRefs = useRef({})
  const qaEndRef = useRef(null)
  const scrollRafRef = useRef(0)

  function switchTab(nextTab) {
    if (rightScrollRef.current) {
      tabScrollRef.current[tab] = rightScrollRef.current.scrollTop
    }
    setTab(nextTab)
  }

  useEffect(() => {
    const el = rightScrollRef.current
    if (!el) return
    const saved = tabScrollRef.current[tab] || 0
    requestAnimationFrame(() => {
      if (rightScrollRef.current) rightScrollRef.current.scrollTop = saved
    })
  }, [tab])

  const registerPageRef = React.useCallback((num, el) => {
    if (el) pageRefs.current[num] = el
    else delete pageRefs.current[num]
  }, [])

  const a = (paper && paper.analysis) || {}
  const assets = (paper && paper.asset_rel_paths) || {}

  useEffect(() => {
    if (!paper) return
    setTab('overview')
    setDeepDives({})
    setOutlineOpen(false)
    setSelectedText('')
    setMermaidSvg('')
    loadPdf(paper.pdf_url)

    // Load personal note & related papers
    fetch(`/api/papers/${encodeURIComponent(paper.paper_id)}/note`)
      .then((r) => r.json())
      .then((d) => {
        setNoteText(d.content || '')
        setNoteStatus(d.updated_at ? `上次保存：${d.updated_at}` : '自动同步本地数据库与导出笔记')
      })
      .catch(() => {})

    fetch(`/api/papers/${encodeURIComponent(paper.paper_id)}/related`)
      .then((r) => r.json())
      .then((d) => setRelated(d.related || []))
      .catch(() => setRelated([]))

    if (a.mermaid_diagram && window.mermaid) {
      const vertical = a.mermaid_diagram.replace(/^\s*(flowchart|graph)\s+LR\b/i, '$1 TD')
      window.mermaid
        .render(`m-${Date.now()}`, vertical)
        .then(({ svg }) => setMermaidSvg(svg))
        .catch(() => {})
    }
  }, [paper?.paper_id])

  async function loadPdf(url) {
    if (useFallback || !window.pdfjsLib || !url) {
      return
    }
    try {
      const doc = await window.pdfjsLib.getDocument(url).promise
      setPdfDoc(doc)
      setNumPages(doc.numPages)
      const first = await doc.getPage(1)
      const vp = first.getViewport({ scale: 1.0 })
      setPageSize({ w: vp.width, h: vp.height })
      const w = Math.max(320, (stageRef.current?.clientWidth || 640) - 48)
      const initScale = Math.min(1.6, Math.max(0.55, w / vp.width))
      setScale(initScale)
      setPageNum(1)
      if (stageRef.current) stageRef.current.scrollTop = 0
    } catch {
      setUseFallback(true)
    }
  }

  useEffect(() => {
    const onSel = () => {
      const sel = window.getSelection()
      const txt = (sel ? sel.toString() : '').trim()
      const stage = stageRef.current
      if (txt.length >= 2 && stage && sel.anchorNode && stage.contains(sel.anchorNode)) {
        setSelectedText(txt)
      } else {
        setSelectedText('')
      }
    }
    document.addEventListener('selectionchange', onSel)
    return () => document.removeEventListener('selectionchange', onSel)
  }, [])

  useEffect(() => {
    return () => {
      if (scrollRafRef.current) cancelAnimationFrame(scrollRafRef.current)
    }
  }, [])

  function handleStageScroll() {
    if (scrollRafRef.current) return
    scrollRafRef.current = requestAnimationFrame(() => {
      scrollRafRef.current = 0
      const stage = stageRef.current
      if (!stage) return
      const mid = stage.getBoundingClientRect().top + stage.clientHeight * 0.35
      let best = null
      let bestDist = Infinity
      for (const [k, el] of Object.entries(pageRefs.current)) {
        if (!el) continue
        const r = el.getBoundingClientRect()
        const dist = Math.abs((r.top + r.bottom) / 2 - mid)
        if (dist < bestDist) {
          bestDist = dist
          best = Number(k)
        }
      }
      if (best !== null) {
        setPageNum((prev) => (best !== prev ? best : prev))
      }
    })
  }

  function jumpToPage(p, label = '') {
    const n = Math.max(1, Math.min(numPages, parseInt(p, 10) || 1))
    setPageNum(n)
    const el = pageRefs.current[n]
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    setJumpNotice(`第 ${n} 页${label ? ` · ${label}` : ''}`)
    setTimeout(() => setJumpNotice(''), 2000)
  }

  async function toggleOutline() {
    if (outlineOpen) {
      setOutlineOpen(false)
      return
    }
    setOutlineOpen(true)
    if (!pdfDoc) return
    try {
      const list = (await pdfDoc.getOutline()) || []
      setOutlineItems(list.slice(0, 30))
    } catch {
      setOutlineItems([])
    }
  }

  async function jumpOutlineItem(item) {
    setOutlineOpen(false)
    if (!pdfDoc) return
    try {
      let dest = item.dest
      if (typeof dest === 'string') dest = await pdfDoc.getDestination(dest)
      if (Array.isArray(dest) && dest[0]) {
        const idx = await pdfDoc.getPageIndex(dest[0])
        jumpToPage(idx + 1, item.title || '')
      }
    } catch {}
  }

  async function saveNote(customText) {
    const content = customText !== undefined ? customText : noteText
    try {
      const res = await fetch(`/api/papers/${encodeURIComponent(paper.paper_id)}/note`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content }),
      })
      const d = await res.json()
      setNoteStatus(`已保存 · ${d.updated_at || '刚刚'}`)
    } catch (e) {
      setNoteStatus('保存失败：' + e.message)
    }
  }

  async function handleClipboardAction(mode) {
    try {
      const txt = (await navigator.clipboard.readText()).trim()
      if (!txt || txt.length < 2) {
        onShowToast('请先在左侧 PDF 中选中文字并按 Ctrl+C 复制')
        return
      }
      if (mode === 'excerpt') {
        const next = `${noteText ? noteText + '\n\n' : ''}> ${txt}`
        setNoteText(next)
        await saveNote(next)
        onShowToast('已摘录至「我的批注」并保存')
        return
      }
      const label = mode === 'translate' ? '精准翻译' : '通俗解释'
      setTab('qa')
      const qLabel = `[${label}] ${txt.slice(0, 160)}${txt.length > 160 ? '...' : ''}`
      setQaHistory((prev) => [...prev, { q: qLabel, a: `正在结合论文上下文生成${label}...` }])
      const res = await fetch('/api/selection/explain', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper.paper_id,
          selected_text: txt,
          mode,
          current_page: pageNum,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '解释失败')
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: d.answer || '' } : item))
      )
    } catch {
      onShowToast('请先选中文字按 Ctrl+C 复制（并允许浏览器读取剪贴板）')
    }
  }

  async function handleSelectionAction(mode) {
    const txt = selectedText.trim()
    setSelectedText('')
    if (!txt) return
    if (mode === 'excerpt') {
      const next = (noteText ? noteText.trimEnd() + '\n\n' : '') + `> [p.${pageNum}] ${txt}\n\n`
      setNoteText(next)
      await saveNote(next)
      setTab('notes')
      onShowToast('已摘录至「我的批注」并保存')
      return
    }
    const label = mode === 'translate' ? '精准翻译' : '通俗解释'
    setTab('qa')
    const qLabel = `[p.${pageNum} · ${label}] ${txt.slice(0, 160)}${txt.length > 160 ? '...' : ''}`
    setQaHistory((prev) => [...prev, { q: qLabel, a: `正在结合论文上下文生成${label}...` }])
    try {
      const res = await fetch('/api/selection/explain', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper.paper_id,
          selected_text: txt,
          mode,
          current_page: pageNum,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '解释失败')
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: d.answer || '' } : item))
      )
    } catch (e) {
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: '出错：' + e.message } : item))
      )
    }
  }

  async function handleExplainCurrentPage() {
    if (qaBusy) return
    setTab('qa')
    setQaBusy(true)
    const prompt =
      '请结合本页原文，用通俗直白的中文拆解这一页出现的关键图表（Figure/Table）或核心数学公式：每个符号/坐标轴代表什么、图表的核心结论是什么、以及它如何支撑本文方法。'
    setQaHistory((prev) => [...prev, { q: `(p.${pageNum}) 讲透当前页图表/公式`, a: `正在拆解第 ${pageNum} 页的图表与公式...` }])
    try {
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper.paper_id,
          question: prompt,
          current_page: pageNum,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '拆解失败')
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: d.answer || '' } : item))
      )
    } catch (e) {
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: '出错：' + e.message } : item))
      )
    } finally {
      setQaBusy(false)
      setTimeout(() => qaEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
    }
  }

  async function sendQaPrompt(qText) {
    const q = String(qText || '').trim()
    if (!q || qaBusy) return
    setQaInput('')
    setQaBusy(true)
    setQaHistory((prev) => [...prev, { q: `(p.${pageNum}) ${q}`, a: '思考中...' }])
    try {
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper.paper_id,
          question: q,
          current_page: pageNum,
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '回答失败')
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: d.answer || '' } : item))
      )
    } catch (e) {
      setQaHistory((prev) =>
        prev.map((item, idx) => (idx === prev.length - 1 ? { ...item, a: '出错：' + e.message } : item))
      )
    } finally {
      setQaBusy(false)
      setTimeout(() => qaEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
    }
  }

  async function handleAsk(e) {
    e.preventDefault()
    await sendQaPrompt(qaInput)
  }

  async function handleDeepDive(idx, step) {
    if (deepDives[idx]?.text) {
      setDeepDives((prev) => ({ ...prev, [idx]: { ...prev[idx], open: !prev[idx].open } }))
      return
    }
    setDeepDives((prev) => ({ ...prev, [idx]: { loading: true, open: true, text: '正在结合原文生成通俗类比与底层细节...' } }))
    try {
      const res = await fetch('/api/deep-dive', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          paper_id: paper.paper_id,
          step_title: step.title || '',
          step_page: step.page || null,
          step_summary: step.intuition || (step.key_points || []).join('；') || step.detail || '',
        }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '拆解失败')
      setDeepDives((prev) => ({ ...prev, [idx]: { loading: false, open: true, text: d.markdown } }))
    } catch (e) {
      setDeepDives((prev) => ({ ...prev, [idx]: { loading: false, open: true, text: '出错：' + e.message } }))
    }
  }

  function startResize(e) {
    e.preventDefault()
    let rafId = 0
    let lastClientX = e.clientX
    const onMove = (ev) => {
      lastClientX = ev.clientX
      if (rafId) return
      rafId = requestAnimationFrame(() => {
        rafId = 0
        if (!splitRef.current) return
        const rect = splitRef.current.getBoundingClientRect()
        const pct = Math.max(28, Math.min(72, ((lastClientX - rect.left) / rect.width) * 100))
        setSplitPct(pct)
      })
    }
    const onUp = () => {
      if (rafId) cancelAnimationFrame(rafId)
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  function fitPdfWidth() {
    const w = Math.max(320, (stageRef.current?.clientWidth || 640) - 48)
    const next = Math.min(2.0, Math.max(0.55, w / (pageSize.w || 612)))
    setScale(next)
  }

  return (
    <div ref={splitRef} className="flex-1 flex flex-col md:flex-row min-h-0 overflow-hidden">
      {/* Narrow-screen switcher between PDF and AI Notes */}
      <div className="md:hidden flex items-center gap-1 px-4 py-2 border-b border-line bg-surface shrink-0">
        <button
          onClick={() => setMobilePane('pdf')}
          className={`flex-1 h-8 rounded-lg text-xs font-medium transition ${
            mobilePane === 'pdf' ? 'bg-brand text-white' : 'bg-subtle text-prose'
          }`}
        >
          原版 PDF
        </button>
        <button
          onClick={() => setMobilePane('notes')}
          className={`flex-1 h-8 rounded-lg text-xs font-medium transition ${
            mobilePane === 'notes' ? 'bg-brand text-white' : 'bg-subtle text-prose'
          }`}
        >
          AI 精读与笔记
        </button>
      </div>

      {/* Left: PDF Viewer */}
      <section
        style={{ width: typeof window !== 'undefined' && window.innerWidth >= 768 ? `${splitPct}%` : '100%' }}
        className={`${mobilePane === 'pdf' ? 'flex flex-1 min-h-0' : 'hidden'} md:flex flex-col relative bg-[var(--pdf-bg)] border-r border-line md:min-w-[300px]`}
      >
        {jumpNotice && (
          <div className="absolute top-4 left-1/2 -translate-x-1/2 z-20 px-3.5 py-1 rounded-full bg-ink text-[var(--surface)] text-xs font-medium shadow-lg">
            {jumpNotice}
          </div>
        )}

        <div
          ref={stageRef}
          onScroll={handleStageScroll}
          className={
            useFallback
              ? 'flex-1 overflow-hidden flex'
              : 'flex-1 overflow-auto flex flex-col items-center gap-4 p-6 pb-24'
          }
        >
          {useFallback ? (
            <iframe
              src={`${paper.pdf_url}#page=${pageNum}`}
              className="w-full h-full bg-white border-0"
              title="PDF"
            />
          ) : (
            pdfDoc &&
            Array.from({ length: numPages }, (_, i) => (
              <PdfScrollPage
                key={`${paper.paper_id}-${i + 1}`}
                pdfDoc={pdfDoc}
                pageNumber={i + 1}
                scale={scale}
                defaultSize={pageSize}
                registerRef={registerPageRef}
              />
            ))
          )}
        </div>

        {/* Outline Popover */}
        {outlineOpen && (
          <div className="absolute bottom-16 left-1/2 -translate-x-1/2 z-20 w-72 max-h-72 overflow-y-auto rounded-xl border border-line bg-surface shadow-xl p-2">
            {outlineItems.length === 0 ? (
              <div className="p-3 text-xs text-muted">这篇 PDF 未内嵌章节目录书签。</div>
            ) : (
              outlineItems.map((it, i) => (
                <button
                  key={i}
                  onClick={() => jumpOutlineItem(it)}
                  className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs text-prose hover:bg-subtle hover:text-brand truncate"
                >
                  {it.title || '未命名章节'}
                </button>
              ))
            )}
          </div>
        )}

        {/* Unintrusive Bottom Pill Bar (Native Smooth PDF + Clipboard AI / Optional PDF.js) */}
        {useFallback ? (
          <div className="absolute bottom-4 left-1/2 -translate-x-1/2 z-10 flex items-center gap-1 px-2.5 py-1 rounded-full border border-line bg-surface/95 backdrop-blur shadow-lg text-xs whitespace-nowrap">
            <button
              onClick={() => handleClipboardAction('translate')}
              title="在 PDF 中 Ctrl+C 复制句子后，点此一键精准翻译"
              className="h-7 px-2.5 rounded-full text-brand font-medium hover:bg-[var(--brand-soft)] whitespace-nowrap"
            >
              翻译复制
            </button>
            <button
              onClick={() => handleClipboardAction('explain')}
              title="在 PDF 中 Ctrl+C 复制句子后，点此一键通俗解释"
              className="h-7 px-2.5 rounded-full text-brand font-medium hover:bg-[var(--brand-soft)] whitespace-nowrap"
            >
              解释复制
            </button>
            <button
              onClick={() => handleClipboardAction('excerpt')}
              title="在 PDF 中 Ctrl+C 复制句子后，点此摘录到我的批注"
              className="h-7 px-2.5 rounded-full text-emerald font-medium hover:bg-[var(--emerald-soft)] whitespace-nowrap"
            >
              摘录
            </button>
            <span className="w-px h-3.5 bg-line mx-0.5" />
            <button
              onClick={handleExplainCurrentPage}
              disabled={qaBusy}
              className="h-7 px-2.5 rounded-full flex items-center gap-1 hover:bg-[var(--brand-soft)] text-prose font-medium disabled:opacity-50 whitespace-nowrap"
            >
              <Sparkles className="w-3.5 h-3.5 text-brand" />
              <span>讲透本页</span>
            </button>
            <span className="w-px h-3.5 bg-line mx-0.5" />
            <button
              onClick={() => {
                setUseFallback(false)
                setTimeout(() => loadPdf(paper.pdf_url), 50)
              }}
              className="h-7 px-2 rounded-full text-muted hover:text-ink hover:bg-subtle whitespace-nowrap"
            >
              划词模式
            </button>
          </div>
        ) : (
          <div className="absolute bottom-4 left-1/2 -translate-x-1/2 z-10 flex items-center gap-1 px-2.5 py-1 rounded-full border border-line bg-surface/95 backdrop-blur shadow-lg text-xs whitespace-nowrap">
            <button onClick={() => jumpToPage(pageNum - 1)} className="w-7 h-7 rounded-full flex items-center justify-center hover:bg-subtle">
              <ChevronLeft className="w-3.5 h-3.5" />
            </button>
            <span className="font-mono text-muted px-1.5">{pageNum} / {numPages}</span>
            <button onClick={() => jumpToPage(pageNum + 1)} className="w-7 h-7 rounded-full flex items-center justify-center hover:bg-subtle">
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
            <span className="w-px h-3.5 bg-line mx-1" />
            <button onClick={() => setScale((s) => Math.max(0.6, s - 0.15))} className="w-7 h-7 rounded-full flex items-center justify-center hover:bg-subtle">
              <Minus className="w-3.5 h-3.5" />
            </button>
            <button onClick={() => setScale((s) => Math.min(2.2, s + 0.15))} className="w-7 h-7 rounded-full flex items-center justify-center hover:bg-subtle">
              <Plus className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={fitPdfWidth}
              title="按当前栏宽自动适配 PDF 缩放"
              className="h-7 px-2 rounded-full hover:bg-subtle text-prose"
            >
              适宽
            </button>
            <span className="w-px h-3.5 bg-line mx-1" />
            <button onClick={toggleOutline} className="h-7 px-2 rounded-full flex items-center gap-1 hover:bg-subtle text-prose">
              <List className="w-3.5 h-3.5" />
              <span>目录</span>
            </button>
            <button
              onClick={handleExplainCurrentPage}
              disabled={qaBusy}
              title="一键拆解当前页的图表、实验表格与数学公式"
              className="h-7 px-2.5 rounded-full flex items-center gap-1 hover:bg-[var(--brand-soft)] text-brand font-medium disabled:opacity-50"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>讲透本页</span>
            </button>
            {selectedText && (
              <>
                <span className="w-px h-3.5 bg-line mx-1" />
                <button
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => handleSelectionAction('explain')}
                  className="h-7 px-2.5 rounded-full text-brand font-medium hover:bg-[var(--brand-soft)]"
                >
                  解释选中
                </button>
                <button
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => handleSelectionAction('translate')}
                  className="h-7 px-2 rounded-full text-brand font-medium hover:bg-[var(--brand-soft)]"
                >
                  翻译
                </button>
                <button
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => handleSelectionAction('excerpt')}
                  className="h-7 px-2 rounded-full text-emerald font-medium hover:bg-[var(--emerald-soft)]"
                >
                  摘录
                </button>
              </>
            )}
          </div>
        )}
      </section>

      {/* Draggable Split Resizer */}
      <div
        onMouseDown={startResize}
        title="拖拽调整左右栏宽度"
        className="hidden md:block w-1.5 cursor-col-resize hover:bg-[var(--brand-soft)] transition shrink-0"
      />

      {/* Right: Editorial Reading Pane */}
      <section className={`${mobilePane === 'notes' ? 'flex' : 'hidden'} md:flex flex-1 flex-col min-w-0 min-h-0 overflow-hidden bg-surface ink-glass`}>
        <nav className="flex items-center gap-1 px-6 pt-2 border-b border-line shrink-0 overflow-x-auto no-scrollbar">
          {[
            ['overview', '① 鸟瞰速懂'],
            ['method', '② 方法与复现'],
            ['eval', '③ 实验与挑刺'],
            ['notes', '④ 我的批注'],
            ['qa', '⑤ AI 追问'],
          ].map(([k, label]) => (
            <button
              key={k}
              onClick={() => switchTab(k)}
              className={`px-3 py-2.5 text-[13px] border-b-2 transition whitespace-nowrap ${
                tab === k
                  ? 'border-brand text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink'
              }`}
            >
              {label}
            </button>
          ))}
        </nav>

        <div
          ref={rightScrollRef}
          onMouseUp={handleRightMouseUp}
          onMouseDown={(e) => {
            if (!e.target.closest?.('.pw-sticker')) setSticker(null)
          }}
          className="flex-1 min-h-0 overflow-y-auto px-7 py-7 md:px-10"
        >
          <div className="max-w-[680px] mx-auto">
            {paper?.analyzing && (
              <div className="mb-5 px-4 py-2.5 rounded-xl border border-brand/25 bg-[var(--brand-soft)] text-xs text-brand flex items-center gap-2.5">
                <Sparkles className="w-3.5 h-3.5 animate-pulse shrink-0" />
                <span>正在后台深度精读全篇（约 20~40 秒），可先翻阅左侧原版 PDF 或阅读下方速览，完成后将自动无感刷新...</span>
              </div>
            )}
            {tab === 'overview' && (
              <div className="space-y-6">
                <div>
                  <div className="text-xs font-semibold text-brand uppercase tracking-wider mb-2">
                    {a.paper_type || '前沿论文'} · {paper.paper_id} · {paper.num_pages} 页
                  </div>
                  <h1 className="text-2xl font-semibold text-ink leading-snug ink-serif">
                    {a.title_zh || paper.title}
                  </h1>
                  <p className="text-xs text-muted mt-1.5">{paper.title}</p>
                </div>

                {a.one_liner && (
                  <div className="pl-4 border-l-2 border-brand text-[15px] leading-relaxed text-ink font-medium">
                    {renderRichText(a.one_liner)}
                  </div>
                )}

                {/* Gemini-style Conversational Feynman Analogy Story */}
                {a.feynman_story && (
                  <div className="rounded-xl border border-brand/30 bg-[var(--brand-soft)]/45 px-5 py-4 space-y-2">
                    <div className="text-xs font-semibold text-brand flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5" />
                      <span>大白话比喻精讲（像朋友聊天一样听懂这篇论文）</span>
                    </div>
                    <div className="text-[14px] leading-7 text-ink whitespace-pre-wrap">
                      {renderRichText(a.feynman_story)}
                    </div>
                  </div>
                )}

                {/* 4 Cognitive Bridges: Plain Scenario · Prerequisites · Aha Moment · Old vs New */}
                {a.plain_scenario && (
                  <div className="rounded-xl bg-subtle/60 border border-line px-4 py-3.5 space-y-1">
                    <div className="text-xs font-semibold text-brand">大白话场景：它到底在解决什么事？</div>
                    <p className="text-[14px] leading-7 text-prose">{renderRichText(a.plain_scenario)}</p>
                  </div>
                )}

                {Array.isArray(a.prerequisites) && a.prerequisites.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-xs font-semibold text-muted">读前先懂这几个前置概念</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {a.prerequisites.slice(0, 4).map((pr, pi) => {
                        if (typeof pr === 'string') {
                          const info = prereqBox[pr]
                          return (
                            <button
                              key={pi}
                              type="button"
                              onClick={() => explainPrereq(pr)}
                              className={`text-left rounded-lg border px-3 py-2 text-xs leading-5 transition ${
                                info
                                  ? 'border-brand/50 bg-[var(--brand-soft)]/50'
                                  : 'border-line bg-surface hover:border-brand/50'
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-semibold text-ink">{pr}</span>
                                <span className="text-[10.5px] text-brand shrink-0">{info ? '收起' : '点我秒懂'}</span>
                              </div>
                              {info && <div className="mt-1.5 text-prose leading-5">{info.text}</div>}
                            </button>
                          )
                        }
                        const term = pr?.term || pr?.name || ''
                        const exp = pr?.explain || pr?.desc || pr?.description || ''
                        if (!term && !exp) return null
                        return (
                          <div key={pi} className="rounded-lg border border-line bg-surface px-3 py-2 text-xs leading-5">
                            {term && <span className="font-semibold text-ink mr-1.5">{term}{exp ? '：' : ''}</span>}
                            {exp && <span className="text-prose">{exp}</span>}
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )}

                {a.aha_moment && (
                  <div className="rounded-xl border border-brand/25 bg-[var(--brand-soft)] px-4 py-3 space-y-1">
                    <div className="text-xs font-semibold text-brand">核心灵感（Aha Moment）</div>
                    <p className="text-[13.5px] leading-6 text-ink">{renderRichText(a.aha_moment)}</p>
                  </div>
                )}

                {a.old_vs_new && (a.old_vs_new.old_way || a.old_vs_new.new_way) && (
                  <div className="rounded-xl border border-line overflow-hidden divide-y divide-line text-[13px]">
                    {a.old_vs_new.old_way && (
                      <div className="grid grid-cols-[76px_1fr] gap-3 px-4 py-2.5 bg-subtle/30">
                        <span className="font-semibold text-muted">旧做法</span>
                        <span className="text-prose leading-6">{renderRichText(a.old_vs_new.old_way)}</span>
                      </div>
                    )}
                    {a.old_vs_new.bottleneck && (
                      <div className="grid grid-cols-[76px_1fr] gap-3 px-4 py-2.5">
                        <span className="font-semibold text-[var(--rose)]">卡死在哪</span>
                        <span className="text-prose leading-6">{renderRichText(a.old_vs_new.bottleneck)}</span>
                      </div>
                    )}
                    {a.old_vs_new.new_way && (
                      <div className="grid grid-cols-[76px_1fr] gap-3 px-4 py-2.5 bg-[var(--emerald-soft)]/40">
                        <span className="font-semibold text-emerald">本文破局</span>
                        <span className="text-ink font-medium leading-6">{renderRichText(a.old_vs_new.new_way)}</span>
                      </div>
                    )}
                  </div>
                )}

                {a.paper_impact && (
                  <div className="rounded-xl border border-emerald/25 bg-[var(--emerald-soft)]/35 px-4 py-3.5 space-y-1">
                    <div className="text-xs font-semibold text-emerald">论文特点与它真正帮助了什么</div>
                    <p className="text-[13.5px] leading-6 text-ink">{renderRichText(a.paper_impact)}</p>
                  </div>
                )}

                {(Array.isArray(a.strengths) && a.strengths.length > 0) || (Array.isArray(a.limitations) && a.limitations.length > 0) ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {Array.isArray(a.strengths) && a.strengths.length > 0 && (
                      <div className="rounded-xl border border-emerald/25 bg-surface px-4 py-3 space-y-1.5">
                        <div className="text-xs font-semibold text-emerald">核心优点</div>
                        <ul className="space-y-1 text-xs leading-5 text-prose list-disc pl-4">
                          {a.strengths.map((s, i) => (
                            <li key={i}>{renderRichText(s)}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {Array.isArray(a.limitations) && a.limitations.length > 0 && (
                      <div className="rounded-xl border border-[var(--rose)]/25 bg-surface px-4 py-3 space-y-1.5">
                        <div className="text-xs font-semibold text-[var(--rose)]">局限与审稿人挑刺</div>
                        <ul className="space-y-1 text-xs leading-5 text-prose list-disc pl-4">
                          {a.limitations.map((l, i) => (
                            <li key={i}>{renderRichText(l)}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                ) : null}

                {a.concrete_walkthrough?.scenario && (
                  <div className="pt-5 border-t border-line space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="text-base font-semibold text-ink ink-serif">端到端具象案例走查</h3>
                      {a.concrete_walkthrough.page && (
                        <button
                          onClick={() => jumpToPage(a.concrete_walkthrough.page, '案例原图')}
                          className="text-xs font-mono px-2 py-0.5 rounded bg-subtle text-brand hover:bg-[var(--brand-soft)]"
                        >
                          p.{a.concrete_walkthrough.page}
                        </button>
                      )}
                    </div>
                    <p className="text-sm font-medium text-ink">{renderRichText(a.concrete_walkthrough.scenario)}</p>
                    <div className="border-l-2 border-line-strong ml-2 pl-4 space-y-3">
                      {(a.concrete_walkthrough.steps || []).map((s, i) => (
                        <div key={i}>
                          <div className="text-xs font-semibold text-ink">{s.actor || `步骤 ${i + 1}`}</div>
                          <div className="text-[13.5px] leading-relaxed text-prose mt-0.5">{renderRichText(s.action)}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {mermaidSvg && (
                  <div className="pt-5 border-t border-line space-y-3">
                    <h3 className="text-base font-semibold text-ink ink-serif">核心机制流程图</h3>
                    <div
                      className="rounded-xl border border-line bg-subtle p-4 overflow-x-auto text-center"
                      dangerouslySetInnerHTML={{ __html: mermaidSvg }}
                    />
                  </div>
                )}

                <div className="pt-5 border-t border-line space-y-2">
                  <h3 className="text-base font-semibold text-ink ink-serif">研究背景与核心问题</h3>
                  <p className="text-sm leading-7 text-prose">{renderRichText(a.background)}</p>
                  <p className="text-sm leading-7 text-prose">{renderRichText(a.core_problem)}</p>
                </div>

                {related.length > 0 && (
                  <div className="pt-5 border-t border-line space-y-2.5">
                    <h3 className="text-base font-semibold text-ink ink-serif">关联论文推荐（来自已读库）</h3>
                    <div className="space-y-2">
                      {related.map((r) => (
                        <button
                          key={r.paper_id}
                          onClick={() => onOpenPaper(r.paper_id)}
                          className="w-full text-left px-3.5 py-2.5 rounded-lg border border-line hover:border-brand bg-subtle/40 transition flex items-center justify-between gap-3"
                        >
                          <div className="min-w-0">
                            <div className="text-xs font-semibold text-ink truncate">{r.title || r.paper_id}</div>
                            <div className="text-[11.5px] text-muted truncate mt-0.5">{r.one_liner}</div>
                          </div>
                          <span className="text-[11px] font-mono text-muted shrink-0">{r.paper_id}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {tab === 'method' && (
              <div className="space-y-6">
                <div>
                  <h3 className="text-base font-semibold text-ink ink-serif mb-2">整体方法框架</h3>
                  <p className="text-sm leading-7 text-prose">{a.method_overview}</p>
                </div>
                <div className="divide-y divide-line">
                  {(a.method_steps || []).map((step, i) => {
                    const imgRel = step.page && assets[String(step.page)] ? `/vault-files/${assets[String(step.page)]}` : ''
                    const dd = deepDives[i]
                    return (
                      <div key={i} className="py-5 space-y-2.5">
                        <div className="flex items-start justify-between gap-3">
                          <div className="text-[15px] font-semibold text-ink">
                            <span className="font-mono text-xs text-brand mr-2">0{i + 1}</span>
                            {step.title}
                          </div>
                          {step.page && (
                            <button
                              onClick={() => jumpToPage(step.page, step.figure_or_section || '')}
                              className="text-xs font-mono px-2 py-0.5 rounded bg-subtle text-brand hover:bg-[var(--brand-soft)] shrink-0"
                            >
                              p.{step.page} {step.figure_or_section || ''}
                            </button>
                          )}
                        </div>
                        {step.intuition && (
                          <div className="text-xs leading-relaxed text-ink bg-subtle rounded-lg px-3 py-2">
                            <strong>直觉：</strong>{renderRichText(step.intuition)}
                          </div>
                        )}
                        <ul className="list-disc pl-5 space-y-1 text-sm leading-7 text-prose">
                          {(step.key_points || [step.detail]).filter(Boolean).map((kp, j) => (
                            <li key={j}>{renderRichText(kp)}</li>
                          ))}
                        </ul>
                        {step.why_it_works && (
                          <div className="text-xs text-muted pl-3 border-l-2 border-emerald leading-relaxed">
                            <strong>设计动机：</strong>{renderRichText(step.why_it_works)}
                          </div>
                        )}
                        <div className="pt-1">
                          <button
                            onClick={() => handleDeepDive(i, step)}
                            className="h-7 px-3 rounded-lg border border-line text-xs text-ink hover:bg-subtle"
                          >
                            {dd?.loading ? '拆解中...' : dd?.text ? (dd.open ? '收起拆解' : '展开拆解') : '再讲透一点'}
                          </button>
                        </div>
                        {dd?.open && (
                          <div className="text-xs leading-7 text-prose bg-subtle rounded-lg p-3.5 whitespace-pre-wrap">
                            {dd.text}
                          </div>
                        )}
                        {imgRel && (
                          <img
                            src={imgRel}
                            alt={`p.${step.page}`}
                            onClick={() => onOpenImage(imgRel, `第 ${step.page} 页原文图解`)}
                            className="max-h-56 rounded-lg border border-line cursor-zoom-in bg-white"
                          />
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            {tab === 'eval' && (
              <div className="space-y-6">
                <div>
                  <h3 className="text-base font-semibold text-ink ink-serif mb-2">实验设置与核心发现</h3>
                  <p className="text-sm leading-7 text-prose mb-2">{renderRichText(a.experiment_setup)}</p>
                  <ul className="list-disc pl-5 space-y-1.5 text-sm leading-7 text-prose">
                    {(a.key_results || []).map((r, i) => {
                      const txt = typeof r === 'string' ? r : r.finding
                      const p = typeof r === 'object' ? r.page : null
                      return (
                        <li key={i}>
                          {renderRichText(txt)}
                          {p && (
                            <button
                              onClick={() => jumpToPage(p, '实验数据')}
                              className="ml-2 text-xs font-mono text-brand hover:underline"
                            >
                              p.{p}
                            </button>
                          )}
                        </li>
                      )
                    })}
                  </ul>
                  {a.conclusion && (
                    <p className="text-sm leading-7 text-ink mt-3">
                      <strong>核心结论：</strong>{renderRichText(a.conclusion)}
                    </p>
                  )}
                </div>

                {(a.limitations_and_red_flags || []).length > 0 && (
                  <div className="pt-5 border-t border-line">
                    <h3 className="text-base font-semibold text-[var(--rose)] ink-serif mb-2">局限性与红旗</h3>
                    <ul className="list-disc pl-5 space-y-1 text-sm leading-7 text-prose">
                      {a.limitations_and_red_flags.map((l, i) => (
                        <li key={i}>{renderRichText(l)}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {a.engineering_takeaway && (
                  <div className="pt-5 border-t border-line">
                    <h3 className="text-base font-semibold text-ink ink-serif mb-2">工程落地评估</h3>
                    <p className="text-sm leading-7 text-prose">{renderRichText(a.engineering_takeaway)}</p>
                  </div>
                )}
              </div>
            )}

            {tab === 'notes' && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-base font-semibold text-ink ink-serif">我的思考、划词摘录与批注</h3>
                  <span className="text-xs text-muted">{noteStatus}</span>
                </div>
                <textarea
                  value={noteText}
                  onChange={(e) => setNoteText(e.target.value)}
                  placeholder="在这里记录你的阅读启发、复现计划，或在左侧 PDF 中划选任意段落点击底栏「摘录」自动追加..."
                  className="w-full min-h-[380px] rounded-xl border border-line bg-subtle p-4 text-sm leading-7 text-ink outline-none focus:border-brand resize-y"
                />
                <div className="flex justify-end">
                  <button
                    onClick={() => saveNote()}
                    className="h-8 px-4 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90"
                  >
                    保存批注
                  </button>
                </div>
              </div>
            )}

            {tab === 'qa' && (
              <div className="flex flex-col h-[calc(100vh-170px)]">
                <div className="flex-1 overflow-y-auto space-y-3 pb-4">
                  {qaHistory.length === 0 ? (
                    <p className="text-sm text-muted leading-7">
                      对当前正在看的这一页、某个公式或机制有疑问？直接提问或在左侧 PDF 划选段落点击底栏「解释选中 / 翻译」，问答记录会随「收录进 Obsidian」一并保存。
                    </p>
                  ) : (
                    qaHistory.map((item, i) => (
                      <div key={i} className="space-y-2">
                        <div className="ml-auto max-w-[85%] w-fit px-3.5 py-2 rounded-xl bg-ink text-[var(--surface)] text-xs leading-relaxed">
                          {item.q}
                        </div>
                        <div className="max-w-[92%] px-4 py-3 rounded-xl bg-subtle text-sm leading-7 text-prose whitespace-pre-wrap">
                          {renderRichText(item.a)}
                        </div>
                      </div>
                    ))
                  )}
                  <div ref={qaEndRef} />
                </div>
                <div className="pt-2 pb-2 flex flex-wrap gap-1.5">
                  {[
                    '用 3 句话帮我向导师/团队口头汇报这篇论文',
                    '如果自己写代码复现，最核心的坑在哪？',
                    '站在审稿人视角，这篇论文最大的漏洞是什么？',
                    '这篇论文的实验有没有隐藏的局限？',
                  ].map((q) => (
                    <button
                      key={q}
                      type="button"
                      disabled={qaBusy}
                      onClick={() => sendQaPrompt(q)}
                      className="px-2.5 py-1 rounded-full border border-line bg-subtle/60 text-[11.5px] text-prose hover:border-brand hover:text-brand disabled:opacity-40 transition"
                    >
                      {q}
                    </button>
                  ))}
                </div>
                <form onSubmit={handleAsk} className="pt-2.5 border-t border-line flex items-center gap-2">
                  <input
                    value={qaInput}
                    onChange={(e) => setQaInput(e.target.value)}
                    placeholder={`针对第 ${pageNum} 页或整篇论文向 AI 导师提问...`}
                    className="flex-1 h-9 px-3.5 rounded-lg border border-line bg-subtle text-sm text-ink outline-none focus:border-brand"
                  />
                  <button
                    type="submit"
                    disabled={qaBusy}
                    className="h-9 px-4 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90 disabled:opacity-50 inline-flex items-center gap-1"
                  >
                    <Send className="w-3.5 h-3.5" />
                    <span>发送</span>
                  </button>
                </form>
              </div>
            )}
          </div>
        </div>
      </section>

      {sticker && (
        <div
          style={{ left: `${sticker.x}px`, top: `${sticker.y}px` }}
          className="pw-sticker fixed z-[100] max-w-[360px] rounded-xl border border-brand/40 bg-surface shadow-2xl p-2 text-xs"
        >
          <div className="flex items-center gap-1.5">
            <button
              onClick={askStickerExplain}
              disabled={sticker.loading}
              className="h-7 px-2.5 rounded-lg bg-brand text-white font-medium hover:opacity-90 disabled:opacity-50 inline-flex items-center gap-1 whitespace-nowrap"
            >
              <Sparkles className="w-3 h-3" />
              <span>{sticker.loading ? '解释中...' : '秒懂这个词'}</span>
            </button>
            <button
              onClick={() => {
                const q = `请结合本文详细解释：${sticker.text}`
                setSticker(null)
                switchTab('qa')
                sendQaPrompt(q)
              }}
              className="h-7 px-2.5 rounded-lg bg-subtle text-ink hover:bg-line/50 whitespace-nowrap"
            >
              送去追问
            </button>
            <button
              onClick={() => setSticker(null)}
              className="w-6 h-7 rounded-lg text-muted hover:text-ink text-center"
              title="关闭"
            >
              ×
            </button>
          </div>
          {sticker.answer && (
            <div className="mt-2 pt-2 border-t border-line text-[12.5px] leading-6 text-prose max-h-52 overflow-y-auto whitespace-pre-wrap">
              {renderRichText(sticker.answer)}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
