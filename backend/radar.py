from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx

from backend.config import settings
from backend.llm_client import extract_json_object, llm_client


GITHUB_REPO_RE = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")


def _extract_github_url(text: str) -> str:
    m = GITHUB_REPO_RE.search(text or "")
    if not m:
        return ""
    slug = m.group(1).rstrip(".,);:]")
    if slug.endswith(".git"):
        slug = slug[:-4]
    return f"https://github.com/{slug}"


async def fetch_hf_daily_papers(limit: int = 25) -> list[dict[str, Any]]:
    """Fetch curated daily papers from HuggingFace Daily Papers API."""
    url = "https://huggingface.co/api/daily_papers"
    results: list[dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "PaperWikiMVP/0.1"})
            resp.raise_for_status()
            items = resp.json()
        for item in items[:limit]:
            paper = item.get("paper") or {}
            arxiv_id = str(paper.get("id") or "").strip()
            if not arxiv_id:
                continue
            thumb = str(item.get("thumbnail") or paper.get("thumbnail") or "").strip()
            raw_authors = paper.get("authors") or []
            author_names = [str(a.get("name") or "").strip() for a in raw_authors if isinstance(a, dict) and a.get("name")]
            org = (item.get("organization") or paper.get("organization") or {})
            org_name = str(org.get("fullname") or org.get("name") or "").strip() if isinstance(org, dict) else ""
            summary_str = re.sub(r"\s+", " ", str(paper.get("summary") or "").strip())[:1000]
            gh_url = str(paper.get("githubRepo") or item.get("githubRepo") or "").strip() or _extract_github_url(summary_str)
            gh_stars = int(paper.get("githubStars") or item.get("githubStars") or 0)
            results.append(
                {
                    "arxiv_id": arxiv_id,
                    "title": re.sub(r"\s+", " ", str(paper.get("title") or item.get("title") or "").strip()),
                    "summary": summary_str,
                    "published": str(paper.get("publishedAt") or item.get("publishedAt") or "")[:10],
                    "upvotes": int(paper.get("upvotes") or 0),
                    "thumbnail": thumb,
                    "authors": author_names[:5],
                    "organization": org_name,
                    "github_url": gh_url,
                    "github_stars": gh_stars,
                    "source": "HF Daily Papers",
                }
            )
    except Exception:
        pass
    return results


async def fetch_arxiv_recent_papers(max_results: int = 30, start: int = 0) -> list[dict[str, Any]]:
    """Fetch recent LLM, Agent, Frontier Labs (OpenAI/Anthropic/DeepSeek/DeepMind) & Security preprints."""
    queries = [
        # 1. Frontier LLM, Reasoning, Post-training & Big Labs
        '(cat:cs.CL OR cat:cs.AI OR cat:cs.LG) AND '
        '(ti:"DeepSeek" OR ti:"Claude" OR ti:"OpenAI" OR ti:"Gemini" OR ti:"Qwen" OR '
        'ti:"reasoning" OR ti:"reinforcement learning" OR ti:"post-training" OR ti:"long context" OR '
        'abs:"Anthropic" OR abs:"DeepSeek" OR abs:"OpenAI")',
        # 2. Agent Architecture & LLM/Agent Security
        '(cat:cs.CR OR cat:cs.AI OR cat:cs.CL) AND '
        '(ti:"agent" OR ti:"agentic" OR ti:"MCP" OR ti:"memory" OR ti:"tool use" OR '
        'ti:"prompt injection" OR ti:"jailbreak" OR ti:"poisoning" OR ti:"safety")',
    ]
    seen_ids: set[str] = set()
    results: list[dict[str, Any]] = []
    per_q = max(10, max_results // 2)

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        for query in queries:
            params = urllib.parse.urlencode(
                {
                    "search_query": query,
                    "start": start,
                    "max_results": per_q,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                }
            )
            url = f"https://export.arxiv.org/api/query?{params}"
            try:
                resp = await client.get(url, headers={"User-Agent": "PaperWikiMVP/0.1"})
                resp.raise_for_status()
                root = ET.fromstring(resp.text)
            except Exception:
                continue
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall("atom:entry", ns):
                raw_id = entry.findtext("atom:id", default="", namespaces=ns)
                m = re.search(r"(\d{4}\.\d{4,5})", raw_id)
                if not m:
                    continue
                arxiv_id = m.group(1)
                if arxiv_id in seen_ids:
                    continue
                seen_ids.add(arxiv_id)
                title = re.sub(r"\s+", " ", entry.findtext("atom:title", default="", namespaces=ns).strip())
                summary = re.sub(r"\s+", " ", entry.findtext("atom:summary", default="", namespaces=ns).strip())
                published = entry.findtext("atom:published", default="", namespaces=ns)[:10]
                author_names = [
                    a.findtext("atom:name", default="", namespaces=ns).strip()
                    for a in entry.findall("atom:author", ns)
                ]
                cats = [c.attrib.get("term", "") for c in entry.findall("atom:category", ns)]
                cat_label = "arXiv " + ("/".join(cats[:2]) if cats else "cs")
                results.append(
                    {
                        "arxiv_id": arxiv_id,
                        "title": title,
                        "summary": summary[:1000],
                        "published": published,
                        "upvotes": 0,
                        "authors": [a for a in author_names if a][:5],
                        "organization": "",
                        "github_url": _extract_github_url(summary),
                        "github_stars": 0,
                        "source": cat_label,
                    }
                )
    return results


def _merge_candidates(hf_items: list[dict[str, Any]], arxiv_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for item in hf_items:
        merged[item["arxiv_id"]] = item
    for item in arxiv_items:
        aid = item["arxiv_id"]
        if aid in merged:
            merged[aid]["source"] = f"{merged[aid]['source']} + {item['source']}"
        else:
            merged[aid] = item
    return list(merged.values())


RADAR_SYSTEM_PROMPT = """你是一位资深的 LLM、Agent 与 AI 安全方向学术雷达编辑。
你的任务是从今日抓取的候选论文列表中，严格过滤灌水文、边缘小改进和不相关论文，精选出最值得读者花时间看的 8 篇高质量论文。

筛选与均衡配比标准（非常重要，不要只挑安全！）：
1. **头部大厂与 LLM 核心前沿（约 3 篇）**：优先保留 OpenAI、Anthropic (Claude)、DeepSeek、Google DeepMind、Meta、Qwen 等头部实验室发布的技术报告/论文，以及推理增强、RL 后训练、长上下文、底层架构创新、高社区热度（HF upvotes 高）的突破工作。
2. **Agent 架构与能力（约 3 篇）**：前沿 Agent 规划、记忆系统、工具调用、Coding Agent、Computer-Use Agent、多智能体协作与评测。
3. **LLM 安全 & Agent 安全（约 2 篇）**：MCP/工具投毒、提示词注入、越狱攻防、安全对齐机理。
4. 过滤掉：纯垂直领域微调（如纯医学/纯遥感）、缺乏新意的简单套壳、与 LLM/Agent 无关的论文。
5. 严格只输出合法 JSON 对象。"""


CCF_A_PATTERNS = (
    "neurips", "neural information processing", "icml", "international conference on machine learning",
    "association for computational linguistics", "aaai", "ijcai", "cvpr", "iccv",
    "pattern analysis and machine intelligence", "tpami", "jmlr", "journal of machine learning research",
    "ieee symposium on security and privacy", "computer and communications security", "acm ccs",
    "usenix security", "network and distributed system security", "ndss",
    "information forensics and security", "tifs", "dependable and secure computing", "tdsc",
    "sigkdd", "kdd", "sigir", "the web conference", "www", "osdi", "sosp", "icse", "fse",
)

CCF_B_PATTERNS = (
    "emnlp", "empirical methods in natural language", "naacl", "coling", "eccv",
    "computational linguistics", "tacl", "colt", "uai", "aistats", "cikm", "wsdm", "icdm",
    "acsac", "esorics", "raid", "dsn", "satml", "secure and trustworthy machine learning",
)


VENUE_COMMENT_RE = re.compile(
    r"\b(NeurIPS\s*20\d{2}|ICLR\s*20\d{2}|ICML\s*20\d{2}|ACL\s*20\d{2}|EMNLP\s*20\d{2}|AAAI[\s-]*20?\d{2}|"
    r"IJCAI\s*20\d{2}|CVPR\s*20\d{2}|ICCV\s*20\d{2}|USENIX\s+Security\s*20?\d{0,2}|"
    r"(?:ACM\s+)?CCS\s*20?\d{2}|IEEE\s+S&P\s*20?\d{2}|NDSS\s*20\d{2}|KDD\s*20\d{2}|WWW\s*20\d{2})\b",
    re.IGNORECASE,
)


def _extract_venue_from_comment(comment: str) -> str:
    m = VENUE_COMMENT_RE.search(comment or "")
    return m.group(1).strip() if m else ""


def infer_ccf_rank(venue: str = "", source: str = "") -> str:
    """Accurately tag CCF-A / CCF-B / ICLR / Preprint based on publication venue."""
    v = (venue or "").lower()
    if "iclr" in v or "learning representations" in v:
        return "顶会 · ICLR"
    if any(k in v for k in CCF_A_PATTERNS) or re.search(r"\b(acl|ccs|s&p|usenix|neurips|icml|aaai|ijcai|ndss|cvpr|iccv|kdd|www)\b", v):
        if "eacl" in v or "naacl" in v:
            return "CCF-B"
        return "CCF-A"
    if any(k in v for k in CCF_B_PATTERNS):
        return "CCF-B"
    if venue and "arxiv" not in v and "hal" not in v:
        return "已发表"
    return "arXiv 预印本"


def _reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    if not inverted_index:
        return ""
    words: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        for pos in positions:
            words.append((pos, word))
    words.sort(key=lambda x: x[0])
    return " ".join(w for _, w in words)[:1000]


TOP_VENUE_KEYWORDS = (
    "neurips",
    "neural information processing",
    "iclr",
    "learning representations",
    "icml",
    "machine learning",
    "acl",
    "computational linguistics",
    "emnlp",
    "aaai",
    "usenix security",
    "ieee symposium on security and privacy",
    "computer and communications security",
    "ccs",
    "ndss",
    "network and distributed system security",
    "ieee transactions on information forensics",
    "ieee transactions on dependable",
)


async def fetch_top_venue_papers(limit: int = 25, page: int = 1) -> list[dict[str, Any]]:
    """Fetch peer-reviewed / published LLM, Agent, Big-Lab & Security papers via OpenAlex API."""
    queries = [
        "large language model reasoning reinforcement learning DeepSeek OpenAI Anthropic",
        "LLM agent planning memory tool use multi-agent benchmark",
        "LLM agent security tool poisoning prompt injection jailbreak",
    ]
    seen_ids: set[str] = set()
    results: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        for q in queries:
            params = urllib.parse.urlencode(
                {
                    "search": q,
                    "filter": "from_publication_date:2024-06-01,has_abstract:true,is_oa:true",
                    "sort": "cited_by_count:desc",
                    "page": page,
                    "per-page": 15,
                    "select": "id,title,publication_date,cited_by_count,primary_location,open_access,abstract_inverted_index,ids,authorships",
                }
            )
            url = f"https://api.openalex.org/works?{params}"
            try:
                resp = await client.get(url, headers={"User-Agent": "PaperWikiMVP/0.1 (mailto:research@local)"})
                resp.raise_for_status()
                works = resp.json().get("results") or []
            except Exception:
                continue

            for w in works:
                wid = str(w.get("id") or "")
                if not wid or wid in seen_ids:
                    continue
                loc = w.get("primary_location") or {}
                src = loc.get("source") or {}
                venue = str(src.get("display_name") or "").strip()
                venue_lower = venue.lower()

                # Check if published in a recognized top AI/Security venue (skip pure arXiv preprints here)
                if not venue or "arxiv" in venue_lower:
                    continue
                is_top = any(k in venue_lower for k in TOP_VENUE_KEYWORDS)

                oa = w.get("open_access") or {}
                pdf_url = str(loc.get("pdf_url") or oa.get("oa_url") or "").strip()
                if not pdf_url:
                    continue

                # Try to extract arXiv ID if also linked, otherwise use OpenAlex short ID
                arxiv_match = re.search(r"(\d{4}\.\d{4,5})", pdf_url)
                paper_ref_id = arxiv_match.group(1) if arxiv_match else wid.rstrip("/").split("/")[-1]

                authorships = w.get("authorships") or []
                author_names = [
                    str((au.get("author") or {}).get("display_name") or "").strip()
                    for au in authorships
                    if isinstance(au, dict)
                ]
                inst_names: list[str] = []
                for au in authorships[:3]:
                    for inst in (au.get("institutions") or []):
                        iname = str(inst.get("display_name") or "").strip()
                        if iname and iname not in inst_names:
                            inst_names.append(iname)

                seen_ids.add(wid)
                results.append(
                    {
                        "arxiv_id": paper_ref_id,
                        "pdf_url": pdf_url,
                        "title": re.sub(r"\s+", " ", str(w.get("title") or "").strip()),
                        "summary": _reconstruct_abstract(w.get("abstract_inverted_index")),
                        "published": str(w.get("publication_date") or "")[:10],
                        "upvotes": int(w.get("cited_by_count") or 0),
                        "citations": int(w.get("cited_by_count") or 0),
                        "venue": venue[:60],
                        "authors": [a for a in author_names if a][:5],
                        "organization": " / ".join(inst_names[:2]),
                        "is_top_venue": is_top,
                        "source": f"顶会/期刊 · {venue[:36]}",
                    }
                )

    # Prioritize recognized top venues & higher citations
    results.sort(key=lambda x: (not x.get("is_top_venue", False), -x.get("citations", 0)))
    return results[:limit]


async def run_daily_radar(vault_path: Path, top_k: int = 8, mode: str = "all") -> dict[str, Any]:
    """mode: 'all' (preprints + top venues) or 'venues' (authoritative peer-reviewed venues only)."""
    if mode == "venues":
        candidates = await fetch_top_venue_papers(limit=30)
    else:
        hf_items = await fetch_hf_daily_papers(limit=20)
        arxiv_items = await fetch_arxiv_recent_papers(max_results=20)
        venue_items = await fetch_top_venue_papers(limit=12)
        candidates = _merge_candidates(hf_items, arxiv_items)
        # Append authoritative venue papers (deduplicated by arxiv_id/title)
        seen = {c["arxiv_id"] for c in candidates}
        for v in venue_items:
            if v["arxiv_id"] not in seen:
                candidates.append(v)
                seen.add(v["arxiv_id"])

    if not candidates:
        raise RuntimeError("未能从 HuggingFace Daily Papers 或 arXiv 拉取到候选论文，请检查网络连接。")

    profile = settings.profile
    focus_domains = profile.get("focus_domains", ["LLM", "Agent", "LLM 安全", "Agent 安全"])
    perspective = profile.get("reader_perspective", "科研与工程两者兼顾")

    # Compact candidate list for fast LLM screening
    compact_lines: list[str] = []
    for idx, c in enumerate(candidates[:45], start=1):
        compact_lines.append(
            f"[{idx}] id={c['arxiv_id']} | source={c['source']} | upvotes={c['upvotes']} | date={c['published']}\n"
            f"Title: {c['title']}\n"
            f"Abstract: {c['summary'][:500]}\n"
        )

    user_prompt = f"""【读者关注方向】
{focus_domains}

【读者视角】
{perspective}

请从下面 {len(compact_lines)} 篇候选论文中，精选出最值得精读的 Top {top_k} 篇（按推荐优先级从高到低排序），输出严格 JSON：

{{
  "daily_trend": "用 2~3 句话概括今天这一批论文反映出的前沿趋势或热点方向",
  "papers": [
    {{
      "arxiv_id": "2505.12345",
      "title": "原英文标题",
      "title_zh": "精准中文译名",
      "domain_tag": "Agent安全 / LLM安全 / Agent架构 / LLM前沿（选最贴切的一个）",
      "quality_score": 9,
      "one_liner": "一句话讲透核心贡献（35字以内）",
      "why_read": "推荐理由：为什么这篇值得读（如新威胁模型、高热度开源、反直觉实证等，50字以内）",
      "source": "HF Daily Papers / arXiv cs.CR",
      "upvotes": 42
    }}
  ]
}}

【候选论文列表】
{"".join(compact_lines)}
"""

    today = dt.date.today().isoformat()
    raw = await llm_client.chat(
        system_prompt=RADAR_SYSTEM_PROMPT,
        user_text=user_prompt,
        temperature=0.2,
        session_id=f"radar-{today}",
    )
    filtered = extract_json_object(raw)

    # Enrich with exact upvotes/source/pdf_url/venue from candidates
    cand_map = {c["arxiv_id"]: c for c in candidates}
    papers = filtered.get("papers") or []
    for p in papers:
        c = cand_map.get(str(p.get("arxiv_id", "")))
        if c:
            p.setdefault("upvotes", c.get("upvotes", 0))
            p.setdefault("source", c.get("source", ""))
            p["published"] = c.get("published", "")
            if c.get("pdf_url"):
                p["pdf_url"] = c["pdf_url"]
            if c.get("venue"):
                p["venue"] = c["venue"]
            if c.get("citations"):
                p["citations"] = c["citations"]
            p["ccf_rank"] = infer_ccf_rank(c.get("venue", ""), c.get("source", ""))
        else:
            p["ccf_rank"] = infer_ccf_rank(p.get("venue", ""), p.get("source", ""))

    payload = {
        "date": today,
        "mode": mode,
        "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
        "total_candidates": len(candidates),
        "daily_trend": filtered.get("daily_trend", ""),
        "papers": papers,
    }

    # Save cache JSON
    cache_dir = vault_path / ".paper_wiki_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / f"radar_{today}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Archive to Obsidian 00_Inbox/YYYY-MM-DD.md (never pollutes 02_Wiki/)
    inbox_path = _write_inbox_markdown(vault_path, payload)
    payload["inbox_path"] = str(inbox_path.relative_to(vault_path))
    return payload


def _write_inbox_markdown(vault_path: Path, payload: dict[str, Any]) -> Path:
    inbox_dir = vault_path / "00_Inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    inbox_file = inbox_dir / f"{payload['date']}.md"

    lines = [
        "---",
        f'date: "{payload["date"]}"',
        "type: daily-radar",
        f'candidates_scanned: {payload["total_candidates"]}',
        "---",
        "",
        f"# 📡 每日论文雷达 · {payload['date']}",
        "",
        f"> **今日趋势速览**：{payload.get('daily_trend', '')}",
        f"> 从 {payload['total_candidates']} 篇候选论文（arXiv + HF Daily Papers）中精选出 {len(payload.get('papers', []))} 篇。",
        "",
    ]

    for idx, p in enumerate(payload.get("papers") or [], start=1):
        aid = p.get("arxiv_id", "")
        up = f" · 🔥 {p['upvotes']} upvotes" if p.get("upvotes") else ""
        lines.extend(
            [
                f"## {idx}. {p.get('title_zh') or p.get('title')}",
                f"- **原题**：{p.get('title', '')} (`{aid}` · [{aid}](https://arxiv.org/abs/{aid}))",
                f"- **方向**：`{p.get('domain_tag', 'LLM')}` · **推荐度**：⭐ {p.get('quality_score', '-')}/10 · **来源**：{p.get('source', '')}{up}",
                f"- **一句话核心**：{p.get('one_liner', '')}",
                f"- **推荐理由**：{p.get('why_read', '')}",
                "",
            ]
        )

    inbox_file.write_text("\n".join(lines), encoding="utf-8")
    return inbox_file


def load_latest_radar(vault_path: Path) -> dict[str, Any] | None:
    cache_dir = vault_path / ".paper_wiki_cache"
    if not cache_dir.exists():
        return None
    files = sorted(cache_dir.glob("radar_*.json"), reverse=True)
    if not files:
        return None
    try:
        return json.loads(files[0].read_text(encoding="utf-8"))
    except Exception:
        return None


FEED_BATCH_SYSTEM_PROMPT = """你是一位眼光毒辣的前沿 AI 论文速读编辑。请把输入的论文列表提炼为「信息饱满、8秒看出亮点」的发现流卡片。
要求每篇输出以下字段（用中文，专业术语保留英文）：
1. title_zh：精准中文标题
2. domain_tag：大厂前沿 / LLM核心 / Agent架构 / Agent安全 / LLM安全 五选一
3. highlight：✨ 最大出彩点/核心突破（一句话一针见血指出它比传统方法牛在哪、最巧的设计是什么，45~65字）
4. problem：核心痛点与问题（2句话讲清现有方法卡在哪里、为什么是真问题，65~95字）
5. method：核心方法拆解（2~3句话讲清关键模块、架构或算法机制，含具体方法名与核心步骤，85~120字）
6. conclusion：关键实验与结论（2句话给出具体提升效果、基准表现或核心实证发现，65~95字）
7. worth_reading：一句话速判建议（直白指出适合哪类读者/工程或科研复用价值，40~55字）
8. keywords：3~4个简洁技术关键词数组（如 ["Multi-Agent", "Memory", "MCP"]）

严格只输出合法 JSON 对象：{"items": [{"arxiv_id": "...", "title_zh": "...", "domain_tag": "...", "highlight": "...", "problem": "...", "method": "...", "conclusion": "...", "worth_reading": "...", "keywords": ["..."]}]}。"""


async def _summarize_feed_batch(batch: list[dict[str, Any]], batch_idx: int) -> list[dict[str, Any]]:
    lines = []
    for c in batch:
        lines.append(f"id={c['arxiv_id']} | title={c['title']}\nabstract={c['summary'][:600]}\n")
    today = dt.date.today().isoformat()
    # Use the ultra-fast non-reasoning FEED_MODEL (e.g. qwen3.8-flash) for 3-5s discovery cards!
    raw = await llm_client.chat(
        system_prompt=FEED_BATCH_SYSTEM_PROMPT,
        user_text="请为以下论文生成高信息密度发现流卡片：\n\n" + "\n".join(lines),
        temperature=0.2,
        session_id=f"feed-{today}-b{batch_idx}",
        model_override=settings.feed_model,
    )
    parsed = extract_json_object(raw)
    return parsed.get("items") or []


_THUMB_TASKS: dict[str, asyncio.Task[Path | None]] = {}
_THUMB_FAILED: dict[str, float] = {}
_THUMB_FAIL_TTL_SEC = 600.0
_THUMB_SEM: asyncio.Semaphore | None = None


def _get_thumb_sem() -> asyncio.Semaphore:
    global _THUMB_SEM
    if _THUMB_SEM is None:
        _THUMB_SEM = asyncio.Semaphore(3)
    return _THUMB_SEM


def _render_pdf_page1_sync(pdf_bytes: bytes, dest_jpg: Path) -> Path | None:
    """CPU-bound PyMuPDF Page-1 rendering + disk write, safe to run in worker thread."""
    import fitz

    doc = None
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        if len(doc) > 0:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(1.35, 1.35), alpha=False)
            pix.save(str(dest_jpg), jpg_quality=85)
            return dest_jpg
    except Exception:
        return None
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass
    return None


def _read_bytes_if_valid_sync(path: Path, min_size: int = 1024) -> bytes | None:
    try:
        if path.exists() and path.stat().st_size > min_size:
            return path.read_bytes()
    except Exception:
        pass
    return None


def _write_bytes_sync(path: Path, data: bytes) -> None:
    path.write_bytes(data)


async def _fetch_and_render_thumbnail(
    safe_id: str,
    arxiv_id: str,
    vault_path: Path,
    pdf_url: str,
    cached_jpg: Path,
    cached_png: Path,
) -> Path | None:
    is_arxiv = bool(re.match(r"^\d{4}\.\d{4,5}(?:v\d+)?$", arxiv_id.strip()))
    base_id = arxiv_id.split("v")[0] if is_arxiv else arxiv_id.strip()

    # Non-arXiv external PDFs (e.g. OpenAlex W4362515116) fail fast (6s read) so they never starve the semaphore
    timeout = (
        httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
        if is_arxiv
        else httpx.Timeout(connect=3.5, read=6.0, write=5.0, pool=3.5)
    )

    sem = _get_thumb_sem()
    async with sem:
        existing_pdf = vault_path / "01_Papers" / "pdfs" / f"{safe_id}.pdf"
        pdf_bytes = await asyncio.to_thread(_read_bytes_if_valid_sync, existing_pdf, 1024)

        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            if not pdf_bytes:
                dl_url = pdf_url or (f"https://arxiv.org/pdf/{base_id}.pdf" if is_arxiv else "")
                if dl_url:
                    try:
                        pdf_r = await client.get(dl_url, headers={"User-Agent": "PaperWikiMVP/1.0"})
                        if pdf_r.status_code == 200 and pdf_r.content.startswith(b"%PDF"):
                            pdf_bytes = pdf_r.content
                    except Exception:
                        pass

            if pdf_bytes:
                rendered = await asyncio.to_thread(_render_pdf_page1_sync, pdf_bytes, cached_jpg)
                if rendered:
                    return rendered

            # Fallback: HuggingFace paper Page-1 thumbnail CDN (arXiv only)
            if is_arxiv:
                try:
                    hf_r = await client.get(
                        f"https://cdn-thumbnails.huggingface.co/social-thumbnails/papers/{base_id}.png",
                        headers={"User-Agent": "PaperWikiMVP/1.0"},
                    )
                    if hf_r.status_code == 200 and len(hf_r.content) > 5000:
                        await asyncio.to_thread(_write_bytes_sync, cached_png, hf_r.content)
                        return cached_png
                except Exception:
                    pass

    _THUMB_FAILED[safe_id] = time.monotonic()
    return None


async def resolve_paper_thumbnail(arxiv_id: str, vault_path: Path, pdf_url: str = "") -> Path | None:
    """Render crisp full Page 1 of the paper PDF as compact JPEG (~100KB), cached locally on disk."""
    safe_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", arxiv_id.strip())
    if not safe_id:
        return None
    thumb_dir = vault_path / ".paper_wiki_cache" / "thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    cached_jpg = thumb_dir / f"{safe_id}.jpg"
    cached_png = thumb_dir / f"{safe_id}.png"
    if cached_jpg.exists() and cached_jpg.stat().st_size > 2048:
        return cached_jpg
    if cached_png.exists() and cached_png.stat().st_size > 2048:
        return cached_png

    # Fast-fail negative cache for unreachable external PDFs
    failed_at = _THUMB_FAILED.get(safe_id)
    if failed_at is not None and (time.monotonic() - failed_at) < _THUMB_FAIL_TTL_SEC:
        return None

    # Deduplicate concurrent requests for the same paper_id
    task = _THUMB_TASKS.get(safe_id)
    if task is None or task.done():
        task = asyncio.create_task(
            _fetch_and_render_thumbnail(safe_id, arxiv_id, vault_path, pdf_url, cached_jpg, cached_png)
        )
        _THUMB_TASKS[safe_id] = task
        task.add_done_callback(lambda _t, sid=safe_id: _THUMB_TASKS.pop(sid, None))

    try:
        return await asyncio.shield(task)
    except Exception:
        return None


async def prewarm_thumbnails(papers: list[dict[str, Any]], vault_path: Path, count: int = 6) -> None:
    """Bounded concurrent background pre-renderer for feed Page-1 thumbnails (zero LLM cost)."""
    tasks: list[asyncio.Task[Any]] = []
    for p in (papers or [])[:count]:
        aid = (p.get("arxiv_id") or "").strip()
        if not aid:
            continue
        tasks.append(asyncio.create_task(resolve_paper_thumbnail(aid, vault_path, pdf_url=p.get("pdf_url", ""))))
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


# In-memory background prefetch buffer so /api/feed/more responds in <50ms!
_PREFETCH_BUFFER: list[dict[str, Any]] = []
_PREFETCH_NEXT_PAGE: int = 1
_PREFETCH_SEEN: set[str] = set()
_PREFETCH_TASK: Any = None


async def _fill_prefetch_buffer(target_size: int = 16) -> None:
    global _PREFETCH_NEXT_PAGE
    while len(_PREFETCH_BUFFER) < target_size:
        try:
            batch = await fetch_feed_page(page=_PREFETCH_NEXT_PAGE, exclude_ids=_PREFETCH_SEEN)
            _PREFETCH_NEXT_PAGE += 1
            if not batch:
                break
            for card in batch:
                aid = card.get("arxiv_id")
                if aid and aid not in _PREFETCH_SEEN:
                    _PREFETCH_SEEN.add(aid)
                    _PREFETCH_BUFFER.append(card)
        except Exception:
            break


def trigger_background_prefetch(seen_ids: set[str] | None = None) -> None:
    import asyncio

    global _PREFETCH_TASK
    if seen_ids:
        _PREFETCH_SEEN.update(seen_ids)
    if _PREFETCH_TASK is None or _PREFETCH_TASK.done():
        _PREFETCH_TASK = asyncio.create_task(_fill_prefetch_buffer(target_size=16))


async def pop_prefetched_feed_papers(page: int, exclude_ids: set[str]) -> list[dict[str, Any]]:
    """Instant pop from pre-warmed buffer; immediately kicks off background refill."""
    _PREFETCH_SEEN.update(exclude_ids)
    out: list[dict[str, Any]] = []
    remaining: list[dict[str, Any]] = []
    for card in _PREFETCH_BUFFER:
        if len(out) < 8 and card.get("arxiv_id") not in exclude_ids:
            out.append(card)
        elif card.get("arxiv_id") not in exclude_ids:
            remaining.append(card)
    _PREFETCH_BUFFER[:] = remaining

    if out:
        return out

    fresh = await fetch_feed_page(page=max(page, _PREFETCH_NEXT_PAGE), exclude_ids=_PREFETCH_SEEN)
    for c in fresh:
        if c.get("arxiv_id"):
            _PREFETCH_SEEN.add(c["arxiv_id"])
    return fresh


SINGLE_CARD_PROMPT = """你是前沿 AI 论文速读编辑。请把这篇论文提炼为高留存、3 秒抓重点的中文微精读卡片，严格只输出合法 JSON：
{"title_zh":"精准中文标题","domain_tag":"大厂前沿/LLM核心/Agent架构/Agent安全/LLM安全五选一","paper_kind":"新方法/工程系统/理论证明/安全攻防/实证评测五选一","highlight":"一句最硬核的突破总结，用 **...** 标出1个最关键亮点（35~52字）","key_points":["4~10字核心指标或卖点1","4~10字核心指标或卖点2","4~10字核心指标或卖点3"],"example":"用1~2句具象场景讲清输入→怎么处理→输出变成什么（35~55字，不要以'举个栗子'开头）","before_after":"旧做法：12~20字 → 本文：15~25字","background":"**4~7字背景定位**：用1句讲清这篇论文所处的技术/行业大背景与现状（30~50字）","problem":"**4~7字痛点钩子**：用1~2句点破瓶颈（40~65字）","method":"**4~7字核心招数**：用1~2句讲清怎么做（50~75字）","method_steps":["第1步：12~18字核心动作","第2步：12~18字核心动作","第3步：12~18字核心动作"],"conclusion":"**4~7字核心收益**：用1~2句给出量化结果或理论边界（40~65字）","takeaway":"可带走的启发：哪怕不复现也能借用到自己项目的1个巧思（25~42字）","sharp_take":"硬核锐评：直白指出是真创新还是增量改进、最大短板在哪（25~45字）","worth_reading":"**适合谁/速判**：一句直白判断（22~38字）","keywords":["核心术语1","核心术语2","核心术语3"]}"""


_CARD_CACHE: dict[str, dict[str, Any]] = {}


def _card_cache_path(vault_path: Path, arxiv_id: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "-", arxiv_id.strip())
    d = vault_path / ".paper_wiki_cache" / "cards"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{safe}.json"


def _load_card_cache(vault_path: Path, arxiv_id: str) -> dict[str, Any]:
    mem = _CARD_CACHE.get(arxiv_id)
    if mem is not None:
        return mem
    cpath = _card_cache_path(vault_path, arxiv_id)
    if cpath.exists():
        try:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                _CARD_CACHE[arxiv_id] = data
                return data
        except Exception:
            pass
    return {}


def _make_instant_card(src: dict[str, Any], vault_path: Path) -> dict[str, Any]:
    """Build a feed card instantly (<1ms), reusing memory/disk-cached Chinese enrichment if already generated."""
    aid = src["arxiv_id"]
    cached_en = _load_card_cache(vault_path, aid)

    enriched = bool(cached_en.get("highlight") and cached_en.get("method") and cached_en.get("example"))
    return {
        "arxiv_id": aid,
        "title": src.get("title", ""),
        "title_zh": cached_en.get("title_zh") or src.get("title", ""),
        "domain_tag": cached_en.get("domain_tag") or ("Agent架构" if "agent" in (src.get("title") or "").lower() else "LLM前沿"),
        "paper_kind": cached_en.get("paper_kind") or "",
        "ccf_rank": infer_ccf_rank(src.get("venue", ""), src.get("source", "")),
        "highlight": cached_en.get("highlight") or "",
        "key_points": cached_en.get("key_points") or [],
        "example": cached_en.get("example") or "",
        "before_after": cached_en.get("before_after") or "",
        "problem": cached_en.get("problem") or src.get("summary", "")[:320],
        "method": cached_en.get("method") or "",
        "method_steps": cached_en.get("method_steps") or [],
        "conclusion": cached_en.get("conclusion") or "",
        "takeaway": cached_en.get("takeaway") or "",
        "sharp_take": cached_en.get("sharp_take") or "",
        "worth_reading": cached_en.get("worth_reading") or "",
        "keywords": cached_en.get("keywords") or [],
        "raw_abstract": src.get("summary", "")[:800],
        "enriched": enriched,
        "thumbnail": src.get("thumbnail", ""),
        "pdf_url": src.get("pdf_url", ""),
        "venue": src.get("venue", ""),
        "source": src.get("source", ""),
        "upvotes": src.get("upvotes", 0),
        "citations": src.get("citations", 0),
        "authors": src.get("authors") or [],
        "organization": src.get("organization") or "",
        "github_url": src.get("github_url") or "",
        "github_stars": int(src.get("github_stars") or 0),
        "published": src.get("published", ""),
    }


async def enrich_single_feed_card(
    vault_path: Path,
    arxiv_id: str,
    title: str,
    abstract: str,
) -> dict[str, Any]:
    """Ultra-fast (~4-5s) single-paper Chinese enrichment with in-memory + permanent disk cache."""
    cached = _CARD_CACHE.get(arxiv_id)
    if cached is None:
        cached = await asyncio.to_thread(_load_card_cache, vault_path, arxiv_id)
    if cached and cached.get("highlight") and cached.get("method") and cached.get("example") and cached.get("background"):
        return {**cached, "arxiv_id": arxiv_id, "enriched": True}

    raw = await llm_client.chat(
        system_prompt=SINGLE_CARD_PROMPT,
        user_text=f"标题：{title}\n摘要：{abstract[:900]}",
        temperature=0.2,
        session_id=f"card-{arxiv_id}",
        model_override=settings.feed_model,
        reasoning_effort="low",
    )
    parsed = extract_json_object(raw)
    result = {
        "arxiv_id": arxiv_id,
        "title_zh": parsed.get("title_zh") or title,
        "domain_tag": parsed.get("domain_tag") or "LLM前沿",
        "paper_kind": parsed.get("paper_kind") or "",
        "highlight": parsed.get("highlight") or "",
        "key_points": parsed.get("key_points") or [],
        "example": parsed.get("example") or "",
        "before_after": parsed.get("before_after") or "",
        "background": parsed.get("background") or "",
        "problem": parsed.get("problem") or abstract[:260],
        "method": parsed.get("method") or "",
        "method_steps": parsed.get("method_steps") or [],
        "conclusion": parsed.get("conclusion") or "",
        "takeaway": parsed.get("takeaway") or "",
        "sharp_take": parsed.get("sharp_take") or "",
        "worth_reading": parsed.get("worth_reading") or "",
        "keywords": parsed.get("keywords") or [],
        "enriched": True,
    }
    _CARD_CACHE[arxiv_id] = result
    cpath = _card_cache_path(vault_path, arxiv_id)
    await asyncio.to_thread(cpath.write_text, json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    return result


async def build_paper_feed(
    vault_path: Path,
    exclude_ids: set[str] | None = None,
    domain_weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Instant (~2-3s) feed loader: returns 24 cards immediately; frontend enriches visible cards on demand in ~4s!"""
    import asyncio

    excluded = exclude_ids or set()
    weights = domain_weights or {}

    hf_items, arxiv_items, venue_items = await asyncio.gather(
        fetch_hf_daily_papers(limit=25),
        fetch_arxiv_recent_papers(max_results=24),
        fetch_top_venue_papers(limit=15),
    )
    merged = _merge_candidates(hf_items, arxiv_items)
    seen = {c["arxiv_id"] for c in merged}
    for v in venue_items:
        if v["arxiv_id"] not in seen:
            merged.append(v)
            seen.add(v["arxiv_id"])

    fresh = [c for c in merged if c["arxiv_id"] not in excluded]
    if len(fresh) >= 8:
        merged = fresh

    if not merged:
        raise RuntimeError("未能拉取到论文流，请检查网络连接。")

    cards = [_make_instant_card(src, vault_path) for src in merged[:24]]

    if weights:
        cards.sort(
            key=lambda c: (
                weights.get(c.get("domain_tag", ""), 0.0)
                + (1.5 if c.get("ccf_rank") in ("CCF-A", "顶会 · ICLR") else 0.0)
                + min(float(c.get("upvotes") or 0) / 50.0, 2.0)
            ),
            reverse=True,
        )

    today = dt.date.today().isoformat()
    payload = {
        "date": today,
        "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
        "count": len(cards),
        "papers": cards,
    }
    if cards:
        cache_dir = vault_path / ".paper_wiki_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        feed_file = cache_dir / f"feed_{today}.json"
        await asyncio.to_thread(feed_file.write_text, json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
        _update_latest_feed_cache(feed_file, payload)
    return payload


async def fetch_feed_page(
    vault_path: Path,
    page: int = 1,
    exclude_ids: set[str] | None = None,
    channel: str = "all",
) -> list[dict[str, Any]]:
    """Channel-aware instant (~2-3s) infinite-scroll page loader."""
    import asyncio

    excluded = exclude_ids or set()
    pool: list[dict[str, Any]] = []
    seen = set(excluded)

    async def _arxiv_query(q: str, start: int, max_res: int = 14) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        try:
            params = urllib.parse.urlencode(
                {
                    "search_query": q,
                    "start": start,
                    "max_results": max_res,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                }
            )
            async with httpx.AsyncClient(timeout=18.0, follow_redirects=True) as client:
                resp = await client.get(
                    f"https://export.arxiv.org/api/query?{params}",
                    headers={"User-Agent": "PaperWikiMVP/1.0"},
                )
                resp.raise_for_status()
            root = ET.fromstring(resp.text)
            ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
            for entry in root.findall("atom:entry", ns):
                m = re.search(r"(\d{4}\.\d{4,5})", entry.findtext("atom:id", default="", namespaces=ns))
                if not m:
                    continue
                aid = m.group(1)
                summary = re.sub(r"\s+", " ", entry.findtext("atom:summary", default="", namespaces=ns).strip())
                comment = re.sub(r"\s+", " ", entry.findtext("arxiv:comment", default="", namespaces=ns).strip())
                venue = _extract_venue_from_comment(comment)
                authors = [a.findtext("atom:name", default="", namespaces=ns).strip() for a in entry.findall("atom:author", ns)]
                cats = [c.attrib.get("term", "") for c in entry.findall("atom:category", ns)]
                out.append(
                    {
                        "arxiv_id": aid,
                        "title": re.sub(r"\s+", " ", entry.findtext("atom:title", default="", namespaces=ns).strip()),
                        "summary": summary[:1000],
                        "published": entry.findtext("atom:published", default="", namespaces=ns)[:10],
                        "upvotes": 0,
                        "venue": venue,
                        "authors": [a for a in authors if a][:5],
                        "organization": "",
                        "github_url": _extract_github_url(summary + " " + comment),
                        "github_stars": 0,
                        "source": f"顶会 · {venue}" if venue else ("arXiv " + ("/".join(cats[:2]) if cats else "cs")),
                    }
                )
        except Exception:
            pass
        return out

    raw_items: list[dict[str, Any]] = []
    if channel == "top":
        # Dedicated Authoritative CCF-A / CCF-B / ICLR channel via arXiv accepted-venue comment search (zero IP rate-limit!)
        q_top = (
            '(cat:cs.CL OR cat:cs.AI OR cat:cs.CR OR cat:cs.LG) AND '
            '(co:NeurIPS OR co:ICLR OR co:ICML OR co:ACL OR co:EMNLP OR co:AAAI OR '
            'co:CCS OR co:USENIX OR co:NDSS OR co:"IEEE S&P")'
        )
        oa_items, ax_top = await asyncio.gather(
            fetch_top_venue_papers(limit=8, page=max(1, page)),
            _arxiv_query(q_top, start=max(0, (page - 1) * 14), max_res=16),
        )
        raw_items = [*oa_items, *ax_top]
    elif channel == "security":
        q_sec = '(cat:cs.CR OR cat:cs.AI OR cat:cs.CL) AND (ti:"LLM" OR ti:"language model" OR ti:"agent" OR ti:"jailbreak" OR ti:"prompt injection" OR ti:"backdoor" OR ti:"poisoning" OR ti:"red team" OR ti:"alignment") AND (ti:"security" OR ti:"safety" OR ti:"attack" OR ti:"defense" OR ti:"jailbreak" OR ti:"injection" OR ti:"poisoning" OR ti:"backdoor" OR ti:"red team")'
        raw_items = await _arxiv_query(q_sec, start=max(0, (page - 1) * 14), max_res=16)
    elif channel == "agent":
        q_ag = '(cat:cs.AI OR cat:cs.CL) AND (ti:"agent" OR ti:"agentic" OR ti:"multi-agent" OR ti:"MCP" OR ti:"tool use" OR ti:"memory" OR ti:"coding agent")'
        raw_items = await _arxiv_query(q_ag, start=max(0, (page - 1) * 14), max_res=16)
    elif channel == "llm":
        q_llm = '(cat:cs.CL OR cat:cs.LG OR cat:cs.AI) AND (ti:"DeepSeek" OR ti:"Claude" OR ti:"OpenAI" OR ti:"Gemini" OR ti:"Qwen" OR ti:"reasoning" OR ti:"reinforcement learning" OR ti:"post-training" OR ti:"long context")'
        raw_items = await _arxiv_query(q_llm, start=max(0, (page - 1) * 14), max_res=16)
    elif channel == "code":
        q_code = '(cat:cs.CL OR cat:cs.AI OR cat:cs.LG OR cat:cs.CR) AND abs:"github.com"'
        hf_all, ax_code = await asyncio.gather(
            fetch_hf_daily_papers(limit=35) if page <= 1 else asyncio.sleep(0, result=[]),
            _arxiv_query(q_code, start=max(0, (page - 1) * 14), max_res=16),
        )
        raw_items = [x for x in (hf_all or []) if x.get("github_url")] + [x for x in ax_code if x.get("github_url")]
    else:
        arxiv_start = max(0, page * 12)
        arxiv_items, venue_items = await asyncio.gather(
            fetch_arxiv_recent_papers(max_results=14, start=arxiv_start),
            fetch_top_venue_papers(limit=10, page=page + 1),
        )
        raw_items = [*venue_items, *arxiv_items]
        if len(raw_items) < 8:
            raw_items.extend(await _arxiv_query("cat:cs.CL OR cat:cs.AI OR cat:cs.LG OR cat:cs.CR", start=page * 14, max_res=14))

    for item in raw_items:
        aid = item.get("arxiv_id")
        if aid and aid not in seen:
            pool.append(item)
            seen.add(aid)

    return [_make_instant_card(src, vault_path) for src in pool[:12]]


_LATEST_FEED_CACHE: tuple[str, float, dict[str, Any]] | None = None


def _update_latest_feed_cache(feed_file: Path, payload: dict[str, Any]) -> None:
    global _LATEST_FEED_CACHE
    try:
        mtime = feed_file.stat().st_mtime
    except Exception:
        mtime = time.time()
    _LATEST_FEED_CACHE = (str(feed_file), mtime, payload)


def load_latest_feed(vault_path: Path) -> dict[str, Any] | None:
    global _LATEST_FEED_CACHE
    cache_dir = vault_path / ".paper_wiki_cache"
    if not cache_dir.exists():
        return None
    files = sorted(cache_dir.glob("feed_*.json"), reverse=True)
    if not files:
        return None
    latest = files[0]
    try:
        mtime = latest.stat().st_mtime
        if _LATEST_FEED_CACHE and _LATEST_FEED_CACHE[0] == str(latest) and _LATEST_FEED_CACHE[1] == mtime:
            return _LATEST_FEED_CACHE[2]
        data = json.loads(latest.read_text(encoding="utf-8"))
        _LATEST_FEED_CACHE = (str(latest), mtime, data)
        return data
    except Exception:
        return None


async def search_arxiv_papers(query: str, max_results: int = 10) -> list[dict[str, Any]]:
    """Live keyword search across all of arXiv (titles, abstracts, authors, or arXiv ID)."""
    q = query.strip()
    if not q:
        return []
    params = {
        "search_query": f"all:{q}",
        "start": 0,
        "max_results": max_results,
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    try:
        async with httpx.AsyncClient(timeout=18.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://export.arxiv.org/api/query",
                params=params,
                headers={"User-Agent": "PaperWikiMVP/1.0"},
            )
            resp.raise_for_status()
            xml_text = resp.text
    except Exception:
        return []

    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "arxiv": "http://arxiv.org/schemas/atom",
    }
    root = ET.fromstring(xml_text)
    results: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        id_url = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
        arxiv_id = id_url.rsplit("/", 1)[-1].split("v")[0]
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", default="", namespaces=ns) or "").strip())
        summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip())
        published = (entry.findtext("atom:published", default="", namespaces=ns) or "")[:10]
        comment = re.sub(r"\s+", " ", (entry.findtext("arxiv:comment", default="", namespaces=ns) or "").strip())
        venue = _extract_venue_from_comment(comment)
        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
        ][:5]
        if not arxiv_id or not title:
            continue
        results.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "authors": authors,
                "summary": summary[:320],
                "published": published,
                "venue": venue or (comment[:50] if comment else ""),
                "ccf_rank": infer_ccf_rank(venue or comment, "arXiv"),
                "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
            }
        )
    return results
