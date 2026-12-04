import React, { useEffect, useState } from 'react'
import { Copy, Download, Search, Sparkles, X } from 'lucide-react'
import { downloadShareCardPng, renderRichText } from '../lib/format'

function ModalShell({ open, onClose, title, width = 'max-w-xl', children }) {
  if (!open) return null
  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 bg-black/45 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className={`w-full ${width} max-h-[85vh] overflow-y-auto rounded-2xl border border-line bg-surface shadow-2xl p-6`}
      >
        {title && (
          <div className="flex items-center justify-between gap-3 mb-4">
            <h3 className="text-base font-semibold text-ink">{title}</h3>
            <button onClick={onClose} className="w-7 h-7 rounded-lg flex items-center justify-center text-muted hover:bg-subtle hover:text-ink">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}
        {children}
      </div>
    </div>
  )
}

export function CommandPaletteModal({
  open,
  onClose,
  cachedPapers,
  onOpenPaper,
  onAnalyzeArxiv,
  onBookmark,
  onNavigate,
}) {
  const [query, setQuery] = useState('')
  const [online, setOnline] = useState([])
  const [searching, setSearching] = useState(false)
  const [searched, setSearched] = useState(false)
  const [savedIds, setSavedIds] = useState(new Set())

  useEffect(() => {
    if (!open) {
      setQuery('')
      setOnline([])
      setSearching(false)
      setSearched(false)
      return
    }
  }, [open])

  useEffect(() => {
    const q = query.trim()
    if (!open || q.length < 2) {
      setOnline([])
      setSearching(false)
      setSearched(false)
      return
    }
    let cancelled = false
    setSearching(true)
    setSearched(false)
    const t = setTimeout(() => {
      fetch(`/api/search/online?q=${encodeURIComponent(q)}&limit=6`)
        .then((r) => r.json())
        .then((d) => {
          if (cancelled) return
          setOnline(d.results || [])
          setSearched(true)
        })
        .catch(() => {
          if (!cancelled) setSearched(true)
        })
        .finally(() => {
          if (!cancelled) setSearching(false)
        })
    }, 350)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [query, open])

  if (!open) return null
  const q = query.trim().toLowerCase()
  const localMatches = cachedPapers
    .filter((p) => !q || `${p.title} ${p.paper_id} ${p.recommended_topic}`.toLowerCase().includes(q))
    .slice(0, 6)

  return (
    <div onClick={onClose} className="fixed inset-0 z-50 bg-black/45 backdrop-blur-sm flex items-start justify-center pt-[12vh] p-4">
      <div onClick={(e) => e.stopPropagation()} className="w-full max-w-xl rounded-2xl border border-line bg-surface shadow-2xl overflow-hidden">
        <div className="flex items-center gap-2.5 px-4 border-b border-line">
          <Search className="w-4 h-4 text-muted" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') onClose()
              if (e.key === 'Enter' && /\d{4}\.\d{4,5}/.test(query.trim())) {
                onClose()
                onAnalyzeArxiv(query.trim())
              }
            }}
            placeholder="搜已读论文、输入关键词联机搜全网 arXiv，或贴 arXiv ID 回车精读..."
            className="flex-1 h-12 bg-transparent text-sm text-ink outline-none placeholder:text-muted"
          />
        </div>
        <div className="max-h-96 overflow-y-auto p-2 space-y-1">
          {/\d{4}\.\d{4,5}/.test(query.trim()) && (
            <button
              onClick={() => {
                onClose()
                onAnalyzeArxiv(query.trim())
              }}
              className="w-full text-left px-3 py-2 rounded-lg bg-[var(--brand-soft)] text-brand text-xs font-medium flex justify-between"
            >
              <span>立即深度精读 arXiv: {query.trim()}</span>
              <span>回车</span>
            </button>
          )}
          {!q && (
            <>
              <div className="px-3 pt-1 pb-0.5 text-[11px] font-medium text-muted">快捷跳转</div>
              {[
                ['打开前沿发现流', 'feed'],
                ['打开今日精选雷达', 'radar'],
                ['查看全部已精读论文', 'cached'],
                ['查看想看书架', 'saved'],
              ].map(([label, key]) => (
                <button
                  key={key}
                  onClick={() => {
                    onClose()
                    onNavigate(key)
                  }}
                  className="w-full text-left px-3 py-2 rounded-lg text-xs text-ink hover:bg-subtle"
                >
                  {label}
                </button>
              ))}
            </>
          )}
          {localMatches.length > 0 && (
            <>
              <div className="px-3 pt-2 pb-0.5 text-[11px] font-medium text-muted">本地已精读</div>
              {localMatches.map((p) => (
                <button
                  key={p.paper_id}
                  onClick={() => {
                    onClose()
                    onOpenPaper(p.paper_id)
                  }}
                  className="w-full text-left px-3 py-2 rounded-lg text-xs text-ink hover:bg-subtle flex justify-between gap-3"
                >
                  <span className="truncate">{p.title || p.paper_id}</span>
                  <span className="font-mono text-muted shrink-0">{p.paper_id}</span>
                </button>
              ))}
            </>
          )}
          {searching && (
            <div className="px-3 py-3 text-xs text-brand flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 animate-pulse shrink-0" />
              <span>正在全网检索 arXiv 论文...</span>
            </div>
          )}
          {!searching && searched && online.length === 0 && localMatches.length === 0 && (
            <div className="px-3 py-4 text-center text-xs text-muted">
              未在 arXiv 找到匹配论文，试试缩短关键词或直接粘贴 arXiv ID 回车精读。
            </div>
          )}
          {online.length > 0 && (
            <>
              <div className="px-3 pt-2 pb-0.5 text-[11px] font-medium text-brand">全网 arXiv 检索结果（点标题精读 · 点右侧收藏）</div>
              {online.map((r) => {
                const isSaved = savedIds.has(r.arxiv_id)
                return (
                  <div
                    key={r.arxiv_id}
                    className="w-full px-3 py-1.5 rounded-lg text-xs text-ink hover:bg-subtle flex items-center justify-between gap-2"
                  >
                    <button
                      onClick={() => {
                        onClose()
                        onAnalyzeArxiv(r.arxiv_id, r.pdf_url || '', r.title || '')
                      }}
                      className="flex-1 min-w-0 text-left truncate py-0.5"
                    >
                      {r.title}
                    </button>
                    <span className="font-mono text-muted shrink-0">{r.arxiv_id}</span>
                    {onBookmark && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          onBookmark({
                            arxiv_id: r.arxiv_id,
                            title: r.title,
                            title_zh: r.title,
                            domain_tag: '检索收藏',
                            authors: r.authors || [],
                            highlight: r.summary || r.abstract || r.title,
                            pdf_url: r.pdf_url || `https://arxiv.org/pdf/${r.arxiv_id}.pdf`,
                          })
                          setSavedIds((prev) => new Set(prev).add(r.arxiv_id))
                        }}
                        className={`h-6 px-2 rounded-md text-[11px] shrink-0 transition ${
                          isSaved
                            ? 'bg-[var(--emerald-soft)] text-emerald font-medium'
                            : 'border border-line text-prose hover:border-brand hover:text-brand'
                        }`}
                      >
                        {isSaved ? '已收藏' : '收藏'}
                      </button>
                    )}
                  </div>
                )
              })}
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export function WikiIntelModal({ open, onClose }) {
  const [q, setQ] = useState('')
  const [output, setOutput] = useState('')
  const [busy, setBusy] = useState(false)

  async function askWiki(e) {
    e.preventDefault()
    if (!q.trim() || busy) return
    setBusy(true)
    setOutput('正在通过向量检索整个 Obsidian Wiki 并综合分析...')
    try {
      const res = await fetch('/api/wiki/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: q.trim() }),
      })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '检索失败')
      setOutput(d.answer || '')
    } catch (e) {
      setOutput('检索失败：' + e.message)
    } finally {
      setBusy(false)
    }
  }

  async function genWeekly() {
    setBusy(true)
    setOutput('正在汇总近 7 天精读论文并生成演进周报写入 Obsidian 03_Weekly/...')
    try {
      const res = await fetch('/api/wiki/weekly', { method: 'POST' })
      const d = await res.json()
      if (!res.ok) throw new Error(d.detail || '生成失败')
      setOutput(`已归档至 Obsidian：${d.weekly_path}（汇总 ${d.paper_count} 篇论文）\n\n${d.markdown || ''}`)
    } catch (e) {
      setOutput('生成失败：' + e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <ModalShell open={open} onClose={onClose} title="知识库问答与每周趋势周报" width="max-w-2xl">
      <p className="text-xs text-muted mb-4">
        基于本地向量检索跨论文综合回答问题，或将本周读过的论文一键合成演进周报写入 Obsidian 03_Weekly/。
      </p>
      <form onSubmit={askWiki} className="flex gap-2 mb-4">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="例如：我读过的 Agent 安全论文里，各自防御思路和局限有啥区别？"
          className="flex-1 h-9 px-3 rounded-lg border border-line bg-subtle text-sm text-ink outline-none focus:border-brand"
        />
        <button type="submit" disabled={busy} className="h-9 px-4 rounded-lg bg-brand text-white text-xs font-medium">
          综合检索
        </button>
        <button type="button" disabled={busy} onClick={genWeekly} className="h-9 px-3.5 rounded-lg bg-emerald text-white text-xs font-medium">
          生成周报
        </button>
      </form>
      {output && (
        <div className="max-h-[48vh] overflow-y-auto rounded-xl bg-subtle p-4 text-sm leading-7 text-prose whitespace-pre-wrap">
          {renderRichText(output)}
        </div>
      )}
    </ModalShell>
  )
}

export function SettingsModal({ open, onClose, onShowToast }) {
  const [focus, setFocus] = useState('')
  const [keywords, setKeywords] = useState('')
  const [venues, setVenues] = useState('')
  const [meta, setMeta] = useState('')

  useEffect(() => {
    if (!open) return
    fetch('/api/settings')
      .then((r) => r.json())
      .then((d) => {
        setFocus((d.research_focus || []).join(', '))
        setKeywords((d.keywords || []).join(', '))
        setVenues((d.top_venues || []).join(', '))
        setMeta(`精读模型：${d.deep_model} ｜ 发现流模型：${d.feed_model} ｜ 向量模型：${d.embedding_model}`)
      })
      .catch(() => {})
  }, [open])

  async function save() {
    const split = (s) => s.split(/[,，]/).map((x) => x.trim()).filter(Boolean)
    try {
      const res = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          research_focus: split(focus),
          keywords: split(keywords),
          top_venues: split(venues),
        }),
      })
      if (!res.ok) throw new Error('保存失败')
      onClose()
      onShowToast('已保存兴趣画像配置（profile.yaml）')
    } catch (e) {
      onShowToast('保存失败：' + e.message)
    }
  }

  return (
    <ModalShell open={open} onClose={onClose} title="兴趣画像与工作区设置">
      <div className="space-y-3">
        <div>
          <label className="block text-xs font-medium text-prose mb-1">关注领域（逗号分隔）</label>
          <input value={focus} onChange={(e) => setFocus(e.target.value)} className="w-full h-9 px-3 rounded-lg border border-line bg-subtle text-sm text-ink outline-none focus:border-brand" />
        </div>
        <div>
          <label className="block text-xs font-medium text-prose mb-1">高优关键词</label>
          <input value={keywords} onChange={(e) => setKeywords(e.target.value)} className="w-full h-9 px-3 rounded-lg border border-line bg-subtle text-sm text-ink outline-none focus:border-brand" />
        </div>
        <div>
          <label className="block text-xs font-medium text-prose mb-1">关注顶会</label>
          <input value={venues} onChange={(e) => setVenues(e.target.value)} className="w-full h-9 px-3 rounded-lg border border-line bg-subtle text-sm text-ink outline-none focus:border-brand" />
        </div>
        <div className="text-xs text-muted">{meta}</div>
        <div className="flex justify-end gap-2 pt-2">
          <button onClick={onClose} className="h-8 px-3 rounded-lg border border-line text-xs text-ink">取消</button>
          <button onClick={save} className="h-8 px-4 rounded-lg bg-brand text-white text-xs font-medium">保存配置</button>
        </div>
      </div>
    </ModalShell>
  )
}

export function ExportModal({ open, onClose, paper, onShowToast }) {
  if (!paper) return null
  const a = paper.analysis || {}

  async function copyMd() {
    onClose()
    const res = await fetch(`/api/papers/${encodeURIComponent(paper.paper_id)}/export?format=md`)
    await navigator.clipboard.writeText(await res.text())
    onShowToast('已复制完整精读 Markdown 到剪贴板')
  }

  return (
    <ModalShell open={open} onClose={onClose} title="导出笔记与生成分享卡片" width="max-w-md">
      <div className="space-y-2.5">
        <button
          onClick={() => {
            onClose()
            window.open(`/api/papers/${encodeURIComponent(paper.paper_id)}/export?format=md`, '_blank')
          }}
          className="w-full h-10 px-4 rounded-lg border border-line hover:bg-subtle text-xs font-medium text-ink flex items-center justify-between"
        >
          <span className="inline-flex items-center gap-2"><Download className="w-3.5 h-3.5" />下载 Markdown 笔记（含批注）</span>
          <span className="font-mono text-muted">.md</span>
        </button>
        <button
          onClick={() => {
            onClose()
            window.open(`/api/papers/${encodeURIComponent(paper.paper_id)}/export?format=zip`, '_blank')
          }}
          className="w-full h-10 px-4 rounded-lg border border-line hover:bg-subtle text-xs font-medium text-ink flex items-center justify-between"
        >
          <span className="inline-flex items-center gap-2"><Download className="w-3.5 h-3.5" />打包导出 Obsidian 压缩包（含标注图页）</span>
          <span className="font-mono text-muted">.zip</span>
        </button>
        <button
          onClick={copyMd}
          className="w-full h-10 px-4 rounded-lg border border-line hover:bg-subtle text-xs font-medium text-ink flex items-center justify-between"
        >
          <span className="inline-flex items-center gap-2"><Copy className="w-3.5 h-3.5" />一键复制 Markdown（贴入 Notion / 飞书）</span>
          <span className="text-muted">剪贴板</span>
        </button>
        <button
          onClick={() => {
            onClose()
            downloadShareCardPng({
              id: paper.paper_id,
              badge: a.recommended_topic || '深度精读',
              titleZh: a.title_zh || paper.title,
              subtitle: `${paper.title || ''} · ${paper.paper_id || ''}`,
              highlight: a.one_liner || '',
              problem: a.core_problem || a.background || '',
              method: a.method_overview || '',
              conclusion: a.conclusion || '',
            })
            onShowToast('已生成高清精读分享卡片（PNG）')
          }}
          className="w-full h-10 px-4 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90 flex items-center justify-between"
        >
          <span className="inline-flex items-center gap-2"><Sparkles className="w-3.5 h-3.5" />生成高清精读分享卡片</span>
          <span className="font-mono">.png</span>
        </button>
      </div>
    </ModalShell>
  )
}

export function CompareModal({ open, onClose, data, loading, onSaveToObsidian, onShowToast }) {
  return (
    <ModalShell open={open} onClose={onClose} title="多篇论文横向对比矩阵" width="max-w-3xl">
      {loading ? (
        <div className="py-10 text-center text-sm text-muted">正在结合你的 Obsidian 专题脉络生成横向对比报告...</div>
      ) : (
        <div className="space-y-4">
          <div className="flex justify-end gap-2">
            <button
              onClick={() => {
                navigator.clipboard.writeText(data?.markdown || '')
                onShowToast('已复制对比报告 Markdown')
              }}
              className="h-8 px-3 rounded-lg border border-line text-xs text-ink hover:bg-subtle"
            >
              复制 Markdown
            </button>
            <button
              onClick={onSaveToObsidian}
              className="h-8 px-3.5 rounded-lg bg-emerald text-white text-xs font-medium hover:opacity-90"
            >
              存入 Obsidian Wiki
            </button>
          </div>
          <div className="max-h-[58vh] overflow-y-auto rounded-xl bg-subtle p-4 text-sm leading-7 text-prose whitespace-pre-wrap">
            {data?.markdown || ''}
          </div>
        </div>
      )}
    </ModalShell>
  )
}

export function ImagePreviewModal({ image, onClose }) {
  if (!image) return null
  return (
    <ModalShell open={Boolean(image)} onClose={onClose} title={image.title} width="max-w-4xl">
      <img src={image.src} alt={image.title} className="w-full rounded-lg border border-line bg-white" />
    </ModalShell>
  )
}
