"""Deterministic follow-ups on the previous brief.

"再松一点" has to mean something specific. Asking a model to interpret it would
add cost, latency and a new way to be wrong; instead this module recognises a
deliberately small vocabulary of adjustments and reports exactly which fields
changed. Anything outside that vocabulary is returned as unrecognised -- asking
the user to edit the form is better than silently guessing.

Two rules keep the arithmetic honest:

* an absolute quantity wins over a vague one. "时间砍一点吧，4 个小时够了" sets
  four hours; the "砍一点" is tone, not a second adjustment to apply on top.
* a number the module cannot place is left unread. It never falls back to a
  default step, because "便宜 300" turning into "cheaper by 300 *or* by one
  step" would be a silent lie.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from .domain.models import PlanRequest
from .knowledge.tools import KnowledgeTools, get_tools
from .nlq import clock_times, fmt_clock, numbers_in

BUDGET_STEP_CNY = 300
HOURS_STEP = 1.0
HOURS_CEILING = 12.0
HOURS_FLOOR = 1.0

BUDGET_WORDS = ("预算", "价格", "花费", "钱", "总价")
# "便宜一点" is a budget instruction even when the client never says 预算.
PRICE_CUES = ("便宜", "贵", "花钱")
TIME_WORDS = ("时间", "时长")
# "补两小时" is an addition, not the absolute 2 hours; the same word on money
# ("补三百") is money added, so it belongs here rather than in a time-only list.
# "续一小时"/"再增一小时"/"拉长一小时": verbs people actually use for "longer".
# Bare "长" is deliberately absent: "时长待定" contains it and must not become +1.
RAISE_WORDS = ("多", "加", "提高", "宽裕", "宽", "涨", "延长", "再给", "添", "续", "增", "拉长", "加长")
# "补" is an addition only when it precedes a quantity ("补两小时", "补三百").
# On its own ("时间点以后补") it means "later", not "+1".
RAISE_COMPOUND_WORDS = (*RAISE_WORDS, "补")
# "长" only means "longer" for time; on a budget it means nothing.
TIME_RAISE_WORDS = (*RAISE_WORDS, "长一点", "长些", "长点", "更长", "延")
LOWER_WORDS = ("砍", "降", "减", "便宜", "省", "少", "压", "缩", "短", "低", "贵")
# "便宜" lowers money, "短" lowers time; sharing one list made "好便宜呀" cut an hour.
TIME_LOWER_WORDS = ("短", "减", "压", "缩", "砍", "降", "少", "低")
# Below this a "budget" is almost certainly a price being quoted, not a plan budget.
MIN_BUDGET_CNY = 200
# Units that make a number "not a brief field": distances, counts, pages.
# "个" is deliberately absent: "两个小时" is a duration, and "个" also counts
# hours ("一个钟"). Only units that can never be ours belong here.
NON_FIELD_UNITS = ("公里", "千米", "米", "平米", "平方米", "位", "间",
                   "座", "册", "页", "层", "栋", "台")
# Verbs that only mean "less" when attached to a number: "割掉两百" / "让两百".
# They stay out of LOWER_WORDS because "让人少一点" is not a budget cut.
NUMBER_LOWER_WORDS = (*LOWER_WORDS, "割", "让")
HEDGE_WORDS = ("一点", "一些", "点", "一下", "些", "点儿")
# "缩成三小时" / "改为一千八": 成/为 also state a target, not a delta.
TO_MARKERS = ("到", "至", "成", "为")
# "4个小时" and "4 个小时" are the same unit; the classifier must not depend on
# whether the client typed the optional 个 or a space.
MONEY_UNIT = re.compile(r"^\s*(?:元|块|人民币)")
# "一个钟" is one hour in speech. The number must precede it for this to apply,
# so "钟楼" (a place) is unaffected.
TIME_UNIT = re.compile(r"^\s*个?\s*(?:小时|钟头|钟|h)")

RELAX_WORDS = ("松一点", "再松", "轻松", "别太累", "不要太累", "少走", "少转场", "别太赶", "放松")
QUIET_WORDS = ("人少", "安静", "清净")

NEGATIONS = ("不要", "不想要", "不喜欢", "别要", "去掉", "换掉", "不穿", "不拍", "不想")
SWAP_CUES = ("换成", "改穿", "改成", "改用", "换")
# Cues that sit *between* the old and new style: "明制替换宋制".
INFIX_SWAP_CUES = ("代替", "取代", "替换", "替代", "换掉")
DEADLINE_CUES = (
    "赶",
    "高铁",
    "火车",
    "飞机",
    "航班",
    "班车",
    "返程",
    "回去",
    "得走",
    "要走",
    "得回",
    "要回",
    "结束",
    "收工",
    "撤",
    "离开",
    "离场",
)
DEADLINE_PREFERENCE = re.compile(r"^\d{2}:\d{2}前结束$")


@dataclass
class Followup:
    request: PlanRequest
    recognized: bool
    changes: list[str]
    message: str
    # Recognised, but the sentence had more than one reading. The fast path
    # still returns its best answer; callers may hand over to the model.
    uncertain: bool = False
    uncertainty: list[str] = field(default_factory=list)
    # adjust | question | new_task | none. The follow-up box is not the only
    # thing users type into it; the corpus probe showed 1.9% of real utterances
    # are "find me a 200-300 CNY hotel", which a router must send elsewhere.
    intent: str = "adjust"

    def to_dict(self) -> dict[str, Any]:
        return {
            "request": self.request.to_dict(),
            "recognized": self.recognized,
            "changes": self.changes,
            "message": self.message,
            "intent": self.intent,
            "uncertain": self.uncertain,
            "uncertainty": list(self.uncertainty),
        }


@dataclass(frozen=True)
class Amounts:
    """What the numbers in one sentence say, already placed on a field."""

    budget_absolute: int | None = None
    budget_delta: int | None = None
    hours_absolute: float | None = None
    hours_delta: float | None = None
    # Fields where a second number overwrote the first. "预算一千二，预算一千五"
    # has two answers and the parser silently keeps the last one.
    conflicts: tuple[str, ...] = ()

    @property
    def speaks_about_budget(self) -> bool:
        return self.budget_absolute is not None or self.budget_delta is not None

    @property
    def speaks_about_hours(self) -> bool:
        return self.hours_absolute is not None or self.hours_delta is not None


def _unit_of(after: str) -> str | None:
    """Which unit, if any, starts right after the number."""
    if TIME_UNIT.match(after):
        return "hours"
    if MONEY_UNIT.match(after):
        return "budget"
    return None


def _same_clause_tail(text: str) -> str:
    """Only the part after the last punctuation mark."""
    for index in range(len(text) - 1, -1, -1):
        if text[index] in "，。；！？,;!?、":
            return text[index + 1 :]
    return text


def _same_clause(text: str) -> str:
    """Cut at the first punctuation mark: "三百省掉，时间也短一点" is two clauses."""
    for index, char in enumerate(text):
        if char in "，。；！？,;!?、":
            return text[:index]
    return text


# Phrases that contain a raise/lower word but mean neither: "差不多" has 多,
# "不少" has 少. Masking them keeps positions intact so the numeric spans still
# line up with the original sentence.
VERB_HEDGES = ("差不多", "不少", "差一点", "多多少少", "多少", "多钱", "宝贵")


def _mask_verb_hedges(text: str) -> str:
    masked = text
    for phrase in VERB_HEDGES:
        if phrase in masked:
            masked = masked.replace(phrase, "○" * len(phrase))
    return masked


def read_amounts(text: str) -> Amounts:
    """Place every number in the sentence on a field, or leave it unread.

    The unit decides first, because it is what the client actually typed:
    "4 个小时" is a length whatever verb precedes it, "300 元" is money. Only a
    number with no unit falls back to the words around it.
    """
    budget_absolute: int | None = None
    budget_delta: int | None = None
    hours_absolute: float | None = None
    hours_delta: float | None = None
    conflicts: set[str] = set()
    verbs = _mask_verb_hedges(text)

    for quantity in numbers_in(text):
        # Years, dates, ages and minutes can never express budget or hours:
        # "2014年上映" is not a 2014 CNY budget, "106分钟" is not 106 hours.
        tail_unit = text[quantity.end : quantity.end + 3]
        if tail_unit[:1] in ("年", "月", "日", "号", "岁") or tail_unit.startswith("分钟"):
            continue
        # Phone numbers and other long digit runs are not budgets. A shoot that
        # costs 100k is not a brief anyone types here.
        if quantity.value >= 100000 or "-" in text[quantity.start : quantity.end + 1]:
            continue
        if any(text[quantity.end : quantity.end + len(unit)].startswith(unit)
               for unit in NON_FIELD_UNITS):
            continue
        raw_before = verbs[max(0, quantity.start - 12) : quantity.start]
        # Field words may look back 12 characters ("预算" can be far), but
        # change verbs must stay inside the number's own clause, or
        # "时间压到五小时，预算一千二" turns the second number into a delta.
        before = _same_clause_tail(raw_before)
        after = text[quantity.end : quantity.end + 6]

        # "三百块省掉": 块 is a unit, but the verb after it makes it a delta.
        # A unit immediately followed by a lowering word is money being cut, not
        # a stated total, so the unit alone must not force an absolute reading.
        unit = _unit_of(after)
        unit_is_delta = any(
            word in _same_clause(verbs[quantity.end + 1 : quantity.end + 5])
            for word in NUMBER_LOWER_WORDS
        )
        if unit == "hours":
            field = "hours"
        elif unit == "budget":
            field = "budget"
        else:
            # No unit: the nearest field word wins. Reading the whole 12-char
            # window let "时间...，预算..." assign the budget number to hours.
            time_pos = max((raw_before.rfind(word) for word in TIME_WORDS), default=-1)
            budget_pos = max((raw_before.rfind(word) for word in BUDGET_WORDS), default=-1)
            if time_pos > budget_pos:
                field = "hours"
            elif budget_pos >= 0:
                field = "budget"
            elif any(word in raw_before for word in NUMBER_LOWER_WORDS):
                # "便宜 300" -- a bare number after a lowering word is money off.
                field = "budget"
            elif quantity.value >= 100:
                # "别超过一千八" has no unit or field word, but 1800 cannot be
                # hours; treating it as budget is the only legal reading.
                field = "budget"
            else:
                continue

        near = verbs[max(0, quantity.start - 4) : quantity.start]
        # "三百省掉" puts the verb after the number. Only the few characters
        # right after the number count; a longer window would read "五小时，
        # 预算一千二" and apply the comma's clause to the wrong number.
        after_short = _same_clause(verbs[quantity.end : quantity.end + 6])
        goes_to_target = any(marker in near for marker in TO_MARKERS)
        near_lowering = any(word in near for word in NUMBER_LOWER_WORDS)
        # "再延一小时" / "添一小时" / "再宽两小时": these raise words sit right
        # before the number, so the near window must know them too.
        near_raising = any(word in near for word in RAISE_COMPOUND_WORDS) or any(
            word in near for word in TIME_RAISE_WORDS
        )
        lowering = any(word in before for word in NUMBER_LOWER_WORDS) or any(
            word in after_short for word in NUMBER_LOWER_WORDS
        )
        raising = any(word in before for word in RAISE_WORDS) or any(
            word in after_short for word in RAISE_WORDS
        )
        compound_raising = any(word in before for word in RAISE_COMPOUND_WORDS) or any(
            word in after_short for word in RAISE_COMPOUND_WORDS
        )
        # Scope matters: "时间压到五小时，预算一千二" must not turn the
        # second clause's "压" into a budget delta. A "到/至" target always wins;
        # otherwise any lowering/raising word in the number's own short context
        # makes it a delta, which is what "三百省掉" needs.
        # The number's own unit decides first: "4 个小时" is four hours even
        # when the previous clause said "砍". Only a unit-less number may be a
        # delta, and even then a "到/至" target still wins.
        before_change = any(word in before for word in (*NUMBER_LOWER_WORDS, *RAISE_COMPOUND_WORDS))
        any_change_word = (
            lowering or raising or compound_raising or near_raising or near_lowering
        )
        # Precedence, in order:
        #   1. a "到/至" target is absolute;
        #   2. a change verb *before* the number ("补两小时", "省三百") is a delta;
        #   3. a unit right after the number ("4 个小时") is absolute
        #      unless that unit is itself followed by a verb ("三百块省掉");
        #   4. no change word anywhere: absolute.
        absolute = (
            goes_to_target
            or not (before_change or unit_is_delta or near_raising or near_lowering
                    or any_change_word)
            or (
                unit is not None
                and not unit_is_delta
                and not (before_change or near_raising or near_lowering)
            )
        )

        if field == "budget":
            money = int(round(quantity.value))
            # A 40 CNY *total* is not a brief; a 40 CNY cut is. Only absolutes.
            if absolute and money < MIN_BUDGET_CNY:
                continue
            if absolute or not any_change_word:
                if budget_absolute is not None or budget_delta is not None:
                    # A second number overwrote the first: "预算一千二，省三百"
                    # has two readings, and silently keeping one is how a
                    # follow-up box starts lying about what the user said.
                    conflicts.add("budget_cny")
                budget_absolute = money
                budget_delta = None
            elif lowering:
                if budget_absolute is not None or budget_delta is not None:
                    conflicts.add("budget_cny")
                budget_delta = -money
            else:
                if budget_absolute is not None or budget_delta is not None:
                    conflicts.add("budget_cny")
                budget_delta = money
        else:
            length = float(quantity.value)
            if length <= 0:
                continue
            if absolute or not any_change_word:
                if hours_absolute is not None or hours_delta is not None:
                    conflicts.add("hours")
                hours_absolute = length
                hours_delta = None
            elif lowering:
                if hours_absolute is not None or hours_delta is not None:
                    conflicts.add("hours")
                hours_delta = -length
            else:
                if hours_absolute is not None or hours_delta is not None:
                    conflicts.add("hours")
                hours_delta = length

    return Amounts(budget_absolute, budget_delta, hours_absolute, hours_delta, tuple(sorted(conflicts)))


def _clamp_hours(value: float) -> float:
    return max(HOURS_FLOOR, min(HOURS_CEILING, round(value, 2)))


def _apply_amounts(
    request: PlanRequest, text: str, changes: list[str]
) -> tuple[PlanRequest, Amounts]:
    amounts = read_amounts(text)
    updated = request

    if amounts.budget_absolute is not None:
        target = max(0, amounts.budget_absolute)
        if target != request.budget_cny:
            changes.append(f"预算 {request.budget_cny} → {target} 元")
            updated = replace(updated, budget_cny=target)
    elif amounts.budget_delta is not None:
        target = max(0, request.budget_cny + amounts.budget_delta)
        if target != request.budget_cny:
            sign = "增" if amounts.budget_delta > 0 else "减"
            changes.append(
                f"预算 {request.budget_cny} → {target} 元（{sign} {abs(amounts.budget_delta)}）"
            )
            updated = replace(updated, budget_cny=target)

    if amounts.hours_absolute is not None:
        target_hours = _clamp_hours(amounts.hours_absolute)
        note = ""
        if target_hours != amounts.hours_absolute:
            # Clamping is a decision, not the request: "时长十五小时" must not
            # be reported back as if twelve had been asked for.
            note = f"（{amounts.hours_absolute:g} 超出边界，按 {target_hours:g} 处理）"
        if target_hours != updated.hours:
            changes.append(f"时长 {updated.hours:g} → {target_hours:g} 小时{note}")
        updated = replace(updated, hours=target_hours)
    elif amounts.hours_delta is not None:
        target_hours = _clamp_hours(updated.hours + amounts.hours_delta)
        raw = updated.hours + amounts.hours_delta
        note = ""
        if target_hours != raw:
            note = f"（{raw:g} 超出边界，按 {target_hours:g} 处理）"
        if target_hours != updated.hours:
            changes.append(f"时长 {updated.hours:g} → {target_hours:g} 小时{note}")
        updated = replace(updated, hours=target_hours)

    return updated, amounts


def _apply_verbal(
    request: PlanRequest, text: str, amounts: Amounts, changes: list[str]
) -> PlanRequest:
    """Vague adjustments, skipped for any field a number already settled."""
    updated = request
    # "预算不少" is not a cut: hedge phrases masquerade as verbs.
    verb_text = _mask_verb_hedges(text)

    if not amounts.speaks_about_budget and (
        any(word in verb_text for word in BUDGET_WORDS)
        or any(word in verb_text for word in PRICE_CUES)
    ):
        # "好便宜呀" / "一定很贵吧" describe the price; "便宜点" asks to change it.
        wants_change = any(word in verb_text for word in ("点", "些", "一些", "一点")) or any(
            cue in verb_text for cue in CHANGE_CUES
        )
        if any(word in verb_text for word in LOWER_WORDS) and wants_change:
            # The honest step is what actually got cut, not the nominal one:
            # "便宜点" against a 100 CNY budget cannot cut 300.
            cut = min(BUDGET_STEP_CNY, updated.budget_cny)
            target = updated.budget_cny - cut
            if target != updated.budget_cny:
                changes.append(
                    f"预算 {updated.budget_cny} → {target} 元（减 {cut}）"
                )
                updated = replace(updated, budget_cny=target)
        elif any(word in verb_text for word in RAISE_WORDS):
            # Bare "补" is deliberately absent: in this branch no quantity
            # followed it ("补三百" was already an amount), so "以后再补" means
            # "later", not "+300".
            target = updated.budget_cny + BUDGET_STEP_CNY
            changes.append(f"预算 {updated.budget_cny} → {target} 元")
            updated = replace(updated, budget_cny=target)

    if not amounts.speaks_about_hours and any(word in verb_text for word in TIME_WORDS):
        if any(word in verb_text for word in TIME_LOWER_WORDS):
            target_hours = _clamp_hours(updated.hours - HOURS_STEP)
            if target_hours != updated.hours:
                changes.append(f"时长 {updated.hours:g} → {target_hours:g} 小时")
                updated = replace(updated, hours=target_hours)
        elif any(word in verb_text for word in TIME_RAISE_WORDS):
            target_hours = _clamp_hours(updated.hours + HOURS_STEP)
            if target_hours != updated.hours:
                changes.append(f"时长 {updated.hours:g} → {target_hours:g} 小时")
                updated = replace(updated, hours=target_hours)

    if any(word in text for word in RELAX_WORDS):
        updated = _add_preferences(updated, ["轻松", "少转场"], changes)

    if any(word in text for word in QUIET_WORDS):
        updated = _add_preferences(updated, ["人少", "安静"], changes)

    return updated


def _style_mentions(
    text: str, tools: KnowledgeTools
) -> list[tuple[int, str, bool, bool]]:
    """Every style name, whether it was negated, and whether it replaces.

    Position decides. "不要唐制了，换宋制" mentions 唐制 after a negation and 宋制
    after 换; reading the whole sentence for "不要" would reject both. A swap cue
    immediately before a positive mention means the old styles are replaced, not
    merely extended -- otherwise "换成宋制" would silently return both.
    """
    mentions: list[tuple[int, str, bool, bool]] = []
    for style in tools.styles():
        style_id = str(style.get("id") or "")
        names = [str(style.get("name") or "")] + [
            str(alias) for alias in (style.get("aliases") or [])
        ]
        for name in names:
            if not name:
                continue
            for match in re.finditer(re.escape(name), text):
                # Negation immediately before the style ("不要唐制") or right
                # after it ("唐制不要了"). A 4-char window misread
                # "唐制不要了，换魏晋风" as negating 魏晋 too.
                prefix = text[max(0, match.start() - 3) : match.start()]
                postfix = text[match.end() : match.end() + 4]
                negated = any(word in prefix for word in NEGATIONS) or any(
                    postfix.startswith(word) for word in NEGATIONS
                )
                replaces = any(cue in prefix for cue in SWAP_CUES)
                # "改魏晋" is a swap, but "改天拍宋制" is not ("改天" = another day).
                if not replaces and prefix.rstrip().endswith("改"):
                    replaces = True
                # "唐制换明制": the cue sits right after this style, so this style
                # is the one being swapped *out*, not the replacement.
                postfix_cue = any(
                    text[match.end() : match.end() + len(cue)] == cue
                    for cue in INFIX_SWAP_CUES
                )
                if postfix_cue:
                    negated, replaces = True, False
                mentions.append((match.start(), style_id, negated, replaces))
    # A style has a name and aliases ("魏晋风"/"魏晋"). Both match at the same
    # position, and the second one used to overwrite the first one's negated /
    # replaces flags. Keep one mention per (position, style).
    deduped: list[tuple[int, str, bool, bool]] = []
    for item in sorted(mentions, key=lambda entry: entry[0]):
        if deduped and deduped[-1][0] == item[0] and deduped[-1][1] == item[1]:
            continue
        deduped.append(item)
    mentions = deduped
    mentions.sort(key=lambda item: item[0])
    # "明制代替唐制" / "宋制、明制代替唐制": the cue sits between two mentions.
    # The generic prefix rule cannot tell which side is the new style, so pair
    # every cue with the mention just before and just after it: the before
    # mention is the replacement, the after mention is the one being replaced.
    # Reading only the first two mentions misses an infix cue after the second
    # of three, and 唐制 then silently survives.
    paired: set[int] = set()
    for cue in INFIX_SWAP_CUES:
        start = 0
        while True:
            index = text.find(cue, start)
            if index == -1:
                break
            start = index + len(cue)
            before = max((m for m in mentions if m[0] < index), default=None)
            after = min((m for m in mentions if m[0] > index), default=None)
            if before is None or after is None:
                continue
            mentions = [
                (before[0], before[1], False, True)
                if pos == before[0]
                else (after[0], after[1], True, False)
                if pos == after[0]
                else (pos, style_id, negated, replaces)
                for pos, style_id, negated, replaces in mentions
            ]
            paired.add(before[0])
    # "把唐制换成宋制": the old style appears before the swap cue and carries
    # no negation word, but it is still the object being replaced. Treat every
    # positive mention before the first swap as removed; otherwise the result
    # silently keeps both styles. A between-cue pair is not such a cue -- the
    # mention before it is the new style, so mentioning it must not clear what
    # precedes it ("宋制、明制代替唐制" keeps both new styles).
    replace_positions = [
        pos for pos, _, negated, replaces in mentions if replaces and not negated and pos not in paired
    ]
    if replace_positions:
        first_replace = min(replace_positions)
        mentions = [
            (pos, style_id, negated or (pos < first_replace), replaces)
            for pos, style_id, negated, replaces in mentions
        ]
    return mentions


def _apply_styles(
    request: PlanRequest,
    text: str,
    tools: KnowledgeTools,
    changes: list[str],
    refusals: list[str],
) -> PlanRequest:
    mentions = _style_mentions(text, tools)
    if not mentions:
        return request

    final: dict[str, bool] = {}
    for _, style_id, negated, _ in mentions:
        if style_id:
            final[style_id] = not negated
    replaces = any(replaces and not negated for _, _, negated, replaces in mentions)
    # Two different sentences hide behind the same cue:
    #   "换成宋制"        -> replace the whole style set (nothing named as old)
    #   "唐制换明制"      -> replace only the style the user actually named
    # Clearing every style for the second case silently dropped 宋制 too.
    named_old = [
        style_id for _, style_id, _negated, replace_this in mentions if not replace_this and style_id
    ]
    base = request.styles if (replaces and named_old) else ([] if replaces else request.styles)
    wanted = [style_id for style_id in base if final.get(style_id, True)]
    for style_id, keep in final.items():
        if keep and style_id not in wanted:
            wanted.append(style_id)
    if wanted == request.styles:
        return request
    if not wanted:
        # An empty style list is not a plan. Refuse in words, and above all do
        # not report this as a recognised adjustment -- nothing was changed.
        refusals.append("这条会去掉全部风格，至少保留一个；本次没有改动。")
        return request

    names = {}
    for style_id in {*request.styles, *wanted}:
        style = tools.style(style_id) or {}
        names[style_id] = str(style.get("name") or style_id)
    dropped = [names[s] for s in request.styles if s not in wanted]
    added = [names[s] for s in wanted if s not in request.styles]
    parts = []
    if dropped:
        parts.append("去掉 " + "、".join(dropped))
    if added:
        parts.append("换成 " + "、".join(added))
    changes.append("风格：" + "，".join(parts))
    return replace(request, styles=wanted)


def _apply_deadline(
    request: PlanRequest, text: str, changes: list[str]
) -> PlanRequest:
    """A train to catch is a constraint, not small talk.

    Only sentences that mention the journey itself ("赶…高铁") are read. "下午
    五点光线好" has the same clock time and no deadline in it.
    """
    if not any(cue in text for cue in DEADLINE_CUES):
        return request
    times = clock_times(text)
    if not times:
        return request

    preference = f"{fmt_clock(min(times))}前结束"
    kept = [p for p in request.preferences if not DEADLINE_PREFERENCE.match(p)]
    if preference in kept:
        return request
    changes.append(f"结束时间：{preference}")
    return replace(request, preferences=[*kept, preference])


def _add_preferences(
    request: PlanRequest, words: list[str], changes: list[str]
) -> PlanRequest:
    added = [word for word in words if word not in request.preferences]
    if not added:
        return request
    changes.append("增加偏好：" + "、".join(added))
    return replace(request, preferences=[*request.preferences, *added])


CITY_CUES = ("去", "到", "换", "改", "回", "来", "下一站", "目的地", "城市", "转场", "在")
CITY_TAIL_OK = ("吧", "好了", "也行", "拍", "玩", "逛", "行程", "拍片")


def _city_is_destination(text: str, start: int, end: int) -> bool:
    """Distinguish "换到杭州" from "北京自然博物馆".

    Real user text is full of place names ("北京布提克精品酒店"), and a substring
    match there silently moved the whole brief to Beijing.
    """
    prefix = text[max(0, start - 3) : start]
    if any(cue in prefix for cue in CITY_CUES):
        return True
    tail = text[end:]
    if not tail or tail[0] in "，。！？、,.!? 　":
        return True
    return any(tail.startswith(word) for word in CITY_TAIL_OK)


def _match_city(text: str, tools: KnowledgeTools) -> str | None:
    """The last mentioned *destination* city wins: "换到杭州，再改回西安" ends in 西安."""
    best: str | None = None
    best_pos = -1
    for city_id in tools.city_ids():
        name = str(tools.city(city_id).get("name") or "")
        if not name:
            continue
        for match in re.finditer(re.escape(name), text):
            if not _city_is_destination(text, match.start(), match.end()):
                continue
            if match.start() > best_pos:
                best, best_pos = city_id, match.start()
    return best


def _uncertainty(text: str, amounts: Amounts) -> list[str]:
    """Reasons this parse might be wrong even though it produced a change.

    Only deterministic, testable signals belong here. The point is not to
    second-guess every sentence, but to flag the three shapes that actually
    produced wrong answers in the frozen evaluations.
    """
    reasons: list[str] = [f"{field} 出现多个数字" for field in amounts.conflicts]
    if any(word in text for word in LOWER_WORDS) and any(
        word in text for word in RAISE_COMPOUND_WORDS
    ):
        reasons.append("同一句里既有加也有减")
    # "五小时加一千五": a change word sits between two numbers, so its direction
    # is unclear ("加" could join two facts or add 1500 to the budget).
    quantities = numbers_in(text)
    for left, right in zip(quantities, quantities[1:], strict=False):
        bridge = text[left.end : right.start]
        # A comma means two clauses, each with its own target:
        # "时间缩到五小时，预算降到一千二" is not ambiguous.
        if any(mark in bridge for mark in "，。；、,;！？!?"):
            continue
        if any(word in bridge for word in (*NUMBER_LOWER_WORDS, *RAISE_COMPOUND_WORDS)):
            reasons.append("两个数字之间夹了加减词")
            break
    return reasons


# A question about the plan is not an instruction to change it. "游玩时间是多久？"
# used to become "+1 hour" because 时间 is a TIME_WORD and 多 a raise word.
QUESTION_TAILS = ("？", "?", "吗", "呢", "么")
QUESTION_WORDS = ("多少", "多钱", "什么", "哪", "几", "是否", "有没有", "多久",
                  "多长时间", "什么时候", "怎么")
# "能换成宋制吗" is a question in form but a request in meaning; an explicit
# change verb keeps it actionable.
# "定" alone is not a cue: 规定/一定/决定 all contain it. Keep the compounds.
CHANGE_CUES = ("改", "换", "调", "加", "减", "压", "缩", "延", "设", "提到",
               "降到", "涨", "省", "砍", "定为", "定成", "别太", "别")


def _is_information_question(text: str) -> bool:
    stripped = text.strip()
    # "这里游玩时间是多久。" has no question mark but is still a question.
    asks = (
        stripped.endswith(QUESTION_TAILS)
        or any(word in stripped for word in ("吗", "呢"))
        or any(word in stripped for word in QUESTION_WORDS)
    )
    if not asks:
        return False
    if not any(word in stripped for word in QUESTION_WORDS) and not stripped.endswith(
        ("？", "?")
    ):
        return False
    return not any(cue in stripped for cue in CHANGE_CUES)


NEW_TASK_CUES = ("帮我找", "帮我推荐", "帮我挑", "帮我选", "帮我看看", "推荐一个",
                 "推荐一家", "找一个", "找一家", "找家", "给我找", "给我推荐",
                 "我想要一个", "想找", "我想去", "我想玩", "预约")


SMALL_TALK = re.compile(r"(谢谢|多谢|感谢|再见|拜拜|886|辛苦了|没问题了|好的[!！。]*$)")


def _is_small_talk(text: str) -> bool:
    """"换成杭州，谢谢" is a real request with a polite tail, not small talk."""
    if not SMALL_TALK.search(text):
        return False
    if re.search(r"\d+\s*(元|块|小时|个钟)", text):
        return False
    # "预算两千，多谢" / "四小时，谢谢" carry a field word or a unit and are real.
    # Chinese numerals mean the \d+ check above cannot see "四小时".
    if any(word in text for word in (*BUDGET_WORDS, *TIME_WORDS,
                                     "小时", "钟头", "个钟", "元", "块")):
        return False
    return not any(cue in text for cue in CHANGE_CUES)


def _is_new_task(text: str) -> bool:
    """"帮我找一个 200-300 元的酒店" is a new brief, not an edit of this one."""
    return any(cue in text for cue in NEW_TASK_CUES)


def apply_followup(
    previous: PlanRequest, text: str, *, tools: KnowledgeTools | None = None
) -> Followup:
    """Apply one recognised adjustment to the previous brief. Never guesses."""
    tools = tools or get_tools()
    request = previous.normalized()
    text = (text or "").strip()
    if not text:
        return Followup(request, False, [], "没有收到调整内容。")

    if _is_information_question(text):
        return Followup(
            request,
            False,
            [],
            "这是一句提问。要改条件请直接说，例如「预算两千」「换成杭州」「四小时」。",
            intent="question",
        )
    if _is_small_talk(text):
        return Followup(
            request, False, [], "这像是寒暄，没有需要调整的条件。", intent="small_talk"
        )
    if _is_new_task(text):
        return Followup(
            request,
            False,
            [],
            "这像一条新的需求。改现有条件请直接说，例如「预算两千」；重新规划请提交新表。",
            intent="new_task",
        )

    changes: list[str] = []
    refusals: list[str] = []
    updated, amounts = _apply_amounts(request, text, changes)
    updated = _apply_verbal(updated, text, amounts, changes)
    updated = _apply_styles(updated, text, tools, changes, refusals)
    updated = _apply_deadline(updated, text, changes)

    city = _match_city(text, tools)
    if city and city != updated.city:
        # Show the city's name, not its internal id: "城市 xian → hangzhou"
        # is a message the client has to decode.
        try:
            city_name = str(tools.city(city).get("name") or city)
        except Exception:  # noqa: BLE001 - display only; never fail the change
            city_name = city
        changes.append(f"城市 {updated.city} → {city_name}")
        updated = replace(updated, city=city)

    if not changes:
        return Followup(
            updated.normalized(),
            False,
            [],
            refusals[0]
            if refusals
            else "没识别出可执行的调整。可以直接改表单，或说「预算多一点」「再松一点」「换到杭州」。",
        )
    uncertainty = _uncertainty(text, amounts)
    if uncertainty:
        # Two readings and no way to choose: ask instead of guessing. The
        # corpus probe showed every surviving false trigger was flagged here,
        # while none of the 420 synthetic cases were — so this costs no recall.
        return Followup(
            request,
            False,
            [],
            "这句话有两种理解：" + "；".join(uncertainty) + "。请说清是哪一个，例如「预算两千」或「时长四小时」。",
            uncertain=True,
            uncertainty=uncertainty,
            intent="ambiguous",
        )
    return Followup(
        updated.normalized(),
        True,
        changes,
        "已按上一轮条件调整：" + "；".join(changes),
    )
