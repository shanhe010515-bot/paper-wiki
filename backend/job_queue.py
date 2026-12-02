from __future__ import annotations

import asyncio
import datetime as dt
import re
import traceback
import uuid
from typing import Any

import httpx

from backend.analyzer import analyze_paper
from backend.config import settings
from backend.pdf_parser import (
    download_arxiv_pdf,
    extract_arxiv_id,
    fetch_arxiv_metadata,
    parse_pdf_file,
)
from backend.storage import PaperStore
from backend.wiki_manager import VaultManager


class ReadingJobQueue:
    """Bounded-concurrency async queue for non-blocking background deep paper analysis."""

    def __init__(self, vault: VaultManager, store: PaperStore, max_concurrency: int = 2) -> None:
        self.vault = vault
        self.store = store
        self._sem = asyncio.Semaphore(max_concurrency)
        self._running_paper_ids: dict[str, str] = {}  # paper_key -> job_id

    def enqueue(
        self,
        arxiv_input: str,
        pdf_url: str = "",
        title_hint: str = "",
        domain_tag: str = "",
        organization: str = "",
    ) -> dict[str, Any]:
        arxiv_id = extract_arxiv_id(arxiv_input)
        paper_key = arxiv_id or re.sub(r"[^a-zA-Z0-9._-]+", "-", arxiv_input.strip())[:50] or "paper"

        # Record user preference signal ("queued" = positive interest!)
        self.store.record_interaction(
            paper_id=paper_key,
            status="queued",
            domain_tag=domain_tag,
            organization=organization,
            title=title_hint or paper_key,
        )

        # If already cached on disk, return instant done job
        cached = self.vault.load_analysis_cache(paper_key)
        if cached:
            job_id = f"cached-{paper_key}"
            self.store.upsert_job(
                job_id=job_id,
                paper_id=paper_key,
                title=cached.get("analysis", {}).get("title_zh") or cached.get("title") or title_hint or paper_key,
                status="done",
                stage="已完成（命中缓存）",
                progress=100,
            )
            return {"job_id": job_id, "paper_id": paper_key, "status": "done", "progress": 100}

        # Deduplicate already running job for the same paper
        if paper_key in self._running_paper_ids:
            existing_id = self._running_paper_ids[paper_key]
            return {"job_id": existing_id, "paper_id": paper_key, "status": "running", "progress": 20}

        job_id = f"job-{uuid.uuid4().hex[:8]}"
        self._running_paper_ids[paper_key] = job_id
        self.store.upsert_job(
            job_id=job_id,
            paper_id=paper_key,
            title=title_hint or paper_key,
            status="queued",
            stage="排队等待解析...",
            progress=5,
        )
        asyncio.create_task(
            self._run_job(
                job_id=job_id,
                paper_key=paper_key,
                arxiv_id=arxiv_id,
                direct_url=pdf_url.strip() or (arxiv_input.strip() if arxiv_input.strip().startswith("http") and not arxiv_id else ""),
                title_hint=title_hint,
            )
        )
        return {"job_id": job_id, "paper_id": paper_key, "status": "queued", "progress": 5}

    async def _run_job(
        self,
        job_id: str,
        paper_key: str,
        arxiv_id: str | None,
        direct_url: str,
        title_hint: str,
    ) -> None:
        try:
            async with self._sem:
                self.store.upsert_job(job_id, paper_key, title_hint or paper_key, "running", "① 下载原版 PDF...", 20)
                if arxiv_id:
                    meta = await fetch_arxiv_metadata(arxiv_id)
                    dest_pdf = self.vault.pdfs_dir / f"{arxiv_id}.pdf"
                    await download_arxiv_pdf(arxiv_id, dest_pdf)
                elif direct_url:
                    meta = {"title": title_hint, "source_url": direct_url}
                    dest_pdf = self.vault.pdfs_dir / f"{paper_key}.pdf"
                    if not dest_pdf.exists() or dest_pdf.stat().st_size < 1024:
                        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                            resp = await client.get(direct_url, headers={"User-Agent": "PaperWikiMVP/1.0"})
                            resp.raise_for_status()
                            if not resp.content.startswith(b"%PDF"):
                                raise ValueError("该链接未返回直接 PDF，请手动下载后点「+ 上传 PDF」。")
                            dest_pdf.write_bytes(resp.content)
                else:
                    raise ValueError("无法识别 arXiv ID 或有效 PDF 链接")

                self.store.upsert_job(job_id, paper_key, title_hint or paper_key, "running", "② 解析 PDF 文本与核心图表页...", 45)
                parsed = parse_pdf_file(
                    pdf_path=dest_pdf,
                    vault_path=settings.vault_path,
                    paper_id=paper_key,
                    title_hint=str(meta.get("title") or title_hint or ""),
                    authors_hint=meta.get("authors") if isinstance(meta.get("authors"), list) else [],
                    published_hint=str(meta.get("published") or ""),
                    source_url=str(meta.get("source_url") or direct_url or f"https://arxiv.org/abs/{arxiv_id}"),
                )

                self.store.upsert_job(job_id, paper_key, parsed.title, "running", "③ 多模态大模型深度拆解方法与流程图...", 72)
                existing_notes = [n["note_name"] for n in self.vault.list_existing_notes()]
                analysis = await analyze_paper(
                    parsed=parsed,
                    vault_path=settings.vault_path,
                    existing_topics=self.vault.list_existing_topics(),
                    existing_notes=existing_notes,
                )

                payload: dict[str, Any] = {
                    "paper_id": parsed.paper_id,
                    "title": parsed.title,
                    "authors": parsed.authors,
                    "published": parsed.published,
                    "source_url": parsed.source_url,
                    "pdf_filename": parsed.pdf_filename,
                    "pdf_url": f"/vault-files/01_Papers/pdfs/{parsed.pdf_filename}",
                    "num_pages": parsed.num_pages,
                    "key_figure_pages": parsed.key_figure_pages,
                    "asset_rel_paths": {str(k): v for k, v in parsed.asset_rel_paths.items()},
                    "pages_text": {str(p.page_num): p.text for p in parsed.pages},
                    "analysis": analysis,
                    "ingested": False,
                    "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
                }
                self.vault.save_analysis_cache(parsed.paper_id, payload)
                final_title = analysis.get("title_zh") or parsed.title
                self.store.upsert_job(job_id, paper_key, final_title, "done", "精读就绪，点击打开", 100)
        except Exception as exc:
            traceback.print_exc()
            self.store.upsert_job(
                job_id=job_id,
                paper_id=paper_key,
                title=title_hint or paper_key,
                status="failed",
                stage="解析失败",
                progress=0,
                error=str(exc)[:240],
            )
        finally:
            self._running_paper_ids.pop(paper_key, None)
