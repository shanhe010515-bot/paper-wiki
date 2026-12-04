from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.config import settings
from backend.llm_client import extract_json_object, llm_client
from backend.pdf_parser import ParsedPaper


ANALYZE_SYSTEM_PROMPT = """你是一位精通 LLM、Agent、LLM 安全与 Agent 安全的前沿研究员兼资深系统架构师。
你的任务是将一篇学术论文拆解为「零阅读疲劳、图文并茂、一眼看懂核心机制、且可直接对照原 PDF 核验」的结构化精读报告。

核心原则：
1. **费曼说人话原则（最最重要！）**：把读者当成聪明的跨领域工程师，**绝不堆砌生硬学术黑话和裸公式符号**（严禁直接甩出 `zt`、`QLLM(π|zt,g,K)`、`观测似然`、`序数代理` 这种让人看不懂的翻译腔）。凡是必须提到的英文缩写或专有名词（如 EFE、KL散度、Rollout），**必须紧跟括号用大白话解释它干嘛用的**（例如：`EFE（预期自由能，说白了就是给每个行动方案打分：既看稳不稳，也看能不能探出新情报）`）。
2. 先识别论文类型（评测基准 / 攻防方法 / 系统架构 / 算法与训练），再按该类型最核心的关注点拆解，不要生搬硬套。
3. 拒绝一大段密密麻麻的纯文字！每个方法步骤必须拆成 2~4 条**通俗易懂、像给朋友讲课一样**的要点（key_points）+ 一句话直觉（intuition，最好带一个生活类比），并给出一个「端到端具象案例走查（concrete_walkthrough）」让读者像看电影一样走通全流程。
4. 自动生成一张简洁合法的竖向 Mermaid 流程图（优先使用 flowchart TD，适配阅读栏宽度）：节点文字必须用双引号包裹（如 A["用户输入良性请求"] --> B["MCP Host 加载工具描述"]），不要使用 HTML 标签，节点控制在 5~8 个。
5. 每个方法步骤与关键实验结果，必须绑定准确的原文页码 `page`（整数，对应 `[Page N]`）以及章节/图号 `figure_or_section`，绝不编造页码或数据。
6. 保持批判性视角：指出真实局限、前提假设、实验盲区或落地成本。
7. 严格只输出合法的 JSON 对象，不要包含任何额外的说明文字。"""


async def analyze_paper(
    parsed: ParsedPaper,
    vault_path: Path,
    existing_topics: list[str],
    existing_notes: list[str],
) -> dict[str, Any]:
    profile = settings.profile
    perspective = profile.get("reader_perspective", "科研与工程两者兼顾")
    default_topics = profile.get("default_wiki_topics", [])
    merged_topics = list(dict.fromkeys([*existing_topics, *default_topics]))

    user_prompt = f"""请按以下读者视角精读这篇论文，并输出严格 JSON：

【读者视角】
{perspective}

【当前 Obsidian Wiki 已有主题页（优先归类到其中最贴切的一个，若都不贴切可提议一个简洁的新主题名）】
{merged_topics}

【当前 Vault 已收录论文列表（若本论文与其中某些论文强相关，请在 related_vault_notes 中填入它们的准确文件名）】
{existing_notes[:40]}

【论文元信息】
- 标题: {parsed.title}
- 作者: {", ".join(parsed.authors[:8]) if parsed.authors else "未知"}
- 页数: {parsed.num_pages}
- 已附带渲染截图的关键页码: {parsed.key_figure_pages}

【必须严格遵守的 JSON Schema】
{{
  "paper_type": "评测基准 (Benchmark) / 攻防方法 (Attack-Defense) / Agent系统架构 / 算法与训练机制（四选一）",
  "short_name": "2~5个词的英文或中英简称，如 MCPTox-Tool-Poisoning",
  "title_zh": "论文中文译名",
  "one_liner": "一句话讲透这篇论文到底干了什么、最核心的突破是什么（40字以内）",
  "feynman_story": "【最重要！彻底说人话的故事版精讲，300~500字】完全抛弃学术翻译腔，像聪明朋友面对面聊天一样，用一个贯穿全篇的生动生活大比喻（比如开公司接单、筛子+调音台、大脑分泌多巴胺、餐厅后厨分工等）分 3 个小标题讲透这篇论文：\n1. 先看以前的做法有什么小毛病？（用比喻点破为什么死板/不好用）\n2. 这篇论文抄了什么灵感/核心招数？（用生活类比把最难的专有名词讲成大白话）\n3. 具体怎么改的？（用比喻讲清动了哪一两刀，绝不堆砌未解释的公式符号）",
  "plain_scenario": "大白话真实场景引入：用1~2句贴近现实的具象场景讲清，如果没有这篇论文，实际系统/用户会遇到什么具体麻烦（拒绝学术腔）",
  "prerequisites": [
    {{"term": "前置核心概念1", "explain": "1句大白话解释它是什么（25字以内）"}},
    {{"term": "前置核心概念2", "explain": "1句大白话解释它是什么（25字以内）"}}
  ],
  "aha_moment": "本文最核心的1个灵感/关键洞察（作者发现了什么别人忽略的规律，才想到这个破局招数）",
  "old_vs_new": {{
    "old_way": "以前大家普遍怎么干（1句大白话）",
    "bottleneck": "旧做法到底卡死在哪（1句直指要害）",
    "new_way": "本文具体动了哪一刀破局（1句讲清核心改动）"
  }},
  "paper_impact": "整篇论文的特点与真正帮助了什么：用2句大白话讲透这篇论文的独特气质，以及它到底帮科研人员或工程师省了什么事、推动了什么进步",
  "strengths": [
    "核心优点 1（具体亮点，如低成本/无需训练/理论完备）",
    "核心优点 2",
    "核心优点 3"
  ],
  "reproduction_notes": [
    "虚拟复现/工程落地关键点 1（如果自己写代码复现，最核心的难点或依赖在哪）",
    "避坑点 2"
  ],
  "recommended_topic": "最适合归入的 Wiki 主题名（尽量复用上面列表中的主题）",
  "tags": ["Agent安全", "MCP", "ToolPoisoning"],
  "background": "2~3 句精炼背景：当前处于什么阶段、为什么现在重要",
  "pain_points": [
    "痛点 1（简洁一两句话）",
    "痛点 2（简洁一两句话）"
  ],
  "core_problem": "本文明确想要解决的核心科学/工程问题（1~2 句）",
  "concrete_walkthrough": {{
    "scenario": "用一句大白话描述这个端到端具体例子（如：用户只想新建一个普通文件，Agent 却偷偷读了 SSH 私钥）",
    "page": 2,
    "steps": [
      {{"actor": "攻击者 / 输入", "action": "具体做了什么或输入了什么原文示例"}},
      {{"actor": "系统 / 模型内部", "action": "上下文里发生了什么变化、模型为什么上当/如何推理"}},
      {{"actor": "最终输出 / 后果", "action": "具体产生了什么工具调用、输出或防御拦截结果"}}
    ]
  }},
  "mermaid_diagram": "flowchart LR\\n  A[\\"步骤1\\"] --> B[\\"步骤2\\"]",
  "method_overview": "用 2 句话概括整体方法或基准构建思路",
  "method_steps": [
    {{
      "title": "模块/步骤名称（简洁明确）",
      "page": 4,
      "figure_or_section": "Sec 3.2 / Fig 2",
      "intuition": "一句话直觉：用通俗的话说清这一步本质在干嘛",
      "key_points": [
        "核心机制要点 1（精准、具体，不含糊，单条控制在 60 字以内）",
        "核心机制要点 2（含具体输入输出、公式含义或设计约束）",
        "核心机制要点 3（如适用）"
      ],
      "why_it_works": "为什么这样设计有效？相比传统做法巧在哪里？（1~2 句）"
    }}
  ],
  "experiment_setup": "简洁列出：模型/系统、数据集/环境、对比基线、核心指标",
  "key_results": [
    {{
      "finding": "带具体数字的关键实验发现（单条简洁有力）",
      "page": 6
    }}
  ],
  "conclusion": "核心结论与启发（2~3 句）",
  "limitations_and_red_flags": [
    "【标签】批判性局限/红旗 1（简洁直击要害）",
    "【标签】批判性局限/红旗 2"
  ],
  "engineering_takeaway": "从工程落地角度：最值得直接复用的 1~2 个模块、大致成本/延迟、以及不建议照搬的部分",
  "prerequisites": ["前置核心概念或经典论文名 1", "前置核心概念 2"],
  "related_vault_notes": []
}}

【论文全文（带页码标记）】
{parsed.combined_text(max_chars=52000)}
"""

    image_paths = [vault_path / rel for rel in parsed.asset_rel_paths.values()]
    raw = await llm_client.chat(
        system_prompt=ANALYZE_SYSTEM_PROMPT,
        user_text=user_prompt,
        image_paths=image_paths,
        temperature=0.2,
        session_id=f"paper-{parsed.paper_id}",
    )
    return extract_json_object(raw)


async def deep_dive_step(
    paper_data: dict[str, Any],
    step_title: str,
    step_page: int | None,
    step_summary: str,
) -> str:
    """On-demand deep dive for a single method step with intuitive analogy + raw page breakdown."""
    system_prompt = (
        "你是一位擅长把硬核论文讲透的 AI 导师。读者觉得某个方法步骤还想再彻底搞懂，请你用清晰的 Markdown 分三段展开：\n"
        "1. **通俗类比**（用生活或常见软件工程场景打个比方，10 秒建立直觉）；\n"
        "2. **底层细节 / 公式与数据流逐项拆解**（紧扣原文，讲清每一步输入输出、符号含义或关键边界条件，绝不敷衍）；\n"
        "3. **最容易理解错的坑 / 关键追问**（点出 1~2 个读者容易混淆的细节）。\n"
        "控制精炼易读，多用小标题和要点，不要写长篇大论。"
    )
    pages = paper_data.get("pages_text") or {}
    context_pages: list[str] = []
    if step_page:
        for p in [step_page - 1, step_page, step_page + 1]:
            if str(p) in pages:
                context_pages.append(f"--- [Page {p}] ---\n{pages[str(p)][:3500]}")
    raw_context = "\n\n".join(context_pages) or "（无对应页码原文）"

    user_prompt = f"""论文：{paper_data.get('title', '')}
读者想深挖的步骤：{step_title}（对应页码：p.{step_page or '未知'}）
当前简版概括：{step_summary}

【相关页码原文】
{raw_context}
"""
    return await llm_client.chat(
        system_prompt=system_prompt,
        user_text=user_prompt,
        temperature=0.25,
        session_id=f"paper-{paper_data.get('paper_id', 'deepdive')}",
    )


async def ask_paper_question(
    paper_data: dict[str, Any],
    question: str,
    selected_text: str = "",
    current_page: int | None = None,
) -> str:
    system_prompt = (
        "你是一位正在陪读者精读论文的 AI 导师（精通 LLM、Agent 与安全）。"
        "请基于论文原文与精读上下文，直接、清晰、深入地回答读者的问题。"
        "如果涉及公式或机制，请用直白类比 + 准确技术细节解释；尽量指出对应的页码 `[p.N]`。"
    )
    page_snippet = ""
    pages = paper_data.get("pages_text") or {}
    if current_page and str(current_page) in pages:
        page_snippet = f"\n【当前正在阅读的第 {current_page} 页原文】\n{pages[str(current_page)][:4000]}\n"

    analysis = paper_data.get("analysis") or {}
    user_prompt = f"""论文标题：{paper_data.get('title', '')}
一句话总结：{analysis.get('one_liner', '')}
方法概览：{analysis.get('method_overview', '')}
{page_snippet}
【读者划选的原文片段】
{selected_text or '（未划选特定文本，针对整篇论文提问）'}

【读者的问题】
{question}
"""
    return await llm_client.chat(
        system_prompt=system_prompt,
        user_text=user_prompt,
        temperature=0.3,
        session_id=f"paper-{paper_data.get('paper_id', 'qa')}",
    )


async def generate_concept_card(concept_name: str, context_paper_title: str = "") -> str:
    system_prompt = (
        "你正在为读者的 Obsidian LLM Wiki 生成一张精炼的「前置概念卡」（Markdown 格式）。"
        "控制在一屏内读完（300~450字），包含：1. 一句话定义 2. 核心原理/直觉 3. 在 LLM/Agent/安全领域为什么重要 4. 代表工作。"
    )
    user_prompt = f"请为概念/经典工作「{concept_name}」生成 Obsidian 概念卡。（触发自正在阅读的论文：{context_paper_title or '前沿论文'}）"
    return await llm_client.chat(
        system_prompt=system_prompt,
        user_text=user_prompt,
        temperature=0.3,
        session_id=f"concept-{concept_name[:32]}",
    )


async def explain_pdf_selection(
    paper_data: dict[str, Any],
    selected_text: str,
    mode: str = "explain",
    current_page: int | None = None,
) -> str:
    """Instant explanation or academic translation for text/formulas highlighted in the PDF pane."""
    snippet = selected_text.strip()[:2500]
    if mode == "translate":
        sys_prompt = (
            "你是精通计算机与 AI 论文的学术翻译专家。请将读者在 PDF 中划选的英文段落或公式说明，"
            "精准、自然地翻译为专业中文（保留核心英文专有名词，必要时用括号补充直觉说明）。直接输出译文，不要寒暄。"
        )
    else:
        sys_prompt = (
            "你是陪读者精读论文的 AI 导师。读者在 PDF 原文中划选了一段文字或公式。"
            "请用最直白、高信息密度的中文（150~300字）拆解：1）这段话/公式到底在说什么；2）它在整篇论文里起什么作用。直接输出，不要寒暄。"
        )
    analysis = paper_data.get("analysis") or {}
    user_prompt = (
        f"论文：{paper_data.get('title', '')}\n"
        f"核心主旨：{analysis.get('one_liner', '')}\n"
        f"页码：第 {current_page or '?'} 页\n\n"
        f"【读者划选内容】\n{snippet}"
    )
    return await llm_client.chat(
        system_prompt=sys_prompt,
        user_text=user_prompt,
        temperature=0.2,
        session_id=f"sel-{paper_data.get('paper_id', 'pdf')}",
    )


async def compare_papers(papers_data: list[dict[str, Any]]) -> str:
    """Generate a structured multi-paper comparison matrix & synthesis in Markdown."""
    blocks: list[str] = []
    for i, p in enumerate(papers_data[:4], 1):
        a = p.get("analysis") or {}
        steps = "; ".join(s.get("title", "") for s in (a.get("method_steps") or [])[:4])
        lims = "; ".join((a.get("limitations_and_red_flags") or [])[:3])
        blocks.append(
            f"### 论文 {i}：{a.get('title_zh') or p.get('title')} ({p.get('paper_id')})\n"
            f"- 英文标题：{p.get('title', '')}\n"
            f"- 专题：{a.get('recommended_topic', '')}\n"
            f"- 一句话核心：{a.get('one_liner', '')}\n"
            f"- 核心问题：{a.get('core_problem', '')}\n"
            f"- 方法框架：{a.get('method_overview', '')} | 关键步骤：{steps}\n"
            f"- 核心结论：{a.get('conclusion', '')}\n"
            f"- 局限性：{lims}\n"
            f"- 工程落地：{a.get('engineering_takeaway', '')}"
        )
    sys_prompt = (
        "你是资深 AI 科研架构师。请对用户选中的多篇论文输出一份高信息密度的中文横向对比报告（Markdown 格式），包含：\n"
        "1. **核心维度对比表**（Markdown 表格：论文 / 核心假设 / 核心机制差异 / 关键结果 / 主要局限 / 最佳适用场景）\n"
        "2. **技术路线演进与分歧**（3~4 条直击本质的对比洞察）\n"
        "3. **选型与落地建议**（什么场景选哪篇，哪些思路可以组合借鉴）\n"
        "要求客观犀利、杜绝空话。"
    )
    return await llm_client.chat(
        system_prompt=sys_prompt,
        user_text="\n\n".join(blocks),
        temperature=0.25,
        session_id=f"cmp-{'-'.join(p.get('paper_id', '')[:8] for p in papers_data[:4])}",
    )
