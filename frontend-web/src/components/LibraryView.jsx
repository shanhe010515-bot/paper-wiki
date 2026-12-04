import React, { useMemo, useState } from 'react'
import { FileUp, RefreshCw, Search, Sparkles, Trash2 } from 'lucide-react'
import { renderRichText } from '../lib/format'

export default function LibraryView({
  tab,
  cachedPapers,
  savedPapers,
  filterQuery,
  selectedIds,
  onToggleSelect,
  onClearSelect,
  onCompare,
  onOpenPaper,
  onAnalyzeArxiv,
  onUploadPdf,
  onStartAnalyzeSaved,
  onRemoveSaved,
}) {
  const [arxivInput, setArxivInput] = useState('')
  const [dragOver, setDragOver] = useState(false)
  const [reviewOffset, setReviewOffset] = useState(0)
  const [savedCat, setSavedCat] = useState('全部')
  const [savedReadFilter, setSavedReadFilter] = useState('all') // 'all' | 'unread' | 'read'

  const savedReadCounts = useMemo(() => {
    let read = 0
    let unread = 0
    for (const p of savedPapers || []) {
      const isRead = p.read_status === 'ready' || p.read_status === 'ingested'
      if (isRead) read++
      else unread++
    }
    return { all: (savedPapers || []).length, unread, read }
  }, [savedPapers])

  const savedCategories = useMemo(() => {
    const counts = new Map()
    for (const p of savedPapers || []) {
      const tag = (p.domain_tag || '').trim() || '未分类'
      counts.set(tag, (counts.get(tag) || 0) + 1)
    }
    const entries = Array.from(counts.entries()).sort((a, b) => b[1] - a[1])
    return [['全部', (savedPapers || []).length], ...entries]
  }, [savedPapers])

  const reviewPool = useMemo(() => {
    const items = []
    for (const p of cachedPapers || []) {
      const insight = p.one_liner || ''
      if (insight) {
        items.push({
          id: p.paper_id,
          title: p.title || p.paper_id,
          topic: p.recommended_topic || '已精读',
          insight,
          canOpen: true,
        })
      }
    }
    for (const s of savedPapers || []) {
      const insight = s.highlight || ''
      if (insight && !items.some((x) => x.id === s.paper_id)) {
        items.push({
          id: s.paper_id,
          title: s.title_zh || s.title || s.paper_id,
          topic: s.domain_tag || '想看书架',
          insight,
          canOpen: s.read_status === 'ready' || s.read_status === 'ingested',
          savedObj: s,
        })
      }
    }
    return items
  }, [cachedPapers, savedPapers])

  const daySeed = Math.floor(Date.now() / 86400000)
  const reviewItem = reviewPool.length > 0 ? reviewPool[(daySeed + reviewOffset) % reviewPool.length] : null

  const q = (filterQuery || '').trim().toLowerCase()

  function handleSubmit(e) {
    e.preventDefault()
    if (!arxivInput.trim()) return
    onAnalyzeArxiv(arxivInput.trim())
    setArxivInput('')
  }

  function handleDrop(e) {
    e.preventDefault()
    setDragOver(false)
    const files = Array.from(e.dataTransfer?.files || []).filter((f) => f.name.toLowerCase().endsWith('.pdf'))
    if (files.length > 0) onUploadPdf(files)
  }

  const ingestedList = cachedPapers.filter((p) => p.ingested)
  const list = tab === 'ingested' ? ingestedList : cachedPapers
  const filteredCached = list.filter(
    (p) => !q || `${p.title || ''} ${p.one_liner || ''} ${p.recommended_topic || ''} ${p.paper_id || ''}`.toLowerCase().includes(q)
  )
  const filteredSaved = savedPapers.filter((p) => {
    const isRead = p.read_status === 'ready' || p.read_status === 'ingested'
    if (savedReadFilter === 'read' && !isRead) return false
    if (savedReadFilter === 'unread' && isRead) return false
    const tag = (p.domain_tag || '').trim() || '未分类'
    if (savedCat !== '全部' && tag !== savedCat) return false
    return !q || `${p.title || ''} ${p.title_zh || ''} ${p.domain_tag || ''} ${p.paper_id || ''}`.toLowerCase().includes(q)
  })

  return (
    <main className="flex-1 overflow-y-auto bg-canvas ink-canvas px-6 py-6 md:px-10 md:py-7">
      <div className="max-w-[1140px] mx-auto space-y-5">
        {/* Clean Quick-Import Bar with PDF Drag-Drop */}
        <form
          onSubmit={handleSubmit}
          onDragOver={(e) => {
            e.preventDefault()
            setDragOver(true)
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
          className={`flex flex-wrap sm:flex-nowrap items-center gap-2 px-3.5 py-2 rounded-xl border bg-surface ink-glass transition ${
            dragOver ? 'border-dashed border-brand bg-[var(--brand-soft)]' : 'border-line focus-within:border-brand'
          }`}
        >
          <Search className="w-4 h-4 text-muted shrink-0" />
          <input
            value={arxivInput}
            onChange={(e) => setArxivInput(e.target.value)}
            placeholder="粘贴 arXiv ID / 链接（如 2611.36826），或直接将本地 PDF 拖放至此..."
            className="flex-1 h-9 bg-transparent text-sm text-ink placeholder:text-muted outline-none min-w-0"
          />
          <label className="h-8 px-3 rounded-lg border border-line text-xs font-medium text-ink hover:bg-subtle cursor-pointer inline-flex items-center gap-1.5 shrink-0">
            <FileUp className="w-3.5 h-3.5" />
            <span>批量上传 PDF</span>
            <input
              type="file"
              accept=".pdf"
              multiple
              className="hidden"
              onChange={(e) => {
                const files = Array.from(e.target.files || [])
                if (files.length > 0) onUploadPdf(files)
                e.target.value = ''
              }}
            />
          </label>
          <button
            type="submit"
            className="h-8 px-4 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90 transition shrink-0"
          >
            开始精读
          </button>
        </form>

        {/* Daily Review Card (Spaced Repetition — prevents saved papers from gathering dust) */}
        {reviewItem && (
          <div className="rounded-xl border border-line bg-surface ink-glass px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex items-center gap-2 text-[11px] font-semibold text-brand">
                <Sparkles className="w-3.5 h-3.5" />
                <span>今日回顾 · {reviewItem.topic}</span>
                <span className="text-muted font-normal truncate">· {reviewItem.title}</span>
              </div>
              <p className="text-[13.5px] text-ink leading-relaxed line-clamp-2">{renderRichText(reviewItem.insight)}</p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {reviewPool.length > 1 && (
                <button
                  onClick={() => setReviewOffset((v) => v + 1)}
                  title="换一条旧笔记"
                  className="h-8 px-2.5 rounded-lg border border-line text-xs text-muted hover:text-ink hover:bg-subtle transition inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3 h-3" />
                  <span>换一条</span>
                </button>
              )}
              <button
                onClick={() =>
                  reviewItem.canOpen ? onOpenPaper(reviewItem.id) : onStartAnalyzeSaved(reviewItem.savedObj)
                }
                className="h-8 px-3 rounded-lg bg-[var(--brand-soft)] text-brand text-xs font-medium hover:opacity-90 transition"
              >
                {reviewItem.canOpen ? '重温精读' : '开始精读'}
              </button>
            </div>
          </div>
        )}

        {/* Paper Sheet */}
        <div className="rounded-xl border border-line bg-surface ink-glass overflow-hidden">
          {tab === 'saved' ? (
            <>
              {(savedPapers.length > 0) && (
                <div className="px-5 py-3 border-b border-line flex flex-wrap items-center justify-between gap-2 bg-subtle/30">
                  <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
                    {[
                      ['all', '全部', savedReadCounts.all],
                      ['unread', '未读', savedReadCounts.unread],
                      ['read', '已读', savedReadCounts.read],
                    ].map(([k, label, cnt]) => {
                      const active = savedReadFilter === k
                      return (
                        <button
                          key={k}
                          onClick={() => setSavedReadFilter(k)}
                          className={`px-3 py-1 rounded-full text-xs whitespace-nowrap transition shrink-0 ${
                            active
                              ? 'bg-ink text-[var(--surface)] font-semibold'
                              : 'bg-surface border border-line text-prose hover:border-ink/40'
                          }`}
                        >
                          {label} <span className="opacity-75 font-mono text-[11px]">{cnt}</span>
                        </button>
                      )
                    })}
                    {savedCategories.length > 1 && <span className="w-px h-4 bg-line mx-1 shrink-0" />}
                    {savedCategories.length > 1 &&
                      savedCategories.map(([cat, cnt]) => {
                        const active = savedCat === cat
                        return (
                          <button
                            key={cat}
                            onClick={() => setSavedCat(cat)}
                            className={`px-3 py-1 rounded-full text-xs whitespace-nowrap transition shrink-0 ${
                              active
                                ? 'bg-brand text-white font-semibold'
                                : 'bg-surface border border-line text-prose hover:border-brand/50'
                            }`}
                          >
                            {cat} <span className="opacity-75 font-mono text-[11px]">{cnt}</span>
                          </button>
                        )
                      })}
                  </div>
                </div>
              )}
              {filteredSaved.length === 0 ? (
                <div className="py-16 text-center text-sm text-muted">
                  当前分类暂无内容。在发现流点「收藏」即可加入想看书架（零模型额度消耗）。
                </div>
              ) : (
                <div className="divide-y divide-line">
                  {filteredSaved.map((p) => {
                  const isReady = p.read_status === 'ready' || p.read_status === 'ingested'
                  const isBusy = p.read_status === 'analyzing'
                  return (
                    <div
                      key={p.paper_id}
                      className="px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-subtle/50 transition"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 min-w-0">
                          <span
                            className={`px-1.5 py-0.5 rounded text-[10.5px] font-semibold shrink-0 ${
                              isReady
                                ? 'bg-[var(--emerald-soft)] text-emerald'
                                : 'bg-subtle text-muted'
                            }`}
                          >
                            {isReady ? '已读' : '未读'}
                          </span>
                          <div className="text-sm font-semibold text-ink truncate ink-serif">
                            {p.title_zh || p.title || p.paper_id}
                          </div>
                        </div>
                        <div className="text-xs text-muted mt-1 line-clamp-1">
                          {renderRichText(p.highlight || p.title)}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {p.domain_tag && (
                          <span className="px-2 py-0.5 rounded-md bg-subtle text-xs text-prose">
                            {p.domain_tag}
                          </span>
                        )}
                        <span className="font-mono text-xs text-muted">{p.paper_id}</span>
                        {isReady ? (
                          <button
                            onClick={() => onOpenPaper(p.paper_id)}
                            className="h-7 px-3 rounded-md bg-emerald text-white text-xs font-medium hover:opacity-90"
                          >
                            打开精读
                          </button>
                        ) : (
                          <button
                            disabled={isBusy}
                            onClick={() => onStartAnalyzeSaved(p)}
                            className="h-7 px-3 rounded-md bg-brand text-white text-xs font-medium hover:opacity-90 disabled:opacity-50"
                          >
                            {isBusy ? '解析中...' : '开始精读'}
                          </button>
                        )}
                        <button
                          onClick={() => onRemoveSaved(p.paper_id)}
                          title="移除"
                          className="w-7 h-7 rounded-md flex items-center justify-center text-muted hover:text-[var(--rose)] hover:bg-subtle"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
              )}
            </>
          ) : filteredCached.length === 0 ? (
            <div className="py-16 text-center text-sm text-muted">
              {tab === 'ingested'
                ? '暂无已入库 Obsidian 的论文，在精读页点击「收录进 Obsidian」即可同步。'
                : '暂无匹配的论文记录。'}
            </div>
          ) : (
            <div className="divide-y divide-line">
              {filteredCached.map((p) => {
                const isSel = selectedIds.has(p.paper_id)
                const dt = (p.updated_at || '').slice(5, 10)
                return (
                  <div
                    key={p.paper_id}
                    onClick={() => {
                      if (selectedIds.size > 0) onToggleSelect(p.paper_id)
                      else onOpenPaper(p.paper_id)
                    }}
                    className={`px-5 py-3.5 grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_160px_92px_74px] gap-3 items-center cursor-pointer transition ${
                      isSel ? 'bg-[var(--brand-soft)]' : 'hover:bg-subtle/50'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <label
                        onClick={(e) => e.stopPropagation()}
                        className="w-8 h-8 -ml-1.5 rounded-lg flex items-center justify-center hover:bg-subtle cursor-pointer shrink-0"
                      >
                        <input
                          type="checkbox"
                          checked={isSel}
                          onChange={() => onToggleSelect(p.paper_id)}
                          className="w-4 h-4 accent-[var(--brand)] cursor-pointer"
                        />
                      </label>
                      <div className="min-w-0 flex-1">
                        <div className="text-[14px] font-semibold text-ink line-clamp-1 ink-serif">
                          {p.title || p.paper_id}
                        </div>
                        <div className="text-xs text-muted mt-0.5 line-clamp-1">
                          {p.one_liner || '点击进入双栏原版 PDF 对照精读'}
                        </div>
                      </div>
                    </div>
                    <div className="hidden md:block truncate">
                      <span className="inline-block px-2 py-0.5 rounded-md bg-[var(--brand-soft)] text-brand text-[11.5px] font-medium truncate max-w-full">
                        {p.recommended_topic || '前沿论文'}
                      </span>
                    </div>
                    <div className="hidden md:block font-mono text-xs text-muted truncate">
                      {p.paper_id}
                    </div>
                    <div
                      className={`hidden md:flex items-center justify-end gap-1.5 text-xs ${
                        p.ingested ? 'text-emerald font-medium' : 'text-muted'
                      }`}
                    >
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          p.ingested ? 'bg-emerald' : 'bg-line-strong'
                        }`}
                      />
                      <span>{p.ingested ? '已入库' : dt || '已精读'}</span>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Floating Multi-Paper Compare Bar */}
      {selectedIds.size > 0 && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-30 flex items-center gap-3 px-4 py-2 rounded-xl bg-ink text-[var(--surface)] shadow-xl text-xs font-medium">
          <span>
            {selectedIds.size >= 2
              ? `已选 ${selectedIds.size} 篇论文`
              : '已选 1 篇（再点任意行即可多选对比）'}
          </span>
          {selectedIds.size >= 2 && (
            <button
              onClick={onCompare}
              className="h-7 px-3 rounded-lg bg-brand text-white font-medium hover:opacity-90 inline-flex items-center gap-1"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>生成横向对比矩阵</span>
            </button>
          )}
          <button
            onClick={onClearSelect}
            className="h-7 px-2.5 rounded-lg border border-white/25 hover:bg-white/10"
          >
            清空
          </button>
        </div>
      )}
    </main>
  )
}
