from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import edge_tts


DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"


def _clean_for_speech(text: str) -> str:
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", text or "")
    s = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[`#*<>]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def build_audio_script(paper_data: dict[str, Any]) -> str:
    """Build a natural, zero-LLM-cost 2~3 minute spoken Chinese briefing directly from the structured analysis."""
    a = paper_data.get("analysis") or {}
    title = _clean_for_speech(a.get("title_zh") or paper_data.get("title") or "这篇论文")
    one_liner = _clean_for_speech(a.get("one_liner") or "")
    background = _clean_for_speech(a.get("background") or "")
    core_problem = _clean_for_speech(a.get("core_problem") or "")
    method_overview = _clean_for_speech(a.get("method_overview") or "")
    conclusion = _clean_for_speech(a.get("conclusion") or "")
    eng = _clean_for_speech(a.get("engineering_takeaway") or "")

    parts: list[str] = [
        f"欢迎收听 Paper Wiki 论文导读。今天带你精读的是：{title}。",
    ]
    if one_liner:
        parts.append(f"先用一句话概括核心突破：{one_liner}。")

    if background or core_problem:
        parts.append(f"首先看研究背景和痛点。{background} 本文最核心想解决的问题是：{core_problem}。")

    wt = a.get("concrete_walkthrough") or {}
    if wt.get("scenario"):
        parts.append(f"举一个直观例子帮助你秒懂：{_clean_for_speech(wt['scenario'])}。")

    if method_overview:
        parts.append(f"接下来是核心方法。整体思路是：{method_overview}。")

    steps = a.get("method_steps") or []
    for idx, step in enumerate(steps[:5], start=1):
        st = _clean_for_speech(step.get("title") or "")
        intuition = _clean_for_speech(step.get("intuition") or "")
        detail = intuition or _clean_for_speech("，".join((step.get("key_points") or [])[:2]) or step.get("detail") or "")
        if st and detail:
            parts.append(f"第{idx}步，{st}。{detail}。")

    results = a.get("key_results") or []
    if results:
        top_findings = [
            _clean_for_speech(r.get("finding", "") if isinstance(r, dict) else str(r))
            for r in results[:3]
        ]
        parts.append("在实验结果方面，最关键的发现包括：" + "；".join(f for f in top_findings if f) + "。")

    if conclusion:
        parts.append(f"论文的核心结论是：{conclusion}。")

    lims = a.get("limitations_and_red_flags") or []
    if lims:
        parts.append(f"不过也要注意局限性：{_clean_for_speech(lims[0])}。")

    if eng:
        parts.append(f"最后从工程落地角度看：{eng}。")

    parts.append("以上就是这篇论文的语音导读，打开双栏界面可以随时对照原版 PDF 查看架构图与公式细节。")
    return "\n".join(parts)


async def generate_paper_audio(paper_data: dict[str, Any], vault_path: Path, voice: str = DEFAULT_VOICE) -> Path:
    """Synthesize a crisp MP3 briefing using free Microsoft Neural TTS (cached locally)."""
    paper_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(paper_data.get("paper_id") or "paper"))
    audio_dir = vault_path / ".paper_wiki_cache" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    mp3_path = audio_dir / f"{paper_id}.mp3"

    if mp3_path.exists() and mp3_path.stat().st_size > 4096:
        return mp3_path

    script = build_audio_script(paper_data)
    comm = edge_tts.Communicate(script, voice=voice, rate="+8%")
    await comm.save(str(mp3_path))
    return mp3_path
