from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from backend.llm_client import llm_client
from backend.storage import PaperStore
from backend.wiki_manager import VaultManager


def _build_paper_summary_blob(paper_data: dict[str, Any]) -> str:
    a = paper_data.get("analysis") or {}
    parts = [
        f"标题: {a.get('title_zh') or paper_data.get('title', '')} ({paper_data.get('title', '')})",
        f"专题: {a.get('recommended_topic', '')}",
        f"一句话: {a.get('one_liner', '')}",
        f"核心问题: {a.get('core_problem', '')}",
        f"方法概览: {a.get('method_overview', '')}",
        f"核心结论: {a.get('conclusion', '')}",
        f"工程启发: {a.get('engineering_takeaway', '')}",
    ]
    return "\n".join(p for p in parts if p)


async def index_paper_and_find_related(
    paper_data: dict[str, Any],
    note_stem: str,
    store: PaperStore,
) -> list[dict[str, Any]]:
    """Embed paper summary using qwen3-embedding-8b, store in SQLite, and return top related Vault papers."""
    blob = _build_paper_summary_blob(paper_data)
    emb = await llm_client.embed_text(blob)
    a = paper_data.get("analysis") or {}
    title = a.get("title_zh") or paper_data.get("title") or paper_data["paper_id"]
    topic = a.get("recommended_topic") or "LLM前沿"

    related = store.search_similar_papers(
        query_embedding=emb,
        top_k=3,
        exclude_paper_id=paper_data["paper_id"],
    )
    store.save_paper_embedding(
        paper_id=paper_data["paper_id"],
        note_stem=note_stem,
        title=title,
        topic=topic,
        summary_text=blob,
        embedding=emb,
    )
    return related


async def ask_whole_wiki(question: str, store: PaperStore, vault: VaultManager) -> dict[str, Any]:
    """Semantic RAG Q&A across the user's entire Obsidian Paper Wiki."""
    q_emb = await llm_client.embed_text(question)
    hits = store.search_similar_papers(query_embedding=q_emb, top_k=6)

    # Fallback: if no embeddings indexed yet, scan markdown notes directly
    context_blocks: list[str] = []
    sources: list[dict[str, Any]] = []

    if hits:
        for h in hits:
            context_blocks.append(
                f"=== 论文：{h['title']} ([[{h['note_stem']}]], 专题: {h['topic']}, 相似度: {h['similarity']}) ===\n"
                f"{h['summary_text']}\n"
            )
            sources.append(
                {
                    "paper_id": h["paper_id"],
                    "note_stem": h["note_stem"],
                    "title": h["title"],
                    "topic": h["topic"],
                    "similarity": h["similarity"],
                }
            )
    else:
        for note in vault.list_existing_notes()[:8]:
            md_path = vault.vault_path / note["path"]
            if md_path.exists():
                snippet = md_path.read_text(encoding="utf-8")[:1800]
                context_blocks.append(f"=== 笔记：{note['note_name']} ===\n{snippet}\n")
                sources.append({"note_stem": note["note_name"], "title": note["note_name"], "topic": ""})

    if not context_blocks:
        return {
            "answer": "你的 Obsidian Wiki 目前还没有收录论文。先在发现流里右滑精读 1~2 篇并点击「收录进 Obsidian」，之后就能跨论文综合提问啦！",
            "sources": [],
        }

    system_prompt = (
        "你是用户的个人 LLM & Agent 前沿论文知识库（Obsidian Wiki）总顾问。"
        "请严格基于下面检索到的库内论文笔记，横向对比、串联演进脉络，精准回答用户的问题。"
        "回答时用 `[[论文名]]` 引用具体来源，给出结构化对比或演进结论。"
    )
    user_prompt = f"【用户的问题】\n{question}\n\n【库内检索到的相关论文】\n" + "\n".join(context_blocks)
    answer = await llm_client.chat(
        system_prompt=system_prompt,
        user_text=user_prompt,
        temperature=0.25,
        session_id="wiki-global-qa",
    )
    return {"answer": answer, "sources": sources}


async def generate_weekly_digest(store: PaperStore, vault: VaultManager, days: int = 7) -> dict[str, Any]:
    """Synthesize papers read in the last 7 days into a structured weekly trend report in 03_Weekly/."""
    recent = store.list_recent_ingested(days=days)

    # Also include cached analyzed papers from the last 7 days if user hasn't ingested many yet
    if not recent:
        cached = vault.list_cached_papers()[:10]
        for c in cached:
            full = vault.load_analysis_cache(c["paper_id"])
            if full:
                recent.append(
                    {
                        "paper_id": c["paper_id"],
                        "note_stem": c["paper_id"],
                        "title": full.get("analysis", {}).get("title_zh") or full.get("title", c["paper_id"]),
                        "topic": full.get("analysis", {}).get("recommended_topic", ""),
                        "summary_text": _build_paper_summary_blob(full),
                        "date_read": (full.get("updated_at") or "")[:10],
                    }
                )

    if not recent:
        raise RuntimeError("最近 7 天还没有精读或收录过论文，先精读 1~2 篇后再生成周报吧！")

    iso_year, iso_week, _ = dt.date.today().isocalendar()
    week_id = f"{iso_year}-W{iso_week:02d}"

    blocks = [
        f"- **{r['title']}** (`{r['paper_id']}`, 专题: {r['topic']}, 日期: {r['date_read']})\n{r['summary_text']}\n"
        for r in recent
    ]

    system_prompt = (
        "你是一位顶级 AI 前沿研究主编。请根据读者本周精读的论文，撰写一份高信息密度的「每周前沿演进周报」（Markdown 格式）。"
        "包含以下 4 个板块：\n"
        "1. **本周核心趋势（3~4 句话看懂这周圈子在卷什么）**\n"
        "2. **分方向演进脉络与横向对比（把相关论文串成链条，点出共识与分歧）**\n"
        "3. **最值得工程落地的 2~3 个实操启发**\n"
        "4. **下周建议继续追踪的开放问题**\n"
        "用 `[[笔记名]]` 标注关联论文，避免空泛套话。"
    )
    user_prompt = f"以下是本周（{week_id}）共 {len(recent)} 篇精读论文的摘要：\n\n" + "\n".join(blocks)
    md_body = await llm_client.chat(
        system_prompt=system_prompt,
        user_text=user_prompt,
        temperature=0.3,
        session_id=f"weekly-{week_id}",
    )

    weekly_file = vault.weekly_dir / f"{week_id}.md"
    full_md = (
        f"---\nweek: \"{week_id}\"\ndate: \"{dt.date.today().isoformat()}\"\npaper_count: {len(recent)}\ntype: weekly-digest\n---\n\n"
        f"# 📅 前沿论文演进周报 · {week_id}\n\n"
        f"> 本周共沉淀 **{len(recent)}** 篇精读论文 · 返回 [[02_Wiki/_Index|全局知识地图]]\n\n"
        f"{md_body.strip()}\n"
    )
    weekly_file.write_text(full_md, encoding="utf-8")
    vault.git_snapshot(f"feat(weekly): generate weekly digest {week_id}")

    return {
        "week_id": week_id,
        "paper_count": len(recent),
        "weekly_path": str(weekly_file.relative_to(vault.vault_path)),
        "markdown": full_md,
    }
