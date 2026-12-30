"""Deterministic validation: the part of the system that does NOT use an LLM.

This is the core argument of the project. A generated plan is not trusted until
it passes rules that encode what "executable" means. The same report feeds the
model's repair prompt, the eval scorers and the UI, so there is exactly one
definition of quality in the codebase.
"""

from __future__ import annotations

from math import fsum

from ..domain.constraints import (
    BUDGET_TOLERANCE_CNY,
    MAX_OVERRUN_MINUTES,
    MIN_ALTERNATIVES,
    MIN_SOURCE_REFS,
    MIN_TRANSFER_MINUTES,
    PREMIUM_STYLING,
    REQUIRED_ACTIVITIES,
    SCORE_WEIGHTS,
    finish_by_minutes,
    min_shoot_block_minutes,
    wants_morning_finish,
    wants_premium_styling,
)
from ..domain.errors import KnowledgeError
from ..domain.models import (
    Plan,
    PlanRequest,
    ValidationIssue,
    ValidationReport,
    fmt_minutes,
    to_minutes,
)
from ..knowledge.tools import KnowledgeTools, get_tools

# Python 3.12 changed sum() to compensated summation. Scores appear in reports,
# baselines and CI gates, so they must not vary by interpreter (see ADR 0006).
SCORE_DECIMALS = 6


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def rescore(report: ValidationReport) -> ValidationReport:
    """Recompute constraints/score after an issue was appended post-hoc.

    The pipeline appends issues after `validate` returned (repair budget
    exceeded, repair failed, persistence failed). Without this the report
    claims a score computed from fewer issues than it now carries -- an
    internal inconsistency a caller could not reproduce. Only the
    constraints component depends on the issue counts, so the other four
    components are kept as reported.
    """
    hard = sum(1 for i in report.issues if i.severity == "hard")
    soft = sum(1 for i in report.issues if i.severity == "soft")
    constraints = _clamp(1.0 - 0.25 * hard - 0.05 * soft)
    scores = dict(report.scores, constraints=round(constraints, SCORE_DECIMALS))
    report.scores = scores
    report.score = round(
        fsum(SCORE_WEIGHTS[k] * v for k, v in scores.items()), SCORE_DECIMALS
    )
    return report


def source_ref_exists(ref: str, plan: Plan, kb: KnowledgeTools) -> bool:
    """A citation is only real if the id resolves in the knowledge base."""
    text = str(ref).strip()
    prefix, separator, item_id = text.partition("#")
    if not separator or not item_id:
        return False
    if prefix == "locations.json":
        return plan.city in kb.city_ids() and kb.location(plan.city, item_id) is not None
    if prefix == "styles.json":
        return kb.style(item_id) is not None
    return False


def validate(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
) -> ValidationReport:
    kb = tools or get_tools()
    issues: list[ValidationIssue] = []
    slots = plan.slots

    def add(
        code: str,
        severity: str,
        message: str,
        *,
        slot_index: int | None = None,
        actual: str = "",
        expected: str = "",
        suggestion: str = "",
    ) -> None:
        issues.append(
            ValidationIssue(
                code=code,
                severity=severity,
                message=message,
                slot_index=slot_index,
                actual=actual,
                expected=expected,
                suggestion=suggestion,
            )
        )

    # --- 1. Timeline integrity -------------------------------------------------
    parsed: list[tuple[int, int]] = []
    for idx, slot in enumerate(slots):
        try:
            start_min, end_min = to_minutes(slot.start), to_minutes(slot.end)
        except ValueError:
            add(
                "TIME_OVERLAP", "hard", f"时间格式非法：{slot.start}-{slot.end}",
                slot_index=idx, expected="HH:MM - HH:MM", suggestion="改为 24 小时制时间",
            )
            parsed.append((0, 0))
            continue
        if end_min < start_min:
            # A negative-length block is not a timeline ordering problem, it is an
            # impossible slot. Without this, the overlap sweep reads it as a very
            # short block and a plan whose shoot runs 09:00-08:10 passed every
            # hard rule. Same code as a malformed clock: both mean "this block
            # cannot exist".
            add(
                "TIME_OVERLAP", "hard",
                f"时间块 {idx} 的结束时间 {slot.end} 早于开始时间 {slot.start}",
                slot_index=idx,
                actual=f"{slot.start} -> {slot.end}",
                expected="结束时间 >= 开始时间",
                suggestion="改正时间，或删除这一块",
            )
        parsed.append((start_min, end_min))

    for idx in range(1, len(slots)):
        prev_end = parsed[idx - 1][1]
        cur_start = parsed[idx][0]
        if cur_start < prev_end:
            add(
                "TIME_OVERLAP", "hard",
                f"时间块 {idx - 1} 与 {idx} 重叠（上一块 {slots[idx - 1].end} 结束，本块 {slots[idx].start} 开始）",
                slot_index=idx,
                actual=f"{slots[idx - 1].end} -> {slots[idx].start}",
                expected="下一块开始时间 >= 上一块结束时间",
                suggestion="顺延后续时间块，或压缩上一块时长",
            )

    if slots:
        elapsed = max(e for _, e in parsed) - min(s for s, _ in parsed)
        allowed = int(request.hours * 60) + MAX_OVERRUN_MINUTES
        if elapsed > allowed:
            add(
                "TIME_OVERRUN", "hard",
                f"总时长 {elapsed} 分钟，超出可用时长 {int(request.hours * 60)} 分钟",
                actual=f"{elapsed} min",
                expected=f"<= {allowed} min",
                suggestion="删减一个拍摄点，或缩短妆造/拍摄时长",
            )

    # --- 2. Required activities and ordering -----------------------------------
    activities = {s.activity for s in slots}
    for activity in REQUIRED_ACTIVITIES:
        if activity not in activities:
            add(
                "MISSING_ACTIVITY", "hard", f"缺少必需环节：{activity}",
                actual=", ".join(sorted(activities)) or "empty",
                expected=f"包含 {activity}",
                suggestion=f"补一个 activity={activity} 的时间块",
            )

    shoot_indices = [i for i, s in enumerate(slots) if s.activity == "shoot"]
    makeup_indices = [i for i, s in enumerate(slots) if s.activity == "makeup"]
    if shoot_indices and makeup_indices and min(makeup_indices) > min(shoot_indices):
        add(
            "MAKEUP_ORDER", "hard", "妆造被排在了拍摄之后",
            slot_index=min(makeup_indices),
            actual="makeup after shoot",
            expected="makeup before first shoot",
            suggestion="把妆造移到时间轴最前面，并顺延其余时间块",
        )

    # --- 3. Transfer buffers ----------------------------------------------------
    for left, right in zip(shoot_indices, shoot_indices[1:], strict=False):
        a, b = slots[left], slots[right]
        if a.location_id == b.location_id:
            continue
        # Read the already-parsed bounds: re-parsing here raised on a malformed
        # clock, which turned a reported TIME_OVERLAP into a traceback. The
        # parse loop above is the single place that decides what a bad time means.
        gap = parsed[right][0] - parsed[left][1]
        # The floor is the knowledge base's own estimate, not a flat 20: two
        # wall locations really need ~40 minutes, and a plan that leaves 20
        # passes every rule while being physically impossible. An unknown pair
        # (already reported as UNKNOWN_LOCATION) falls back to the documented
        # minimum rather than letting one bad id disable the whole check.
        transfer_floor = MIN_TRANSFER_MINUTES
        try:
            transfer_floor = max(MIN_TRANSFER_MINUTES, kb.estimate_transfer(plan.city, a.location_id, b.location_id))
        except KnowledgeError:
            transfer_floor = MIN_TRANSFER_MINUTES
        if gap < transfer_floor:
            add(
                "TRANSFER_BUFFER", "hard",
                f"从 {a.location_id} 到 {b.location_id} 只留了 {gap} 分钟转场"
                f"（知识库估算至少 {transfer_floor} 分钟）",
                slot_index=right,
                actual=f"{gap} min",
                expected=f">= {transfer_floor} min",
                suggestion="在两段拍摄之间插入一个 travel 时间块",
            )

    # --- 4. Budget --------------------------------------------------------------
    slot_cost = sum(max(0, s.cost_cny) for s in slots)
    declared = max(plan.total_cost_cny, slot_cost)
    # Re-price the two line items the knowledge base actually knows. A provider
    # could otherwise declare an arbitrary cheap total and a zero-cost shoot:
    # `total_cost_cny` is self-reported, so it cannot be the only witness.
    # Both checks are floors, never replacements: a plan that legitimately adds
    # a photography fee on top of the venue price must still pass.
    style_id_declared = str(plan.styling.get("style_id", "") or "")
    if style_id_declared:
        style_entry = kb.style(style_id_declared)
        if style_entry and style_entry.get("price_cny"):
            # The floor follows the tier the brief asked for: a premium booking
            # declared at the compressed price is under-charged, and the same
            # `style_price` decides both ends (ADR 0032).
            premium = wants_premium_styling(request.preferences)
            declared = max(declared, kb.style_price(style_entry, premium))
    # Sum the knowledge-base prices of the distinct paid shoot locations. Taking
    # `max` here let a plan list several paid venues and charge only the most
    # expensive one, so two 120/60 CNY shoots passed a 150 CNY budget.
    priced_shoot_cost = 0
    priced_locations: set[str] = set()
    for slot in slots:
        if slot.activity != "shoot" or slot.location_id in priced_locations:
            continue
        priced_locations.add(slot.location_id)
        priced = kb.location(plan.city, slot.location_id)
        if priced:
            priced_shoot_cost += int(priced.get("cost_cny", 0) or 0)
    declared = max(declared, priced_shoot_cost)
    ceiling = request.budget_cny + BUDGET_TOLERANCE_CNY
    if declared > ceiling:
        add(
            "BUDGET_EXCEEDED", "hard", f"总花费 {declared} 元超出预算 {request.budget_cny} 元",
            actual=f"{declared} CNY",
            expected=f"<= {ceiling} CNY",
            suggestion="减少收费景点、改用免费场景或降低妆造套餐档位",
        )

    # --- 4b. Styling tier honesty (ADR 0032) ------------------------------------
    # A premium brief buys the full package. The label alone is not evidence: a
    # provider can write `tier: 妆造升级` and still schedule the compressed block,
    # so the minutes actually booked are the witness. Missing evidence is a
    # failure too: without a named style there is no full-package count to
    # compare, and skipping the comparison is how a compressed block slips
    # through. The reverse lie counts as well: a standard brief labelled
    # premium sells a tier the customer never bought.
    premium_brief = wants_premium_styling(request.preferences)
    tier_declared = str(plan.styling.get("tier", "") or "")
    symptoms: list[str] = []
    if premium_brief:
        if tier_declared != PREMIUM_STYLING:
            symptoms.append(f"tier={tier_declared or '缺失'}")
        style_for_tier = kb.style(style_id_declared) if style_id_declared else None
        if style_for_tier is None:
            symptoms.append(
                f"style_id={style_id_declared or '缺失'}，无法核对完整档时长"
            )
        else:
            full_minutes = int(style_for_tier.get("makeup_minutes", 0) or 0) + int(
                style_for_tier.get("costume_minutes", 0) or 0
            )
            booked = sum(parsed[i][1] - parsed[i][0] for i in makeup_indices)
            if booked < full_minutes:
                symptoms.append(f"妆造块 {booked} 分钟（完整档 {full_minutes}）")
    elif tier_declared == PREMIUM_STYLING:
        symptoms.append(f"tier={PREMIUM_STYLING}，但客户没有购买升级")
    if symptoms:
        if premium_brief:
            headline = "客户购买了妆造升级，方案却按压缩档执行："
            expected = f"tier={PREMIUM_STYLING}，妆造块达到完整档时长"
            suggestion = "把妆造块延长到完整档，或取消升级并按标准档重新报价"
        else:
            headline = "客户没有购买妆造升级，方案却标为升级档："
            expected = f"tier=标准档（客户未购买{PREMIUM_STYLING}）"
            suggestion = "把档位标签改回标准档，或先向客户确认升级报价"
        add(
            "STYLING_TIER_MISMATCH", "hard",
            headline + "；".join(symptoms),
            slot_index=min(makeup_indices) if makeup_indices else None,
            actual="，".join(symptoms),
            expected=expected,
            suggestion=suggestion,
        )

    # --- 5. Grounding -----------------------------------------------------------
    known = kb.location_ids(plan.city)
    for idx, slot in enumerate(slots):
        loc = slot.location_id
        if slot.activity == "travel" and loc in ("", "-", "none"):
            continue
        if loc not in known:
            add(
                "UNKNOWN_LOCATION", "hard", f"引用了知识库中不存在的地点：{loc!r}",
                slot_index=idx,
                actual=loc,
                expected="candidate_locations 中的 id",
                suggestion="换成知识库里真实存在的地点 id",
            )

    # --- 6. Request-level constraints --------------------------------------------
    # `must_include` and `avoid` used to be retrieval hints only: the context
    # excluded avoided places, but a provider could still emit them, and a
    # required place could be skipped while the plan scored 0.97. They are now
    # hard rules, because the user stated them as conditions, not preferences.
    required = {str(item).strip().lower() for item in request.must_include if str(item).strip()}
    if required:
        # Normalise the plan side too. The request ids were lowercased while the
        # slot ids were compared raw, so `must_include=["City_Wall"]` was treated
        # as missing even when the plan contained city_wall.
        shot_locations = {str(slots[i].location_id).strip().lower() for i in shoot_indices}
        missing = sorted(required - shot_locations)
        if missing:
            add(
                "MISSING_REQUIRED_LOCATION", "hard",
                f"必去地点没有出现在拍摄块中：{', '.join(missing)}",
                actual=", ".join(sorted(shot_locations)) or "empty",
                expected=f"包含 {', '.join(missing)}",
                suggestion="把必去地点安排为一个 shoot 时间块，并顺延其余行程",
            )

    avoided = {str(item).strip().lower() for item in request.avoid if str(item).strip()}
    if avoided:
        used = sorted(
            {
                str(slot.location_id).strip().lower()
                for slot in slots
                if str(slot.location_id).strip().lower() in avoided
            }
        )
        if used:
            add(
                "AVOIDED_LOCATION", "hard",
                f"方案使用了被排除的地点：{', '.join(used)}",
                actual=", ".join(used),
                expected=f"不出现 {', '.join(sorted(avoided))}",
                suggestion="换成 avoid 之外的地点，或从请求里移除该排除项",
            )

    unknown_refs = sorted(
        {
            ref
            for ref in (
                list(plan.source_refs)
                + [ref for slot in slots for ref in slot.source_refs]
            )
            if not source_ref_exists(str(ref), plan, kb)
        }
    )
    if unknown_refs:
        add(
            "UNKNOWN_SOURCE_REF", "hard",
            f"引用了知识库中不存在的来源：{', '.join(unknown_refs)}",
            actual=", ".join(unknown_refs),
            expected="locations.json#<location_id> 或 styles.json#<style_id>",
            suggestion="只引用候选地点与风格的 id；编造引用会被当作伪造溯源",
        )

    # --- 6b. Plan/request agreement ---------------------------------------------
    # The city and date are copied from the request by the parser, so a mismatch
    # can only come from a hand-built or deserialised plan. That is exactly what
    # `/api/followup` and the IR round-trip produce, and an xian brief validated
    # against a hangzhou plan passed every hard rule: every location lookup used
    # the plan's city, so the whole grounding section was silently answering a
    # different question.
    plan_city = str(plan.city or "").strip().lower()
    request_city = str(request.city or "").strip().lower()
    if plan_city and request_city and plan_city != request_city:
        add(
            "UNKNOWN_LOCATION", "hard",
            f"方案城市 {plan.city!r} 与需求的 {request.city!r} 不一致",
            actual=plan.city,
            expected=request.city,
            suggestion="用需求的城市重新生成方案",
        )
    plan_date = str(plan.date or "").strip()
    request_date = str(request.date or "").strip()
    if plan_date and request_date and plan_date != request_date:
        # Same code as a fabricated location: both mean "this plan was built for
        # a different world than the one the client asked about".
        add(
            "UNKNOWN_LOCATION", "hard",
            f"方案日期 {plan.date!r} 与需求的 {request.date!r} 不一致",
            actual=plan.date,
            expected=request.date,
            suggestion="用需求的日期重新生成方案",
        )

    # --- 7. Soft quality signals ------------------------------------------------
    for idx in shoot_indices:
        # The floor scales with the booking: a 1.5h session cannot hold 60 minutes.
        block_floor = min_shoot_block_minutes(request.hours)
        # `minutes()` raises on a malformed clock, and this loop used to call it
        # unguarded: a plan with `"25:00"` got TIME_OVERLAP *and* a traceback.
        # The malformed slot is already reported above, so it is skipped here.
        try:
            block_minutes = slots[idx].minutes()
        except ValueError:
            continue
        if block_minutes < block_floor:
            add(
                "SHOOT_TOO_SHORT", "soft",
                f"拍摄块 {idx} 只有 {block_minutes} 分钟"
                f"（预约 {request.hours:g} 小时的门槛是 {block_floor} 分钟）",
                slot_index=idx,
                expected=f">= {block_floor} min",
                suggestion="合并相邻拍摄块或延长时长",
            )

    w_start, w_end = 0, 0
    minutes_in_window = 0
    light_error = ""
    try:
        light_start, light_end = kb.light_window(plan.date, plan.city)
        w_start, w_end = to_minutes(light_start), to_minutes(light_end)
        minutes_in_window = sum(
            max(0, min(to_minutes(s.end), w_end) - max(to_minutes(s.start), w_start))
            for s in slots
            if s.activity == "shoot"
        )
    except (KnowledgeError, ValueError) as exc:
        # Both are expected inputs, not bugs: an unknown city/bad date (the
        # preflight should have caught it) and a malformed clock (reported above).
        # The old `except Exception` also swallowed real defects and then
        # silently skipped the LIGHT_MISUSE check -- a validator that stops
        # checking without saying so is worse than one that reports a problem.
        light_error = str(exc)[:120]
    if light_error:
        add(
            "LIGHT_MISUSE", "soft", f"无法确定黄金光线窗口，跳过光线检查：{light_error}",
            expected="可按日期与城市算出日照窗口",
            suggestion="检查日期格式与城市 id；光线分按 0 计",
        )
    else:
        outdoor_shoot = any(
            s.activity == "shoot"
            and (item := kb.location(plan.city, s.location_id))
            and not item["indoor"]
            for s in slots
        )
        # A brief that explicitly asks to wrap up by noon makes an empty
        # golden window the correct answer. Flagging it taught the repair
        # loop to violate the user's own request.
        if (
            outdoor_shoot
            and minutes_in_window == 0
            and not wants_morning_finish(list(request.preferences))
        ):
            add(
                "LIGHT_MISUSE", "soft", f"黄金光线时段 {light_start}-{light_end} 完全没有外景拍摄",
                expected="黄金时段内安排外景",
                suggestion="把最后一个外景拍摄块移到傍晚",
            )

    if len(plan.alternatives) < MIN_ALTERNATIVES:
        add(
            "NO_ALTERNATIVE", "soft", "没有给出雨天/客流备选方案",
            expected=f">= {MIN_ALTERNATIVES} 条备选",
            suggestion="追加一条指向 indoor_fallback 的备选",
        )

    if len(plan.source_refs) < MIN_SOURCE_REFS:
        add(
            "NO_SOURCE_REF", "soft", "缺少知识库引用，输出不可溯源",
            actual=str(len(plan.source_refs)),
            expected=f">= {MIN_SOURCE_REFS} 条",
            suggestion="在 source_refs 中列出用到的 locations.json / styles.json 条目",
        )

    # --- 6c. Group disclosure --------------------------------------------------
    # party_size is a user-stated hard fact, but the KB prices styling as one
    # package and carries no venue capacity data, so nothing downstream can
    # derive per-person handling from the plan alone. Require disclosure
    # rather than inventing capacity rules nobody can evidence: with N > 1
    # people the plan must at least say how the group is handled.
    party = int(request.party_size or 1)
    if party > 1:
        disclosed = any(
            marker in text
            for text in (
                str(plan.styling.get("notes", "") or ""),
                *(
                    f"{s.label} {s.notes}"
                    for s in slots
                    if s.activity == "makeup"
                ),
            )
            for marker in ("人", "位", "同行", "人均", "分摊", "每人")
        )
        if not disclosed:
            add(
                "PARTY_SIZE_UNDISCLOSED", "soft",
                f"{party} 人同行：知识库按整组计价且未建模场地容量，方案未说明分组与分摊",
                expected="妆造说明中体现人数与分摊方式",
                suggestion="在妆造说明中写明每位客人的分摊与场地容量确认",
            )

    style_id = str(plan.styling.get("style_id", ""))
    style = kb.style(style_id) if style_id else None
    if style:
        shoot_tags: set[str] = set()
        for idx in shoot_indices:
            item = kb.location(plan.city, slots[idx].location_id)
            if item:
                shoot_tags.update(item["tags"])
        if shoot_tags and not (set(style["suitable_tags"]) & shoot_tags):
            add(
                "STYLE_MISMATCH", "soft", f"风格 {style_id} 与所选地点不匹配",
                expected=f"地点需含标签 {style['suitable_tags']}",
                suggestion="更换地点或改选更适配的妆造风格",
            )

    # --- 8. Commitment time -----------------------------------------------------
    # "赶五点的高铁" is a real deadline, not a preference to be admired. If the
    # parser recognised it, the plan has to be checked against it -- otherwise
    # the recognition only changed the wording of the brief.
    # A morning-finish brief ("上午收工" / "中午前") promises noon; it is the
    # same hard commitment as an explicit HH:MM deadline.
    deadline = finish_by_minutes(request.preferences)
    if deadline is not None and slots:
        last_end = max(end for _, end in parsed)
        if last_end > deadline:
            add(
                "END_AFTER_DEADLINE", "hard",
                f"方案 {fmt_minutes(last_end)} 结束，晚于承诺的 {fmt_minutes(deadline)} 前结束",
                actual=f"{fmt_minutes(last_end)} 结束",
                expected=f"<= {fmt_minutes(deadline)}",
                suggestion="前移开场时间，或删减一个拍摄点、缩短妆造",
            )

    # --- 9. Scores --------------------------------------------------------------
    hard_issues = [i for i in issues if i.severity == "hard"]
    soft_issues = [i for i in issues if i.severity == "soft"]
    hard_pass = not hard_issues

    constraints = _clamp(1.0 - 0.25 * len(hard_issues) - 0.05 * len(soft_issues))
    budget_score = (
        1.0
        if declared <= ceiling
        else _clamp(1.0 - (declared - ceiling) / max(1, ceiling))
    )
    ref_score = _clamp(len(plan.source_refs) / max(1, MIN_SOURCE_REFS))
    slot_ref_ratio = (
        sum(1 for s in slots if s.source_refs) / len(slots) if slots else 0.0
    )
    traceability = _clamp(0.6 * ref_score + 0.4 * slot_ref_ratio)
    window = max(1, w_end - w_start)
    light = _clamp(minutes_in_window / window)
    completeness_parts = [
        bool(plan.alternatives),
        bool(plan.assumptions),
        bool(plan.styling),
        all(s.notes for s in slots),
        len(slots) >= 3,
    ]
    completeness = sum(completeness_parts) / len(completeness_parts)

    scores = {
        "constraints": constraints,
        "budget": budget_score,
        "traceability": traceability,
        "light": light,
        "completeness": completeness,
    }
    scores = {k: round(v, SCORE_DECIMALS) for k, v in scores.items()}
    # fsum is exact regardless of the interpreter's builtin sum() implementation.
    score = round(fsum(SCORE_WEIGHTS[k] * v for k, v in scores.items()), SCORE_DECIMALS)

    return ValidationReport(
        issues=issues,
        scores=scores,
        score=score,
        hard_pass=hard_pass,
    )
