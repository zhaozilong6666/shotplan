"""会话记忆缺口量化：不写记忆代码，先量它值多少。

现有追问层只看得见「当前这一句 + 当前 brief」。真实多轮对话里大量话术
靠回指成立：「那家太贵了，换个便宜点的」——「那家」指上一轮提到的酒店，
脱离历史这句话解析不了。intelligence-roadmap 把「会话记忆」列为未完成项，
但至今没有任何实验量过：**真实语料里到底有多少句是上下文依赖的？**

本探针在 CrossWOZ 真实对话上回答这个问题，全程不调模型（规则路径确定性）。
第一版把「回指提问」（这家店什么时间营业？）也计入了缺口——那是错的：
对前文实体的提问拒答本来就是对的，记忆帮不上忙。修正后只算回指修改指令。

用法：
    python -m evals.memory_probe --corpus var/crosswoz/test.json --write
    python -m evals.memory_probe --corpus var/crosswoz/test.json --check

语料与快照：完整语料 `var/crosswoz/test.json`（39MB）不进仓库。但 `probe()` 只读
每段对话 `messages` 里 `role == "usr"`、strip 后非空且 <= MAX_CHARS 的 content，
其余字段一概不读。仓库因此保存这份投影 `evals/memory_probe_crosswoz_turns.json`
（与完整语料同结构、只含上述话术）：本机有完整语料时用完整语料，没有时（CI 的
干净 checkout）自动退回快照。两者对 `probe()` 是等价输入，重算结果逐字节相同；
门禁不是跳过，而是用等价输入照常重算。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.followup import apply_followup  # noqa: E402

DEFAULT_CORPUS = REPO_ROOT / "var" / "crosswoz" / "test.json"
DEFAULT_REPORT = REPO_ROOT / "docs" / "memory-probe-2026-12-15.md"
SNAPSHOT_CORPUS = REPO_ROOT / "evals" / "memory_probe_crosswoz_turns.json"

MAX_CHARS = 25

# 回指/省略标记：出现它们且句中无数字时，值只能来自历史。
ANAPHORA_MARKERS = (
    "那家", "这家", "那里", "这里", "那边", "这边",
    "刚才", "刚刚", "之前", "上面", "也就是", "继续",
    "还是", "它", "它们",
)

# 疑问标记：这些句是对前文实体的提问，拒答本来就是对的——
# 记忆帮不上忙，因为表单本来就不该变。意图分流已把它们判为 question。
QUESTION_MARKERS = (
    "吗", "呢", "什么", "哪", "多少", "有没有", "能不能",
    "可不可以", "是不是", "怎么样", "如何", "呀", "啊",
)

# 修改动词/指令结构：回指 + 这些词，才构成「需要记忆的修改指令」。
MODIFICATION_MARKERS = (
    "换", "改", "调", "加", "减", "要", "定", "选",
    "还是", "再", "也", "更", "吧",
)

# 历史里出现这些词，回指对象才可能绑定得上（地点类为主）。
LOCATION_WORDS = (
    "酒店", "宾馆", "旅馆", "景点", "博物馆", "公园", "故宫",
    "塔", "街", "大厦", "中心", "馆", "园", "宫",
)


def classify(text: str) -> str:
    """四类：自足 / 回指提问 / 回指修改 / 回指存疑。

    判据刻意保守：
    - 自足：含数字（值自带）或显式字段词；
    - 回指提问：有回指词、无数字、且是问句——对前文实体的提问，
      拒答本来就是对的，记忆帮不上忙；
    - 回指修改：有回指词、无数字、非问句、带修改动词——
      这才是「离了历史就解析不了」的句子，记忆缺口的正主；
    - 回指存疑：回指但既非问句也无修改动词，无法判定，不冒充缺口。
    """
    has_number = any(ch.isdigit() for ch in text)
    has_anaphora = any(m in text for m in ANAPHORA_MARKERS)
    if not has_anaphora or has_number:
        return "self_contained"
    if any(m in text for m in QUESTION_MARKERS):
        return "context_question"
    if any(m in text for m in MODIFICATION_MARKERS):
        return "context_modification"
    return "context_unclear"


def history_resolvable(turns: list[str], idx: int) -> bool:
    """更早的用户话术里有没有回指对象可绑定的实体（地点类词）。"""
    earlier = "".join(turns[:idx])
    return any(w in earlier for w in LOCATION_WORDS)


def probe(corpus: Path) -> dict[str, Any]:
    data = json.loads(corpus.read_text(encoding="utf-8"))
    stats = Counter()
    dropped: list[dict[str, Any]] = []
    misread: list[dict[str, Any]] = []
    unclear: list[dict[str, Any]] = []
    per_dialogue = 0

    for dialog in data.values():
        turns = [
            str(m.get("content") or "").strip()
            for m in dialog.get("messages", [])
            if m.get("role") == "usr"
            and str(m.get("content") or "").strip()
            and len(str(m.get("content") or "").strip()) <= MAX_CHARS
        ]
        if not turns:
            continue
        per_dialogue += 1
        request = PlanRequest(
            city="xian", hours=6, budget_cny=1500, styles=["tang"], preferences=[]
        )
        for idx, text in enumerate(turns):
            kind = classify(text)
            stats[f"{kind}_total"] += 1
            result = apply_followup(request, text)
            if result.recognized:
                stats[f"{kind}_recognized"] += 1
                if kind == "context_modification":
                    misread.append(
                        {"dialogue_turn": idx, "text": text,
                         "changes": result.changes[:2]}
                    )
                request = result.request
            else:
                if kind == "context_modification" and history_resolvable(turns, idx):
                    dropped.append(
                        {"dialogue_turn": idx, "text": text,
                         "earlier": [t for t in turns[:idx] if t][-1:]}
                    )
                elif kind == "context_unclear":
                    unclear.append({"dialogue_turn": idx, "text": text})

    total = sum(stats[f"{k}_total"] for k in (
        "self_contained", "context_question",
        "context_modification", "context_unclear",
    ))
    self_total = stats["self_contained_total"]
    question_total = stats["context_question_total"]
    mod_total = stats["context_modification_total"]
    unclear_total = stats["context_unclear_total"]

    def rate(num: int, den: int) -> str:
        return f"{num / den * 100:.1f}%" if den else "—"

    return {
        "dialogues": per_dialogue,
        "total": total,
        "self_total": self_total,
        "question_total": question_total,
        "mod_total": mod_total,
        "unclear_total": unclear_total,
        "self_recognized": stats["self_contained_recognized"],
        "question_recognized": stats["context_question_recognized"],
        "mod_recognized": stats["context_modification_recognized"],
        "self_rate": rate(stats["self_contained_recognized"], self_total),
        "question_rate": rate(stats["context_question_recognized"], question_total),
        "mod_rate": rate(stats["context_modification_recognized"], mod_total),
        "dropped_history_resolvable": len(dropped),
        "dropped_share": rate(len(dropped), total),
        "dropped": dropped[:15],
        "misread": misread[:10],
        "unclear": unclear[:10],
    }


def project_corpus(corpus: Path) -> dict[str, Any]:
    """完整 CrossWOZ → `probe()` 真正读到的字段的投影（同结构）。

    只保留每段对话里 `role == "usr"`、strip 后非空且 <= MAX_CHARS 的 content；
    空对话（一条话术都没有）probe() 本来就跳过，投影里也不留。
    """
    data = json.loads(corpus.read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for dialogue_id, dialog in data.items():
        messages = [
            {"role": "usr", "content": str(m.get("content") or "").strip()}
            for m in dialog.get("messages", [])
            if m.get("role") == "usr"
            and str(m.get("content") or "").strip()
            and len(str(m.get("content") or "").strip()) <= MAX_CHARS
        ]
        if messages:
            out[dialogue_id] = {"messages": messages}
    return out


def render(result: dict[str, Any]) -> str:
    lines = [
        "# 会话记忆缺口：真实多轮话术的上下文依赖率",
        "",
        f"- 语料：CrossWOZ test.json，**{result['dialogues']}** 段对话、"
        f"**{result['total']}** 条 ≤{MAX_CHARS} 字用户话术",
        "- 工具：`evals/memory_probe.py`（规则路径，不调模型，结果可复现）",
        "- 问题：intelligence-roadmap 把「会话记忆」列为未完成项，"
        "但此前没有实验量过真实语料的上下文依赖率",
        "",
        "## 四类话术的识别率",
        "",
        "| 类型 | 条数 | 识别数 | 识别率 |",
        "| --- | ---: | ---: | ---: |",
        f"| 自足（含数字或显式字段词） | {result['self_total']} | "
        f"{result['self_recognized']} | {result['self_rate']} |",
        f"| 回指提问（对前文实体的提问） | {result['question_total']} | "
        f"{result['question_recognized']} | {result['question_rate']} |",
        f"| **回指修改（离了历史就解析不了）** | {result['mod_total']} | "
        f"{result['mod_recognized']} | **{result['mod_rate']}** |",
        f"| 回指存疑（无法判定） | {result['unclear_total']} | — | — |",
        "",
        "分类判据刻意保守。第一版把回指提问也计入缺口（314 条），"
        "读样例发现那是错的：对前文实体的提问拒答本来就是对的，"
        "记忆帮不上忙——意图分流已把它们判为 question。缺口只该算回指修改。",
        "",
        "## 记忆缺口下界",
        "",
        f"- 回指修改且被拒答、但更早话术里存在可绑定实体的句数："
        f"**{result['dropped_history_resolvable']}**"
        f"（占全部话术 **{result['dropped_share']}**）",
        "- 这是下界：没有记忆，这些句必然丢掉；有记忆，它们至少有机会被解析。"
        "拒答本身是正确行为（说不清就不猜），所以这不是 bug 计数，"
        "而是「记忆能挽回多少」的计量。",
        "",
    ]
    if result["dropped"]:
        lines += ["### 被拒答但历史可解（样例）", ""]
        for item in result["dropped"]:
            earlier = item["earlier"][0] if item["earlier"] else "（无）"
            lines.append(
                f"- 第 {item['dialogue_turn']} 轮「{item['text']}」"
                f"—— 前文：「{earlier}」"
            )
        lines.append("")
    if result["misread"]:
        lines += [
            "### 回指修改却仍被识别（样例）",
            "",
            "这些句被规则层解析了，值得逐条看是不是瞎猜：",
            "",
        ]
        for item in result["misread"]:
            lines.append(
                f"- 「{item['text']}」→ {'；'.join(item['changes']) or '（无变更）'}"
            )
        lines.append("")
    if result["unclear"]:
        lines += [
            "### 回指存疑（样例，既不算缺口也不算误触发）",
            "",
        ]
        for item in result["unclear"][:8]:
            lines.append(f"- 「{item['text']}」")
        lines.append("")
    lines += [
        "## 口径",
        "",
        "- 会话内 brief 随识别结果累积演进，模拟真实会话状态；",
        "- 识别 = `apply_followup` 判定这句话是修改指令；拒答 = 判定不是，"
        "属于正确行为；",
        "- 本探针只量缺口，不实现记忆。实现与否由数字决定："
        "若回指修改率与缺口都接近 0，记忆投入应让位于别的方向。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="会话记忆缺口量化（不调模型）")
    parser.add_argument(
        "--corpus", type=Path, default=None,
        help="完整 CrossWOZ 语料；缺省用 var/crosswoz/test.json，不存在则退回仓库快照",
    )
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--write-snapshot", action="store_true",
        help="把语料投影成仓库快照 evals/memory_probe_crosswoz_turns.json",
    )
    args = parser.parse_args(argv)

    corpus = args.corpus
    if corpus is None:
        if DEFAULT_CORPUS.exists():
            corpus = DEFAULT_CORPUS
        else:
            corpus = SNAPSHOT_CORPUS
            print(
                f"完整语料不存在，改用仓库快照重算："
                f"{SNAPSHOT_CORPUS.relative_to(REPO_ROOT)}",
                file=sys.stderr,
            )
    if not corpus.exists():
        print(f"语料不存在：{corpus}", file=sys.stderr)
        print("先获取 CrossWOZ：https://raw.githubusercontent.com/thu-coai/"
              "CrossWOZ/master/data/crosswoz/test.json.zip", file=sys.stderr)
        return 2

    if args.write_snapshot:
        snapshot = project_corpus(corpus)
        SNAPSHOT_CORPUS.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8", newline="\n",
        )
        print(f"wrote {SNAPSHOT_CORPUS.relative_to(REPO_ROOT)}", file=sys.stderr)
        return 0

    result = probe(corpus)
    body = render(result)

    if args.check:
        if not args.report_path.exists():
            print(f"缺少报告 {args.report_path}，先运行 --write",
                  file=sys.stderr)
            return 2
        if args.report_path.read_text(encoding="utf-8").strip() != body.strip():
            print("报告已过期：规则变了，报告没跟着更新。", file=sys.stderr)
            return 2
        print(
            f"回指修改 {result['mod_total']} 条，识别率 "
            f"{result['mod_rate']}；记忆缺口下界 "
            f"{result['dropped_history_resolvable']} 条 "
            f"（{result['dropped_share']}）",
            file=sys.stderr,
        )
        return 0

    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(body, encoding="utf-8", newline="\n")
        print(f"wrote {args.report_path}", file=sys.stderr)

    print(
        f"回指修改 {result['mod_total']}/{result['total']}，"
        f"识别率 {result['mod_rate']}；"
        f"记忆缺口下界 {result['dropped_history_resolvable']} 条 "
        f"（{result['dropped_share']}）",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
