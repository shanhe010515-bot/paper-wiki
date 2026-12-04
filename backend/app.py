from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import io
import json
import re
import time
import traceback
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.analyzer import (
    analyze_paper,
    ask_paper_question,
    compare_papers,
    deep_dive_step,
    explain_pdf_selection,
    generate_concept_card,
)
from backend.audio_tts import generate_paper_audio
from backend.config import PROJECT_ROOT, settings
from backend.job_queue import ReadingJobQueue
from backend.pdf_parser import (
    download_arxiv_pdf,
    extract_arxiv_id,
    fetch_arxiv_metadata,
    parse_pdf_file,
)
from backend.radar import (
    build_paper_feed,
    enrich_single_feed_card,
    fetch_feed_page,
    load_latest_feed,
    load_latest_radar,
    prewarm_thumbnails,
    resolve_paper_thumbnail,
    run_daily_radar,
    search_arxiv_papers,
)
from backend.storage import PaperStore
from backend.wiki_intel import ask_whole_wiki, generate_weekly_digest, index_paper_and_find_related
from backend.wiki_manager import VaultManager

app = FastAPI(title="Paper Wiki", version="1.0.0")
app.add_middleware(GZipMiddleware, minimum_size=500)
vault = VaultManager(settings.vault_path)
store = PaperStore(settings.vault_path)
job_queue = ReadingJobQueue(vault=vault, store=store, max_concurrency=2)


def _auth_cookie_value() -> str:
    if not settings.access_token:
        return ""
    return hashlib.sha256(f"pw-v1:{settings.access_token}".encode("utf-8")).hexdigest()


@app.middleware("http")
async def optional_auth_middleware(request: Request, call_next: Any) -> Response:
    """Optional PIN/token protection for LAN or remote Tailscale access."""
    if not settings.access_token:
        return await call_next(request)
    path = request.url.path
    public_paths = {"/", "/healthz", "/manifest.json", "/sw.js", "/icon.svg", "/icon.jpg", "/api/auth/login", "/api/auth/status"}
    if path in public_paths:
        return await call_next(request)
    cookie_val = request.cookies.get("pw_auth", "")
    header_val = request.headers.get("X-Access-Token", "")
    if cookie_val == _auth_cookie_value() or header_val == settings.access_token:
        return await call_next(request)
    return JSONResponse(status_code=401, content={"detail": "需要访问口令才能访问，请先解锁。"})


# Expose vault PDFs & rendered figure images
app.mount("/vault-files", StaticFiles(directory=str(settings.vault_path)), name="vault-files")


class AnalyzeArxivRequest(BaseModel):
    arxiv_input: str
    pdf_url: str = ""
    title_hint: str = ""
    force_reanalyze: bool = False


class AskRequest(BaseModel):
    paper_id: str
    question: str
    selected_text: str = ""
    current_page: int | None = None


class IngestRequest(BaseModel):
    paper_id: str
    qa_highlights: list[dict[str, str]] = []


class ConceptRequest(BaseModel):
    concept_name: str
    paper_title: str = ""


class DeepDiveRequest(BaseModel):
    paper_id: str
    step_title: str
    step_page: int | None = None
    step_summary: str = ""


class FeedMoreRequest(BaseModel):
    page: int = 1
    channel: str = "all"
    exclude_ids: list[str] = []


class FeedInteractRequest(BaseModel):
    paper_id: str
    action: str  # seen | skip | like
    domain_tag: str = ""
    organization: str = ""
    title: str = ""


class EnqueueJobRequest(BaseModel):
    arxiv_input: str
    pdf_url: str = ""
    title_hint: str = ""
    domain_tag: str = ""
    organization: str = ""


class SavePaperRequest(BaseModel):
    paper_id: str
    title: str = ""
    title_zh: str = ""
    domain_tag: str = ""
    ccf_rank: str = ""
    organization: str = ""
    authors: list[str] = []
    highlight: str = ""
    pdf_url: str = ""


class WikiAskRequest(BaseModel):
    question: str


class LoginRequest(BaseModel):
    token: str


_REACT_DIST = PROJECT_ROOT / "frontend-web" / "dist"
if (_REACT_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(_REACT_DIST / "assets")), name="react-assets")
if (PROJECT_ROOT / "frontend" / "vendor").exists():
    app.mount("/vendor", StaticFiles(directory=str(PROJECT_ROOT / "frontend" / "vendor")), name="vendor-assets")


@app.get("/", response_class=HTMLResponse)
async def serve_frontend() -> HTMLResponse:
    dist_index = _REACT_DIST / "index.html"
    if dist_index.exists():
        return HTMLResponse(dist_index.read_text(encoding="utf-8"))
    index_html = PROJECT_ROOT / "frontend" / "index.html"
    return HTMLResponse(index_html.read_text(encoding="utf-8"))


@app.get("/manifest.json")
async def serve_manifest() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "sw.js", media_type="application/javascript")


@app.get("/icon.svg")
async def serve_icon() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "icon.svg", media_type="image/svg+xml")


@app.get("/icon.jpg")
async def serve_icon_jpg() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "icon.jpg", media_type="image/jpeg")


@app.get("/icon-192.png")
async def serve_icon_192() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "icon-192.png", media_type="image/png")


@app.get("/icon-512.png")
async def serve_icon_512() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "icon-512.png", media_type="image/png")


@app.get("/ink_bg.jpg")
async def serve_ink_bg() -> FileResponse:
    return FileResponse(
        PROJECT_ROOT / "frontend" / "ink_bg.jpg",
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": "1.0.0",
        "deep_model": settings.openai_model,
        "feed_model": settings.feed_model,
        "embedding_model": settings.embedding_model,
        "auth_enabled": bool(settings.access_token),
    }


@app.get("/api/auth/status")
async def auth_status(request: Request) -> dict[str, bool]:
    if not settings.access_token:
        return {"auth_required": False, "authenticated": True}
    ok = request.cookies.get("pw_auth", "") == _auth_cookie_value()
    return {"auth_required": True, "authenticated": ok}


@app.post("/api/auth/login")
async def auth_login(req: LoginRequest, response: Response) -> dict[str, bool]:
    if not settings.access_token or req.token.strip() == settings.access_token:
        response.set_cookie(
            key="pw_auth",
            value=_auth_cookie_value(),
            httponly=True,
            samesite="lax",
            max_age=30 * 86400,
        )
        return {"ok": True}
    raise HTTPException(status_code=401, detail="访问口令不正确")


@app.get("/api/status")
async def get_status() -> dict[str, Any]:
    def _collect_status() -> dict[str, Any]:
        return {
            "version": "1.0.0",
            "vault_path": str(settings.vault_path),
            "model": settings.openai_model,
            "feed_model": settings.feed_model,
            "embedding_model": settings.embedding_model,
            "vision_enabled": settings.enable_vision,
            "api_configured": bool(
                settings.openai_api_key and not settings.openai_api_key.startswith("sk-replace")
            ),
            "topics": vault.list_existing_topics(),
            "notes_count": len(vault.list_existing_notes()),
            "cached_papers": vault.list_cached_papers(),
            "domain_weights": store.get_domain_weights(),
            "seen_count": len(store.get_seen_paper_ids()),
        }

    return await asyncio.to_thread(_collect_status)


@app.get("/api/papers/{paper_id}")
async def get_paper(paper_id: str) -> dict[str, Any]:
    cached = vault.load_analysis_cache(paper_id)
    if not cached:
        raise HTTPException(status_code=404, detail=f"未找到论文缓存: {paper_id}")
    return cached


async def _download_external_pdf_or_arxiv_fallback(
    dest_pdf: Path,
    direct_url: str,
    title_hint: str = "",
) -> str:
    """Download direct PDF; if blocked (e.g. OpenReview 403) or non-PDF, auto-search arXiv by title."""
    import httpx

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/pdf,*/*;q=0.8",
    }
    last_err = ""
    if direct_url.strip().startswith("http"):
        try:
            async with httpx.AsyncClient(timeout=35.0, follow_redirects=True) as client:
                resp = await client.get(direct_url.strip(), headers=headers)
                resp.raise_for_status()
                if resp.content.startswith(b"%PDF"):
                    await asyncio.to_thread(dest_pdf.write_bytes, resp.content)
                    return direct_url.strip()
                last_err = "目标链接未返回直接 PDF 文件"
        except Exception as exc:
            last_err = str(exc)

    # Automatic fallback: search arXiv by paper title for free open-access PDF
    clean_title = re.sub(r"[^\w\s-]", " ", title_hint or "").strip()
    if len(clean_title) >= 8:
        try:
            matches = await search_arxiv_papers(clean_title, limit=2)
            for m in matches:
                aid = m.get("arxiv_id")
                if aid:
                    await download_arxiv_pdf(aid, dest_pdf)
                    return f"https://arxiv.org/abs/{aid}"
        except Exception:
            pass

    raise ValueError(
        f"外部站点拒绝自动下载（{last_err or '403/非PDF'}），且未在 arXiv 找到同名预印本。请在浏览器手动下载 PDF 后拖入「工作台」精读。"
    )


@app.get("/api/pdf/instant/{paper_id}")
async def get_instant_pdf(paper_id: str, pdf_url: str = "", title_hint: str = "") -> FileResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", paper_id.strip())[:80]
    arxiv_id = extract_arxiv_id(paper_id)
    dest_pdf = vault.pdfs_dir / f"{arxiv_id or safe_id}.pdf"
    if not dest_pdf.exists() or dest_pdf.stat().st_size < 1024:
        if arxiv_id:
            await download_arxiv_pdf(arxiv_id, dest_pdf)
        elif pdf_url.strip().startswith("http") or title_hint.strip():
            try:
                await _download_external_pdf_or_arxiv_fallback(dest_pdf, pdf_url, title_hint)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(dest_pdf, media_type="application/pdf")


@app.post("/api/analyze/arxiv")
async def analyze_from_arxiv(req: AnalyzeArxivRequest) -> dict[str, Any]:
    arxiv_id = extract_arxiv_id(req.arxiv_input)
    direct_url = req.pdf_url.strip() or (
        req.arxiv_input.strip() if req.arxiv_input.strip().startswith("http") and not arxiv_id else ""
    )

    paper_key = arxiv_id or re.sub(r"[^a-zA-Z0-9._-]+", "-", req.arxiv_input.strip())[:50] or "paper"
    has_local_pdf = (vault.pdfs_dir / f"{paper_key}.pdf").exists()

    if not arxiv_id and not direct_url and not has_local_pdf:
        raise HTTPException(
            status_code=400,
            detail="无法识别 arXiv ID 或直链 PDF，请输入如 2406.12345 或 PDF 下载链接",
        )

    if not req.force_reanalyze:
        existing = vault.load_analysis_cache(paper_key)
        if existing:
            return existing

    try:
        if arxiv_id:
            meta = await fetch_arxiv_metadata(arxiv_id)
            dest_pdf = vault.pdfs_dir / f"{arxiv_id}.pdf"
            await download_arxiv_pdf(arxiv_id, dest_pdf)
        else:
            meta = {"title": req.title_hint, "source_url": direct_url}
            dest_pdf = vault.pdfs_dir / f"{paper_key}.pdf"
            if not dest_pdf.exists() or dest_pdf.stat().st_size < 1024:
                resolved_url = await _download_external_pdf_or_arxiv_fallback(
                    dest_pdf=dest_pdf,
                    direct_url=direct_url,
                    title_hint=req.title_hint,
                )
                meta["source_url"] = resolved_url

        parsed = await asyncio.to_thread(
            parse_pdf_file,
            pdf_path=dest_pdf,
            vault_path=settings.vault_path,
            paper_id=paper_key,
            title_hint=str(meta.get("title") or req.title_hint or ""),
            authors_hint=meta.get("authors") if isinstance(meta.get("authors"), list) else [],
            published_hint=str(meta.get("published") or ""),
            source_url=str(meta.get("source_url") or direct_url or f"https://arxiv.org/abs/{arxiv_id}"),
        )

        existing_notes = [n["note_name"] for n in vault.list_existing_notes()]
        analysis = await analyze_paper(
            parsed=parsed,
            vault_path=settings.vault_path,
            existing_topics=vault.list_existing_topics(),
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
        vault.save_analysis_cache(parsed.paper_id, payload)
        store.record_interaction(parsed.paper_id, "read", title=parsed.title)
        return payload
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/upload/batch")
async def batch_upload_pdfs(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    """Batch-save local PDFs into vault/01_Papers/pdfs/ and register them under 想看书架 · 本地上传 (zero LLM cost)."""
    uploaded: list[dict[str, Any]] = []
    for file in files:
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            continue
        raw_bytes = await file.read()
        if not raw_bytes or not raw_bytes.startswith(b"%PDF"):
            continue
        stem = Path(file.filename).stem
        paper_id = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("_")[:50] or f"local-{int(time.time())}"
        dest_pdf = vault.pdfs_dir / f"{paper_id}.pdf"
        await asyncio.to_thread(dest_pdf.write_bytes, raw_bytes)
        store.save_paper_to_list({
            "paper_id": paper_id,
            "title": stem,
            "title_zh": stem,
            "domain_tag": "本地上传",
            "ccf_rank": "",
            "organization": "本地 PDF",
            "authors": [],
            "highlight": "已上传本地 PDF，点击「开始精读」即可用三遍精读法解析。",
            "pdf_url": f"/vault-files/01_Papers/pdfs/{paper_id}.pdf",
        })
        uploaded.append({"paper_id": paper_id, "title": stem})
    return {"ok": True, "count": len(uploaded), "papers": uploaded}


@app.post("/api/analyze/upload")
async def analyze_from_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="请上传 .pdf 格式的论文文件")

    raw_bytes = await file.read()
    if not raw_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="上传的文件不是有效的 PDF")

    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(file.filename).stem).strip("-")[:60] or "local-paper"
    dest_pdf = vault.pdfs_dir / f"{stem}.pdf"
    await asyncio.to_thread(dest_pdf.write_bytes, raw_bytes)

    try:
        parsed = await asyncio.to_thread(
            parse_pdf_file,
            pdf_path=dest_pdf,
            vault_path=settings.vault_path,
            paper_id=stem,
            source_url="local-upload",
        )
        existing_notes = [n["note_name"] for n in vault.list_existing_notes()]
        analysis = await analyze_paper(
            parsed=parsed,
            vault_path=settings.vault_path,
            existing_topics=vault.list_existing_topics(),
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
        vault.save_analysis_cache(parsed.paper_id, payload)
        store.record_interaction(parsed.paper_id, "read", title=parsed.title)
        return payload
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ask")
async def ask_question(req: AskRequest) -> dict[str, str]:
    paper_data = vault.load_analysis_cache(req.paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail="请先解析论文后再提问")
    try:
        answer = await ask_paper_question(
            paper_data=paper_data,
            question=req.question,
            selected_text=req.selected_text,
            current_page=req.current_page,
        )
        return {"answer": answer}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ingest")
async def ingest_to_wiki(req: IngestRequest) -> dict[str, Any]:
    paper_data = vault.load_analysis_cache(req.paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail="未找到论文解析缓存")
    try:
        # 1. Embed & discover semantically related papers in Vault before writing Markdown
        tmp_stem = paper_data.get("analysis", {}).get("short_name") or paper_data["paper_id"]
        related_hits = await index_paper_and_find_related(paper_data, tmp_stem, store)
        if related_hits:
            existing_rel = list(paper_data.get("analysis", {}).get("related_vault_notes") or [])
            for h in related_hits:
                if h["note_stem"] not in existing_rel:
                    existing_rel.append(h["note_stem"])
            paper_data["analysis"]["related_vault_notes"] = existing_rel[:5]

        # 2. Write note & update topic wiki + git snapshot
        result = await asyncio.to_thread(vault.ingest_paper_to_vault, paper_data, qa_highlights=req.qa_highlights)

        # 3. Persist final note_stem in vector index & record preference boost
        await index_paper_and_find_related(paper_data, result["note_stem"], store)
        store.record_interaction(
            paper_id=req.paper_id,
            status="ingested",
            domain_tag=paper_data.get("analysis", {}).get("recommended_topic", ""),
            title=paper_data.get("title", ""),
        )

        paper_data["ingested"] = True
        paper_data["ingest_result"] = result
        vault.save_analysis_cache(req.paper_id, paper_data)
        return {"status": "ok", "related": related_hits, **result}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/concept")
async def create_concept(req: ConceptRequest) -> dict[str, str]:
    try:
        md = await generate_concept_card(req.concept_name, req.paper_title)
        rel_path = vault.save_concept_card(req.concept_name, md)
        return {"concept_path": rel_path, "markdown": md}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/deep-dive")
async def deep_dive(req: DeepDiveRequest) -> dict[str, str]:
    paper_data = vault.load_analysis_cache(req.paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail="未找到论文缓存")
    try:
        md = await deep_dive_step(
            paper_data=paper_data,
            step_title=req.step_title,
            step_page=req.step_page,
            step_summary=req.step_summary,
        )
        return {"markdown": md}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/reanalyze/{paper_id}")
async def reanalyze_cached_paper(paper_id: str) -> dict[str, Any]:
    paper_data = vault.load_analysis_cache(paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail=f"未找到论文缓存: {paper_id}")
    pdf_path = vault.pdfs_dir / paper_data["pdf_filename"]
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="原 PDF 文件不存在")
    try:
        parsed = await asyncio.to_thread(
            parse_pdf_file,
            pdf_path=pdf_path,
            vault_path=settings.vault_path,
            paper_id=paper_id,
            title_hint=paper_data.get("title", ""),
            authors_hint=paper_data.get("authors") or [],
            published_hint=paper_data.get("published", ""),
            source_url=paper_data.get("source_url", ""),
        )
        existing_notes = [n["note_name"] for n in vault.list_existing_notes()]
        analysis = await analyze_paper(
            parsed=parsed,
            vault_path=settings.vault_path,
            existing_topics=vault.list_existing_topics(),
            existing_notes=existing_notes,
        )
        paper_data["analysis"] = analysis
        paper_data["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
        vault.save_analysis_cache(paper_id, paper_data)
        return paper_data
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# --- Radar, Infinite Feed & Async Reading Queue ---
@app.get("/api/radar/latest")
async def get_latest_radar() -> dict[str, Any]:
    data = load_latest_radar(settings.vault_path)
    return data or {"date": None, "papers": []}


@app.post("/api/radar/fetch")
async def fetch_radar(mode: str = "all") -> dict[str, Any]:
    try:
        return await run_daily_radar(settings.vault_path, top_k=8, mode=mode)
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/feed/latest")
async def get_latest_feed() -> dict[str, Any]:
    data = await asyncio.to_thread(load_latest_feed, settings.vault_path)
    if data and data.get("papers"):
        asyncio.create_task(prewarm_thumbnails(data["papers"], settings.vault_path, count=6))
        return data
    return {"date": None, "count": 0, "papers": []}


@app.post("/api/feed/refresh")
async def refresh_feed() -> dict[str, Any]:
    try:
        seen = store.get_seen_paper_ids()
        weights = store.get_domain_weights()
        data = await build_paper_feed(settings.vault_path, exclude_ids=seen, domain_weights=weights)
        if data and data.get("papers"):
            asyncio.create_task(prewarm_thumbnails(data["papers"], settings.vault_path, count=6))
        return data
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class EnrichCardRequest(BaseModel):
    arxiv_id: str
    title: str
    abstract: str


_CHANNEL_FEED_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_CHANNEL_PREWARM_STARTED = False
_ALL_CHANNELS = ["top", "llm", "agent", "security", "code"]


def _channel_disk_path(channel: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", channel) or "all"
    d = settings.vault_path / "00_Radar"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"channel_{safe}.json"


def _load_channel_cache(channel: str, max_age_sec: int = 1200) -> list[dict[str, Any]] | None:
    now = time.time()
    mem = _CHANNEL_FEED_CACHE.get(channel)
    if mem and (now - mem[0]) < max_age_sec and mem[1]:
        return mem[1]
    p = _channel_disk_path(channel)
    if p.exists():
        try:
            age = now - p.stat().st_mtime
            if age < max(max_age_sec, 7200):
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, list) and data:
                    _CHANNEL_FEED_CACHE[channel] = (p.stat().st_mtime, data)
                    return data
        except Exception:
            pass
    return None


def _save_channel_cache(channel: str, papers: list[dict[str, Any]]) -> None:
    if not papers:
        return
    now = time.time()
    _CHANNEL_FEED_CACHE[channel] = (now, papers)
    try:
        _channel_disk_path(channel).write_text(json.dumps(papers, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


async def _prewarm_all_channels() -> None:
    global _CHANNEL_PREWARM_STARTED
    if _CHANNEL_PREWARM_STARTED:
        return
    _CHANNEL_PREWARM_STARTED = True
    sem = asyncio.Semaphore(2)

    async def _warm_one(ch: str) -> None:
        async with sem:
            try:
                cached = _load_channel_cache(ch, max_age_sec=1200)
                if cached:
                    asyncio.create_task(prewarm_thumbnails(cached, settings.vault_path, count=3))
                    return
                papers = await fetch_feed_page(
                    vault_path=settings.vault_path,
                    page=1,
                    exclude_ids=set(),
                    channel=ch,
                )
                if papers:
                    _save_channel_cache(ch, papers)
                    asyncio.create_task(prewarm_thumbnails(papers, settings.vault_path, count=3))
            except Exception as exc:
                print(f"[prewarm] channel={ch} failed: {exc}")

    await asyncio.gather(*(_warm_one(ch) for ch in _ALL_CHANNELS))


@app.on_event("startup")
async def _startup_prewarm() -> None:
    asyncio.create_task(_prewarm_all_channels())


@app.post("/api/feed/more")
async def load_more_feed(req: FeedMoreRequest) -> dict[str, Any]:
    try:
        if req.page == 1 and not req.exclude_ids and req.channel != "all":
            cached = _load_channel_cache(req.channel, max_age_sec=1200)
            if cached:
                asyncio.create_task(prewarm_thumbnails(cached, settings.vault_path, count=6))
                return {"page": 1, "channel": req.channel, "papers": cached, "cached": True}

        excluded = set(req.exclude_ids) | (store.get_seen_paper_ids() if req.channel == "all" else set())
        papers = await fetch_feed_page(
            vault_path=settings.vault_path,
            page=req.page,
            exclude_ids=excluded,
            channel=req.channel,
        )
        if not papers and req.channel != "all":
            # Fallback to local feed pool when external API returns empty (e.g. arXiv rate limit)
            local = await asyncio.to_thread(load_latest_feed, settings.vault_path)
            pool = [p for p in (local or {}).get("papers", []) if p.get("arxiv_id") not in excluded]
            kw_map = {
                "security": ("安全", "security", "attack", "defense", "jailbreak", "safety", "poison", "backdoor", "alignment"),
                "agent": ("agent", "智能体", "tool", "mcp", "planning", "workflow", "multi-agent"),
                "llm": ("llm", "大模型", "transformer", "reasoning", "moe", "pretrain", "rlhf"),
                "top": ("ccf-a", "neurips", "iclr", "icml", "acl", "cvpr", "aaai"),
                "code": ("github.com", "code", "开源"),
            }
            kws = kw_map.get(req.channel, ())
            if kws:
                matched = [
                    p for p in pool
                    if any(k in f"{p.get('domain_tag','')} {p.get('ccf_rank','')} {p.get('venue','')} {p.get('title','')} {p.get('title_zh','')} {p.get('github_url','')}".lower() for k in kws)
                ]
                papers = matched[:12]
            else:
                papers = pool[:8]
        if papers:
            if req.page == 1 and not req.exclude_ids and req.channel != "all":
                _save_channel_cache(req.channel, papers)
            asyncio.create_task(prewarm_thumbnails(papers, settings.vault_path, count=6))
        return {"page": req.page, "channel": req.channel, "papers": papers}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/feed/enrich")
async def enrich_feed_card(req: EnrichCardRequest) -> dict[str, Any]:
    try:
        return await enrich_single_feed_card(
            vault_path=settings.vault_path,
            arxiv_id=req.arxiv_id,
            title=req.title,
            abstract=req.abstract,
        )
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/feed/interact")
async def record_feed_interact(req: FeedInteractRequest) -> dict[str, bool]:
    store.record_interaction(
        paper_id=req.paper_id,
        status=req.action,
        domain_tag=req.domain_tag,
        organization=req.organization,
        title=req.title,
    )
    return {"ok": True}


@app.post("/api/jobs/enqueue")
async def enqueue_reading_job(req: EnqueueJobRequest) -> dict[str, Any]:
    return job_queue.enqueue(
        arxiv_input=req.arxiv_input,
        pdf_url=req.pdf_url,
        title_hint=req.title_hint,
        domain_tag=req.domain_tag,
        organization=req.organization,
    )


@app.get("/api/saved")
async def get_saved_papers() -> dict[str, Any]:
    def _collect_saved() -> dict[str, Any]:
        saved = store.list_saved_papers()
        jobs_by_pid = {j["paper_id"]: j for j in store.list_jobs(limit=50)}
        for item in saved:
            pid = item["paper_id"]
            cached = vault.load_analysis_cache(pid)
            job = jobs_by_pid.get(pid)
            if cached:
                item["read_status"] = "ingested" if cached.get("ingested") else "ready"
                item["progress"] = 100
                item["stage"] = "已入库 Obsidian" if cached.get("ingested") else "精读已就绪"
            elif job and job.get("status") in ("queued", "running"):
                item["read_status"] = "analyzing"
                item["progress"] = job.get("progress", 20)
                item["stage"] = job.get("stage", "解析中...")
            elif job and job.get("status") == "failed":
                item["read_status"] = "failed"
                item["progress"] = 0
                item["stage"] = job.get("error") or "上次解析失败"
            else:
                item["read_status"] = "saved"
                item["progress"] = 0
                item["stage"] = "待精读（未分析）"
        return {"count": len(saved), "papers": saved}

    return await asyncio.to_thread(_collect_saved)


@app.post("/api/saved")
async def save_paper(req: SavePaperRequest) -> dict[str, Any]:
    store.save_paper_to_list(req.model_dump())
    return {"ok": True, "paper_id": req.paper_id}


@app.delete("/api/saved/{paper_id}")
async def delete_saved_paper(paper_id: str) -> dict[str, bool]:
    store.remove_saved_paper(paper_id)
    return {"ok": True}


@app.get("/api/jobs")
async def list_reading_jobs() -> dict[str, Any]:
    jobs = store.list_jobs(limit=20)
    active_count = sum(1 for j in jobs if j["status"] in ("queued", "running"))
    return {"active_count": active_count, "jobs": jobs}


@app.get("/api/thumb/{paper_id}")
async def get_paper_thumb(paper_id: str, pdf_url: str = "") -> FileResponse:
    path = await resolve_paper_thumbnail(paper_id, settings.vault_path, pdf_url=pdf_url)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="No thumbnail available")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=604800, immutable"})


@app.post("/api/audio/{paper_id}")
async def create_paper_audio(paper_id: str) -> dict[str, str]:
    paper_data = vault.load_analysis_cache(paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail="请先精读该论文后再生成语音导读")
    try:
        mp3_path = await generate_paper_audio(paper_data, settings.vault_path)
        return {"audio_url": f"/api/audio/{paper_id}", "filename": mp3_path.name}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"语音生成失败: {exc}") from exc


@app.get("/api/audio/{paper_id}")
async def stream_paper_audio(paper_id: str) -> FileResponse:
    safe_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", paper_id)
    mp3_path = settings.vault_path / ".paper_wiki_cache" / "audio" / f"{safe_id}.mp3"
    if not mp3_path.exists():
        paper_data = vault.load_analysis_cache(paper_id)
        if not paper_data:
            raise HTTPException(status_code=404, detail="未找到音频文件")
        mp3_path = await generate_paper_audio(paper_data, settings.vault_path)
    return FileResponse(mp3_path, media_type="audio/mpeg", filename=f"{safe_id}.mp3")


# --- Wiki Global Intelligence (Semantic Q&A + Weekly Digest) ---
@app.post("/api/wiki/ask")
async def wiki_ask(req: WikiAskRequest) -> dict[str, Any]:
    try:
        return await ask_whole_wiki(req.question, store=store, vault=vault)
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/wiki/weekly")
async def wiki_weekly() -> dict[str, Any]:
    try:
        return await generate_weekly_digest(store=store, vault=vault, days=7)
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# --- v3.0: Online Search, PDF Selection Explain, Multi-Paper Compare, Personal Notes, Universal Export & Settings ---
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(request: Request, max_per_min: int = 30) -> None:
    ip = request.client.host if request.client else "local"
    now = time.time()
    bucket = [t for t in _RATE_BUCKETS[ip] if now - t < 60.0]
    if len(bucket) >= max_per_min:
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试。")
    bucket.append(now)
    _RATE_BUCKETS[ip] = bucket


class SelectionExplainRequest(BaseModel):
    paper_id: str
    selected_text: str
    mode: str = "explain"  # "explain" | "translate"
    current_page: int | None = None


class ComparePapersRequest(BaseModel):
    paper_ids: list[str]


class PaperNoteRequest(BaseModel):
    content: str


class SettingsUpdateRequest(BaseModel):
    research_focus: list[str] = []
    keywords: list[str] = []
    top_venues: list[str] = []


@app.get("/api/search/online")
async def search_online_papers(q: str = "", limit: int = 10) -> dict[str, Any]:
    results = await search_arxiv_papers(q, max_results=min(max(limit, 1), 20))
    return {"query": q, "results": results}


class FeedQuickAskRequest(BaseModel):
    arxiv_id: str
    title: str
    abstract: str
    question: str


class JargonExplainRequest(BaseModel):
    term: str
    paper_title: str = ""


_JARGON_CACHE: dict[str, dict[str, Any]] = {}


@app.post("/api/feed/jargon")
async def explain_jargon(req: JargonExplainRequest, request: Request) -> dict[str, Any]:
    """Zero-LLM instant (<300ms) encyclopedia lookup via Wikipedia API + DuckDuckGo Instant Answer."""
    import httpx
    from urllib.parse import quote

    term = req.term.strip()
    if not term:
        return {"term": "", "explanation": "", "source": "", "url": ""}
    if term in _JARGON_CACHE:
        return _JARGON_CACHE[term]

    headers = {"User-Agent": "PaperWikiMVP/1.0"}
    async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
        # 1. Try Chinese Wikipedia REST summary (~150ms)
        for lang in ("zh", "en"):
            try:
                r = await client.get(
                    f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(term)}",
                    headers=headers,
                )
                if r.status_code == 200:
                    d = r.json()
                    extract = (d.get("extract") or "").strip()
                    if extract and d.get("type") != "disambiguation":
                        res = {
                            "term": term,
                            "explanation": extract[:220] + ("..." if len(extract) > 220 else ""),
                            "source": "维基百科" if lang == "zh" else "Wikipedia",
                            "url": (d.get("content_urls") or {}).get("desktop", {}).get("page", ""),
                        }
                        _JARGON_CACHE[term] = res
                        return res
            except Exception:
                pass

        # 2. Try DuckDuckGo Instant Answer API (~200ms, zero API key)
        try:
            r = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": term, "format": "json", "no_html": "1", "skip_disambig": "1"},
                headers=headers,
            )
            if r.status_code == 200:
                d = r.json()
                abstract = (d.get("AbstractText") or "").strip()
                if abstract:
                    res = {
                        "term": term,
                        "explanation": abstract[:220] + ("..." if len(abstract) > 220 else ""),
                        "source": d.get("AbstractSource") or "DuckDuckGo",
                        "url": d.get("AbstractURL") or "",
                    }
                    _JARGON_CACHE[term] = res
                    return res
        except Exception:
            pass

    # 3. Fallback for brand-new paper-coined terms: instant search URL (zero LLM cost!)
    res = {
        "term": term,
        "explanation": "该词为较新的论文专有组合词，百科暂未收录，点击右侧直接全网检索。",
        "source": "Google 搜索",
        "url": f"https://www.google.com/search?q={quote(term + ' AI 论文')}",
    }
    _JARGON_CACHE[term] = res
    return res


@app.post("/api/feed/quick-ask")
async def feed_quick_ask(req: FeedQuickAskRequest, request: Request) -> dict[str, str]:
    _check_rate_limit(request, max_per_min=30)
    from backend.llm_client import llm_client

    sys_prompt = (
        "你是前沿 AI 论文速读助手。请基于论文标题与摘要，用 2~3 句极度精炼、直击要害的中文回答读者的问题"
        "（80~140字，不要寒暄，客观指出局限或工程可行性）。"
    )
    ans = await llm_client.chat(
        system_prompt=sys_prompt,
        user_text=f"论文：{req.title}\n摘要：{req.abstract[:1200]}\n\n读者问题：{req.question}",
        temperature=0.25,
        session_id=f"fqa-{req.arxiv_id}",
        model_override=settings.feed_model,
    )
    return {"answer": ans.strip()}


@app.post("/api/selection/explain")
async def selection_explain(req: SelectionExplainRequest, request: Request) -> dict[str, str]:
    _check_rate_limit(request, max_per_min=30)
    paper_data = vault.load_analysis_cache(req.paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail="未找到论文缓存")
    if not req.selected_text.strip():
        raise HTTPException(status_code=400, detail="请先在 PDF 中划选一段文字")
    try:
        answer = await explain_pdf_selection(
            paper_data=paper_data,
            selected_text=req.selected_text,
            mode=req.mode,
            current_page=req.current_page,
        )
        return {"answer": answer, "mode": req.mode}
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class SaveCompareRequest(BaseModel):
    title: str
    paper_ids: list[str]
    markdown: str


@app.post("/api/papers/compare")
async def compare_selected_papers(req: ComparePapersRequest, request: Request) -> dict[str, Any]:
    _check_rate_limit(request, max_per_min=15)
    ids = [pid.strip() for pid in req.paper_ids if pid.strip()][:4]
    if len(ids) < 2:
        raise HTTPException(status_code=400, detail="请至少选择 2 篇已精读论文进行横向对比")
    papers: list[dict[str, Any]] = []
    for pid in ids:
        data = vault.load_analysis_cache(pid)
        if data:
            papers.append(data)
    if len(papers) < 2:
        raise HTTPException(status_code=404, detail="选中的论文不足 2 篇有效精读缓存")
    try:
        # Enrich comparison with existing Obsidian Wiki topic context if available
        wiki_snippets: list[str] = []
        seen_topics: set[str] = set()
        for p in papers:
            t = (p.get("analysis") or {}).get("recommended_topic", "").strip()
            if t and t not in seen_topics:
                seen_topics.add(t)
                tp = vault.wiki_dir / f"{vault._safe_filename(t)}.md"
                if tp.exists():
                    wiki_snippets.append(f"【已有 Obsidian 专题 {t}】\n{tp.read_text(encoding='utf-8')[:1200]}")
        markdown = await compare_papers(papers)
        if wiki_snippets:
            links = " · ".join(f"[[{vault._safe_filename((p.get('analysis') or {}).get('title_zh') or p.get('title') or p['paper_id'])}]]" for p in papers)
            markdown = f"> **关联论文**：{links}\n\n" + markdown
        return {
            "paper_ids": [p["paper_id"] for p in papers],
            "titles": [(p.get("analysis") or {}).get("title_zh") or p.get("title") for p in papers],
            "topics": list(seen_topics),
            "markdown": markdown,
        }
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/papers/compare/save")
async def save_comparison_to_wiki(req: SaveCompareRequest) -> dict[str, str]:
    today = dt.date.today().isoformat()
    safe_name = vault._safe_filename(req.title or f"多篇论文横向对比-{today}")
    out_path = vault.wiki_dir / f"对比-{safe_name}.md"
    header = (
        f"---\n"
        f"type: comparison\n"
        f"date: {today}\n"
        f"papers: {req.paper_ids}\n"
        f"---\n\n"
        f"# {req.title or '多篇论文横向对比'}\n\n"
    )
    out_path.write_text(header + req.markdown.strip() + "\n", encoding="utf-8")
    vault.git_snapshot(f"wiki: save multi-paper comparison {safe_name}")
    return {"path": str(out_path.relative_to(vault.vault_path))}


@app.get("/api/papers/{paper_id}/note")
async def get_personal_note(paper_id: str) -> dict[str, str]:
    return store.get_paper_note(paper_id)


@app.post("/api/papers/{paper_id}/note")
async def save_personal_note(paper_id: str, req: PaperNoteRequest) -> dict[str, str]:
    return store.save_paper_note(paper_id, req.content)


@app.get("/api/papers/{paper_id}/related")
async def get_related_papers(paper_id: str) -> dict[str, Any]:
    paper_data = vault.load_analysis_cache(paper_id)
    if not paper_data:
        return {"related": []}
    a = paper_data.get("analysis") or {}
    topic = (a.get("recommended_topic") or "").strip().lower()
    tags = {t.lower() for t in (a.get("tags") or [])}
    cached = vault.list_cached_papers()
    scored: list[tuple[float, dict[str, Any]]] = []
    for p in cached:
        if p["paper_id"] == paper_id:
            continue
        score = 0.0
        pt = (p.get("recommended_topic") or "").lower()
        if topic and pt and (topic == pt or topic in pt or pt in topic):
            score += 3.0
        title_l = f"{p.get('title', '')} {p.get('one_liner', '')}".lower()
        for t in tags:
            if t and len(t) >= 2 and t in title_l:
                score += 1.0
        if score > 0:
            scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    related = [item for _, item in scored[:4]]
    if len(related) < 3:
        for p in cached:
            if p["paper_id"] != paper_id and all(r["paper_id"] != p["paper_id"] for r in related):
                related.append(p)
            if len(related) >= 3:
                break
    return {"related": related[:4]}


def _build_export_markdown(paper_data: dict[str, Any], personal_note: str = "") -> str:
    a = paper_data.get("analysis") or {}
    title_zh = a.get("title_zh") or paper_data.get("title") or paper_data.get("paper_id")
    lines = [
        f"# {title_zh}",
        "",
        f"> **英文标题**：{paper_data.get('title', '')}",
        f"> **编号**：`{paper_data.get('paper_id', '')}` ｜ **专题**：{a.get('recommended_topic', '前沿论文')}",
        "",
        "## 一句话核心",
        a.get("one_liner", ""),
        "",
        "## 研究背景与痛点",
        a.get("background", ""),
        "",
    ]
    for pt in a.get("pain_points") or []:
        lines.append(f"- {pt}")
    lines.extend(["", "## 方法详拆", a.get("method_overview", ""), ""])
    for i, s in enumerate(a.get("method_steps") or [], 1):
        lines.append(f"### {i}. {s.get('title', '')} (p.{s.get('page') or '?'})")
        if s.get("intuition"):
            lines.append(f"- **直觉**：{s['intuition']}")
        for kp in s.get("key_points") or []:
            lines.append(f"- {kp}")
        if s.get("why_it_works"):
            lines.append(f"- **设计动机**：{s['why_it_works']}")
        lines.append("")
    lines.extend(["## 实验与结论", a.get("experiment_setup", ""), ""])
    for r in a.get("key_results") or []:
        txt = r if isinstance(r, str) else r.get("finding", "")
        lines.append(f"- {txt}")
    if a.get("conclusion"):
        lines.extend(["", f"**核心结论**：{a['conclusion']}"])
    if a.get("limitations_and_red_flags"):
        lines.extend(["", "## 局限性与红旗"])
        for lim in a["limitations_and_red_flags"]:
            lines.append(f"- {lim}")
    if a.get("engineering_takeaway"):
        lines.extend(["", "## 工程落地评估", a["engineering_takeaway"]])
    if personal_note.strip():
        lines.extend(["", "## 我的思考与批注", personal_note.strip()])
    return "\n".join(lines).strip() + "\n"


@app.get("/api/papers/{paper_id}/export")
async def export_paper_note(paper_id: str, format: str = "md") -> Response:
    paper_data = vault.load_analysis_cache(paper_id)
    if not paper_data:
        raise HTTPException(status_code=404, detail="未找到论文精读缓存")
    note_row = store.get_paper_note(paper_id)
    md_text = _build_export_markdown(paper_data, personal_note=note_row.get("content", ""))
    safe_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", paper_id)

    if format == "zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{safe_id}.md", md_text.encode("utf-8"))
            assets_dir = settings.vault_path / "01_Papers" / "assets" / paper_id
            if assets_dir.exists():
                for img in sorted(assets_dir.glob("*.png")):
                    zf.write(img, arcname=f"assets/{img.name}")
        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{safe_id}-obsidian.zip"'},
        )

    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_id}.md"'},
    )


@app.get("/api/settings")
async def get_user_settings() -> dict[str, Any]:
    prof_path = PROJECT_ROOT / "profile.yaml"
    profile: dict[str, Any] = {}
    if prof_path.exists():
        try:
            profile = yaml.safe_load(prof_path.read_text(encoding="utf-8")) or {}
        except Exception:
            profile = {}
    return {
        "research_focus": profile.get("research_focus") or [],
        "keywords": profile.get("keywords") or [],
        "top_venues": profile.get("top_venues") or [],
        "deep_model": settings.openai_model,
        "feed_model": settings.feed_model,
        "embedding_model": settings.embedding_model,
    }


@app.post("/api/settings")
async def update_user_settings(req: SettingsUpdateRequest) -> dict[str, Any]:
    prof_path = PROJECT_ROOT / "profile.yaml"
    profile: dict[str, Any] = {}
    if prof_path.exists():
        try:
            profile = yaml.safe_load(prof_path.read_text(encoding="utf-8")) or {}
        except Exception:
            profile = {}
    profile["research_focus"] = [x.strip() for x in req.research_focus if x.strip()]
    profile["keywords"] = [x.strip() for x in req.keywords if x.strip()]
    profile["top_venues"] = [x.strip() for x in req.top_venues if x.strip()]
    prof_path.write_text(yaml.safe_dump(profile, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return {"ok": True, **profile}


@app.on_event("startup")
async def _startup_tasks() -> None:
    # Only clean expired temp thumbnails on startup; zero idle LLM API spend!
    await asyncio.to_thread(store.cleanup_old_temp_thumbs, 7)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.app:app", host="0.0.0.0", port=settings.port, reload=True)
