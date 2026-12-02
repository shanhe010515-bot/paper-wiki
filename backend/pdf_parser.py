from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
import httpx


ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5}(?:v\d+)?)")
FIG_HINT_RE = re.compile(
    r"\b(figure\s*\d+|fig\.\s*\d+|table\s*\d+|algorithm\s*\d+|architecture|overview|framework|pipeline)\b",
    re.IGNORECASE,
)


@dataclass
class PageContent:
    page_num: int
    text: str
    image_count: int
    has_figure_hint: bool


@dataclass
class ParsedPaper:
    paper_id: str
    title: str
    authors: list[str]
    published: str
    source_url: str
    pdf_path: Path
    pdf_filename: str
    num_pages: int
    pages: list[PageContent] = field(default_factory=list)
    key_figure_pages: list[int] = field(default_factory=list)
    asset_rel_paths: dict[int, str] = field(default_factory=dict)  # page_num -> relative path inside vault

    def combined_text(self, max_chars: int = 55000) -> str:
        chunks: list[str] = []
        total = 0
        for p in self.pages:
            block = f"\n--- [Page {p.page_num}] ---\n{p.text.strip()}\n"
            if total + len(block) > max_chars:
                remaining = max_chars - total
                if remaining > 300:
                    chunks.append(block[:remaining] + "\n...[truncated]...")
                break
            chunks.append(block)
            total += len(block)
        return "".join(chunks)


def extract_arxiv_id(input_str: str) -> Optional[str]:
    match = ARXIV_ID_RE.search(input_str.strip())
    return match.group(1) if match else None


async def fetch_arxiv_metadata(arxiv_id: str) -> dict[str, object]:
    """Fetch paper metadata from the arXiv Atom API (best-effort)."""
    base_id = arxiv_id.split("v")[0]
    url = f"https://export.arxiv.org/api/query?id_list={base_id}"
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
        root = ET.fromstring(resp.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entry = root.find("atom:entry", ns)
        if entry is None:
            return {}
        title_el = entry.find("atom:title", ns)
        pub_el = entry.find("atom:published", ns)
        authors = [
            a.findtext("atom:name", default="", namespaces=ns).strip()
            for a in entry.findall("atom:author", ns)
        ]
        title = re.sub(r"\s+", " ", (title_el.text or "").strip()) if title_el is not None else ""
        published = (pub_el.text or "")[:10] if pub_el is not None else ""
        return {
            "title": title,
            "authors": [a for a in authors if a],
            "published": published,
            "source_url": f"https://arxiv.org/abs/{arxiv_id}",
        }
    except Exception:
        return {"source_url": f"https://arxiv.org/abs/{arxiv_id}"}


async def download_arxiv_pdf(arxiv_id: str, dest_pdf: Path) -> Path:
    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)
    if dest_pdf.exists() and dest_pdf.stat().st_size > 1024:
        return dest_pdf
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resp = await client.get(pdf_url, headers={"User-Agent": "PaperWikiMVP/0.1"})
        resp.raise_for_status()
        if not resp.content.startswith(b"%PDF"):
            raise ValueError(f"下载的内容不是有效的 PDF 文件: {pdf_url}")
        dest_pdf.write_bytes(resp.content)
    return dest_pdf


def _slugify(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", name.strip())
    return cleaned.strip("-")[:80] or "paper"


def parse_pdf_file(
    pdf_path: Path,
    vault_path: Path,
    paper_id: str,
    title_hint: str = "",
    authors_hint: Optional[list[str]] = None,
    published_hint: str = "",
    source_url: str = "",
    max_rendered_pages: int = 5,
) -> ParsedPaper:
    """Parse PDF text by page and render key figure/architecture pages to PNG assets."""
    doc = fitz.open(str(pdf_path))
    pages: list[PageContent] = []

    meta_title = (doc.metadata or {}).get("title", "").strip()
    inferred_title = title_hint or meta_title

    scored_pages: list[tuple[float, int]] = []

    for idx in range(len(doc)):
        page = doc[idx]
        page_num = idx + 1
        text = page.get_text("text") or ""
        img_count = len(page.get_images(full=False))
        drawings_count = len(page.get_drawings())
        has_fig_hint = bool(FIG_HINT_RE.search(text))

        if not inferred_title and page_num == 1:
            first_lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) > 8]
            if first_lines:
                inferred_title = first_lines[0][:160]

        pages.append(
            PageContent(
                page_num=page_num,
                text=text,
                image_count=img_count,
                has_figure_hint=has_fig_hint,
            )
        )

        # Score pages likely to contain architecture diagrams, workflows, or main result tables
        score = 0.0
        if has_fig_hint:
            score += 3.0
        if img_count > 0:
            score += min(img_count * 1.5, 4.0)
        if drawings_count > 25:
            score += 2.0  # Vector diagrams (common in arXiv LaTeX papers!)
        if page_num <= 8:
            score += 1.0
        if page_num > len(doc) - 2 and len(doc) > 8:
            score -= 2.5  # Deprioritize references/appendix tail
        if score >= 3.0:
            scored_pages.append((score, page_num))

    scored_pages.sort(key=lambda x: (-x[0], x[1]))
    key_pages = sorted([p for _, p in scored_pages[:max_rendered_pages]])
    if not key_pages and len(doc) >= 1:
        key_pages = [1] + ([2] if len(doc) >= 2 else [])

    def _annotate_figure_regions(page: fitz.Page) -> None:
        """Draw clean terracotta highlight boxes around Figure/Table regions on a temporary render copy."""
        rects: list[fitz.Rect] = []
        for img in page.get_images(full=True):
            try:
                for r in page.get_image_rects(img[0]):
                    if r.width > 60 and r.height > 40:
                        rects.append(r)
            except Exception:
                continue

        page_w = page.rect.width
        for kw in ("Figure ", "Fig. ", "Table "):
            for cap in page.search_for(kw):
                x0 = 36 if cap.x0 < page_w * 0.45 else page_w * 0.48
                x1 = page_w - 36 if (cap.x0 < page_w * 0.45 and cap.y0 < page.rect.height * 0.45) else (
                    page_w * 0.50 if cap.x0 < page_w * 0.45 else page_w - 36
                )
                y0 = max(36, cap.y0 - 150)
                y1 = min(page.rect.height - 36, cap.y1 + 14)
                rects.append(fitz.Rect(x0, y0, x1, y1))

        if not rects:
            return

        merged: list[fitz.Rect] = []
        for r in rects:
            placed = False
            for i, m in enumerate(merged):
                if m.intersects(r):
                    merged[i] = m | r
                    placed = True
                    break
            if not placed:
                merged.append(r)

        shape = page.new_shape()
        for r in merged[:3]:
            padded = fitz.Rect(r.x0 - 4, r.y0 - 4, r.x1 + 4, r.y1 + 4)
            shape.draw_rect(padded)
            shape.finish(color=(0.78, 0.38, 0.25), fill=(0.78, 0.38, 0.25), fill_opacity=0.07, width=2.0)
        shape.commit()

    # Render key pages as high-res PNGs into vault/01_Papers/assets/<paper_id>/
    assets_dir = vault_path / "01_Papers" / "assets" / _slugify(paper_id)
    assets_dir.mkdir(parents=True, exist_ok=True)
    asset_rel_paths: dict[int, str] = {}

    for pnum in key_pages:
        page = doc[pnum - 1]
        _annotate_figure_regions(page)
        pix = page.get_pixmap(matrix=fitz.Matrix(1.25, 1.25), alpha=False)
        img_file = assets_dir / f"page_{pnum}.png"
        pix.save(str(img_file))
        asset_rel_paths[pnum] = f"01_Papers/assets/{_slugify(paper_id)}/page_{pnum}.png"

    num_pages = len(doc)
    doc.close()

    return ParsedPaper(
        paper_id=_slugify(paper_id),
        title=inferred_title or paper_id,
        authors=authors_hint or [],
        published=published_hint,
        source_url=source_url,
        pdf_path=pdf_path,
        pdf_filename=pdf_path.name,
        num_pages=num_pages,
        pages=pages,
        key_figure_pages=key_pages,
        asset_rel_paths=asset_rel_paths,
    )
