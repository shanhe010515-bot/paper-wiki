from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path
from typing import Any


USER_SECTION_MARKER = "## 我的思考与批注"


class VaultManager:
    """Manages the standalone Obsidian LLM Wiki Vault with Git snapshot safety."""

    def __init__(self, vault_path: Path) -> None:
        self.vault_path = vault_path
        self.inbox_dir = vault_path / "00_Inbox"
        self.pdfs_dir = vault_path / "01_Papers" / "pdfs"
        self.assets_dir = vault_path / "01_Papers" / "assets"
        self.notes_dir = vault_path / "01_Papers" / "notes"
        self.wiki_dir = vault_path / "02_Wiki"
        self.concepts_dir = vault_path / "02_Wiki" / "Concepts"
        self.weekly_dir = vault_path / "03_Weekly"
        self.cache_dir = vault_path / ".paper_wiki_cache"
        self.ensure_initialized()

    def ensure_initialized(self) -> None:
        for d in [
            self.inbox_dir,
            self.pdfs_dir,
            self.assets_dir,
            self.notes_dir,
            self.wiki_dir,
            self.concepts_dir,
            self.weekly_dir,
            self.cache_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)

        index_file = self.wiki_dir / "_Index.md"
        if not index_file.exists():
            index_file.write_text(
                "# 🧠 LLM & Agent 前沿知识地图 (MOC)\n\n"
                "> 本 Vault 由 **Paper Wiki MVP** 自动维护。所有已精读论文均通过双链汇聚到下方主题演进页。\n\n"
                "## 主题演进页\n\n"
                "<!-- TOPICS_START -->\n"
                "- 暂无收录主题，精读第一篇论文并点击「收录进 Obsidian Wiki」后自动生成。\n"
                "<!-- TOPICS_END -->\n\n"
                "## 最近精读论文\n\n"
                "<!-- RECENT_START -->\n"
                "<!-- RECENT_END -->\n",
                encoding="utf-8",
            )

        gitignore = self.vault_path / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(".obsidian/workspace*.json\n.paper_wiki_cache/\n", encoding="utf-8")

        self._init_git_if_needed()

    def _run_git(self, args: list[str]) -> bool:
        try:
            subprocess.run(
                ["git", *args],
                cwd=str(self.vault_path),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            return True
        except Exception:
            return False

    def _init_git_if_needed(self) -> None:
        if not (self.vault_path / ".git").exists():
            if self._run_git(["init"]):
                self._run_git(["add", "-A"])
                self._run_git(["commit", "-m", "chore: initialize LLM Wiki Obsidian Vault"])

    def git_snapshot(self, message: str) -> bool:
        self._run_git(["add", "-A"])
        return self._run_git(["commit", "-m", message])

    def list_existing_notes(self) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        for md in sorted(self.notes_dir.glob("*.md"), reverse=True):
            items.append({"note_name": md.stem, "path": str(md.relative_to(self.vault_path))})
        return items

    def list_existing_topics(self) -> list[str]:
        topics: list[str] = []
        for md in sorted(self.wiki_dir.glob("*.md")):
            if md.name != "_Index.md":
                topics.append(md.stem)
        return topics

    def save_analysis_cache(self, paper_id: str, payload: dict[str, Any]) -> None:
        cache_file = self.cache_dir / f"{paper_id}.json"
        cache_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_analysis_cache(self, paper_id: str) -> dict[str, Any] | None:
        cache_file = self.cache_dir / f"{paper_id}.json"
        if not cache_file.exists():
            return None
        return json.loads(cache_file.read_text(encoding="utf-8"))

    def list_cached_papers(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for f in sorted(self.cache_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            if f.name.startswith(("feed_", "radar_")):
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                results.append(
                    {
                        "paper_id": data.get("paper_id", f.stem),
                        "title": data.get("title", f.stem),
                        "one_liner": data.get("analysis", {}).get("one_liner", ""),
                        "recommended_topic": data.get("analysis", {}).get("recommended_topic", ""),
                        "ingested": data.get("ingested", False),
                        "updated_at": data.get("updated_at", ""),
                    }
                )
            except Exception:
                continue
        return results

    @staticmethod
    def _safe_filename(name: str) -> str:
        cleaned = re.sub(r'[\\/:*?"<>|]+', "-", name.strip())
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-")
        return cleaned[:90] or "Untitled"

    def _extract_user_section(self, md_path: Path) -> str:
        if not md_path.exists():
            return f"{USER_SECTION_MARKER}\n\n- （在这里记录你的阅读启发、复现计划或批注，AI 自动更新时不会覆盖此区块）\n"
        text = md_path.read_text(encoding="utf-8")
        idx = text.find(USER_SECTION_MARKER)
        if idx == -1:
            return f"{USER_SECTION_MARKER}\n\n- （在这里记录你的阅读启发、复现计划或批注，AI 自动更新时不会覆盖此区块）\n"
        return text[idx:].rstrip() + "\n"

    def ingest_paper_to_vault(
        self,
        paper_data: dict[str, Any],
        qa_highlights: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Write paper note to 01_Papers/notes/ and incrementally update 02_Wiki/<topic>.md."""
        self.git_snapshot(f"snapshot: before ingesting {paper_data.get('paper_id', 'paper')}")

        analysis = paper_data["analysis"]
        paper_id = paper_data["paper_id"]
        title = paper_data.get("title") or analysis.get("title_zh") or paper_id
        pdf_filename = paper_data["pdf_filename"]
        today = dt.date.today().isoformat()
        year = (paper_data.get("published") or today)[:4]

        note_stem = self._safe_filename(f"{year}-{paper_id}-{analysis.get('short_name') or title[:35]}")
        note_path = self.notes_dir / f"{note_stem}.md"
        preserved_user_section = self._extract_user_section(note_path)

        topic_name = self._safe_filename(analysis.get("recommended_topic") or "LLM-Agent前沿")
        tags = analysis.get("tags") or ["LLM", "Paper"]
        prereqs = analysis.get("prerequisites") or []
        related = analysis.get("related_vault_notes") or []

        lines: list[str] = [
            "---",
            f'title: "{title.replace(chr(34), chr(39))}"',
            f'paper_id: "{paper_id}"',
            f'source: "{paper_data.get("source_url", "")}"',
            f'published: "{paper_data.get("published", "")}"',
            f'date_read: "{today}"',
            f'wiki_topic: "[[02_Wiki/{topic_name}|{topic_name}]]"',
            f'pdf: "[[01_Papers/pdfs/{pdf_filename}]]"',
            "tags:",
            *[f"  - {t.lstrip('#')}" for t in tags],
            "---",
            "",
            f"# {title}",
            "",
            f"> **一句话总结**：{analysis.get('one_liner', '')}",
            f"> **原论文 PDF**：[[01_Papers/pdfs/{pdf_filename}|打开原版 PDF]] | **所属专题**：[[02_Wiki/{topic_name}|{topic_name}]]",
            "",
            "## 1. 背景与痛点",
            f"**研究背景**：{analysis.get('background', '')}",
            "",
            "**核心痛点**：",
            *[f"- {p}" for p in (analysis.get("pain_points") or [])],
            "",
            "## 2. 想要解决的核心问题",
            analysis.get("core_problem", ""),
            "",
        ]

        walkthrough = analysis.get("concrete_walkthrough") or {}
        if walkthrough.get("scenario"):
            lines.append("## 🎬 端到端具象案例走查")
            lines.append(f"> {walkthrough['scenario']}")
            lines.append("")
            for idx_w, w_step in enumerate(walkthrough.get("steps") or [], start=1):
                lines.append(f"{idx_w}. **{w_step.get('actor', '')}**：{w_step.get('action', '')}")
            lines.append("")

        mermaid_code = (analysis.get("mermaid_diagram") or "").strip()
        if mermaid_code:
            lines.extend(["## 🗺️ 核心机制流程图", "```mermaid", mermaid_code, "```", ""])

        lines.extend(
            [
                "## 3. 核心方法详拆",
                analysis.get("method_overview", ""),
                "",
            ]
        )

        asset_rel_paths: dict[str, str] = paper_data.get("asset_rel_paths") or {}

        for idx, step in enumerate(analysis.get("method_steps") or [], start=1):
            page_ref = step.get("page")
            fig_ref = step.get("figure_or_section") or ""
            anchor = f" [[01_Papers/pdfs/{pdf_filename}#page={page_ref}|p.{page_ref} {fig_ref}]]" if page_ref else ""
            lines.append(f"### 3.{idx} {step.get('title', '步骤')}{anchor}")
            if step.get("intuition"):
                lines.append(f"> **一句话直觉**：{step['intuition']}")
            if step.get("key_points"):
                for kp in step["key_points"]:
                    lines.append(f"- {kp}")
            elif step.get("detail"):
                lines.append(step.get("detail", ""))
            if step.get("why_it_works"):
                lines.append(f"- **💡 设计动机**：{step['why_it_works']}")
            if page_ref and str(page_ref) in asset_rel_paths:
                lines.append(f"![[{asset_rel_paths[str(page_ref)]}]]")
            lines.append("")

        lines.extend(
            [
                "## 4. 实验设置与核心结论",
                f"**实验与基准**：{analysis.get('experiment_setup', '')}",
                "",
                "**关键结果**：",
                *[
                    f"- {r.get('finding', r) if isinstance(r, dict) else r}"
                    + (
                        f" ([[01_Papers/pdfs/{pdf_filename}#page={r['page']}|p.{r['page']}]])"
                        if isinstance(r, dict) and r.get("page")
                        else ""
                    )
                    for r in (analysis.get("key_results") or [])
                ],
                "",
                f"**核心结论**：{analysis.get('conclusion', '')}",
                "",
                "## 5. 局限性与工程/科研红旗 (Limitations & Red Flags)",
                *[f"- ⚠️ {lim}" for lim in (analysis.get("limitations_and_red_flags") or [])],
                "",
                f"**工程落地评估**：{analysis.get('engineering_takeaway', '')}",
                "",
                "## 6. 知识链条与关联",
                "- **前置概念/经典工作**："
                + (", ".join(f"[[02_Wiki/Concepts/{self._safe_filename(c)}|{c}]]" for c in prereqs) or "无"),
                "- **关联库内论文**："
                + (", ".join(f"[[01_Papers/notes/{r}|{r}]]" for r in related) or "暂无（随着阅读积累自动关联）"),
                "",
            ]
        )

        if qa_highlights:
            lines.append("## 7. 阅读时的划词问答精华")
            for qa in qa_highlights:
                lines.append(f"> **Q**: {qa.get('question', '')}")
                lines.append(f"> **A**: {qa.get('answer', '')}")
                lines.append("")

        lines.append(preserved_user_section)
        note_path.write_text("\n".join(lines), encoding="utf-8")

        # Incrementally update topic wiki page using strict Schema
        wiki_path = self._update_topic_wiki(
            topic_name=topic_name,
            note_stem=note_stem,
            year=year,
            analysis=analysis,
        )
        self._update_index_moc(topic_name=topic_name, note_stem=note_stem, today=today)

        self.git_snapshot(f"feat(wiki): ingest {note_stem} into {topic_name}")

        return {
            "note_path": str(note_path.relative_to(self.vault_path)),
            "wiki_path": str(wiki_path.relative_to(self.vault_path)),
            "topic_name": topic_name,
            "note_stem": note_stem,
        }

    def _update_topic_wiki(
        self,
        topic_name: str,
        note_stem: str,
        year: str,
        analysis: dict[str, Any],
    ) -> Path:
        wiki_path = self.wiki_dir / f"{topic_name}.md"
        preserved_user_section = self._extract_user_section(wiki_path)

        if not wiki_path.exists():
            wiki_path.write_text(
                f"# 📚 {topic_name}\n\n"
                f"> 返回 [[02_Wiki/_Index|全局知识地图]]\n\n"
                f"## 演进时间线\n"
                f"<!-- TIMELINE_START -->\n"
                f"<!-- TIMELINE_END -->\n\n"
                f"## 方法与方案对比表\n"
                f"| 论文 | 场景/痛点 | 核心方法 | 关键结论 | 局限/红旗 |\n"
                f"| --- | --- | --- | --- | --- |\n"
                f"<!-- TABLE_ROWS -->\n\n"
                f"## 当前开放问题与趋势观察\n"
                f"<!-- OPEN_PROBLEMS_START -->\n"
                f"<!-- OPEN_PROBLEMS_END -->\n\n"
                f"{preserved_user_section}",
                encoding="utf-8",
            )

        content = wiki_path.read_text(encoding="utf-8")
        # Strip user section temporarily so edits never touch it
        user_idx = content.find(USER_SECTION_MARKER)
        ai_part = content[:user_idx].rstrip() if user_idx != -1 else content.rstrip()

        note_link = f"[[01_Papers/notes/{note_stem}|{analysis.get('short_name') or note_stem}]]"

        def _esc(val: str) -> str:
            return re.sub(r"[\r\n|]+", " ", (val or "").strip())[:120]

        # 1. Append to timeline if not present
        if note_stem not in ai_part:
            timeline_entry = f"- **{year}** · {note_link}：{_esc(analysis.get('one_liner', ''))}"
            ai_part = ai_part.replace(
                "<!-- TIMELINE_END -->",
                f"{timeline_entry}\n<!-- TIMELINE_END -->",
            )

            # 2. Append row to comparison table
            pain = _esc((analysis.get("pain_points") or [""])[0])
            method_short = _esc(analysis.get("method_overview", ""))
            result_short = _esc(analysis.get("conclusion", ""))
            lim_short = _esc((analysis.get("limitations_and_red_flags") or [""])[0])
            row = f"| {note_link} | {pain} | {method_short} | {result_short} | {lim_short} |"
            ai_part = ai_part.replace("<!-- TABLE_ROWS -->", f"{row}\n<!-- TABLE_ROWS -->")

            # 3. Add open problem hint
            if lim_short:
                open_entry = f"- （来自 {note_link}）{lim_short}"
                ai_part = ai_part.replace(
                    "<!-- OPEN_PROBLEMS_END -->",
                    f"{open_entry}\n<!-- OPEN_PROBLEMS_END -->",
                )

        wiki_path.write_text(f"{ai_part}\n\n{preserved_user_section}", encoding="utf-8")
        return wiki_path

    def _update_index_moc(self, topic_name: str, note_stem: str, today: str) -> None:
        index_file = self.wiki_dir / "_Index.md"
        text = index_file.read_text(encoding="utf-8")

        topic_line = f"- [[02_Wiki/{topic_name}|{topic_name}]]"
        if topic_line not in text:
            text = text.replace(
                "- 暂无收录主题，精读第一篇论文并点击「收录进 Obsidian Wiki」后自动生成。\n",
                "",
            )
            text = text.replace("<!-- TOPICS_END -->", f"{topic_line}\n<!-- TOPICS_END -->")

        recent_line = f"- {today} · [[01_Papers/notes/{note_stem}|{note_stem}]] → [[02_Wiki/{topic_name}|{topic_name}]]"
        if note_stem not in text:
            text = text.replace("<!-- RECENT_START -->\n", f"<!-- RECENT_START -->\n{recent_line}\n")

        index_file.write_text(text, encoding="utf-8")

    def save_concept_card(self, concept_name: str, markdown_body: str) -> str:
        safe = self._safe_filename(concept_name)
        concept_path = self.concepts_dir / f"{safe}.md"
        concept_path.write_text(
            f"---\ntitle: \"{concept_name}\"\ntype: concept\n---\n\n# 💡 {concept_name}\n\n{markdown_body.strip()}\n",
            encoding="utf-8",
        )
        self.git_snapshot(f"feat(concept): add concept card {safe}")
        return str(concept_path.relative_to(self.vault_path))
