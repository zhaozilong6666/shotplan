"""失败输入最小化：把「导致失败的组件集合」缩到 1-minimal。

模糊测试拿到一个违反契约的 brief 时，9 个字段全是垃圾，工程师不知道哪个
字段是真凶。Delta debugging（Zeller 2002）的做法是把输入看成组件的集合，
反复试验「去掉哪一半仍会失败」，直到去掉任何单个组件都不再失败
（1-minimal）。本模块把这套算法做成纯函数：

* ``ddmin(components, test)`` —— 通用的 1-minimal 归约，对组件类型无假设；
* ``minimize_brief(...)`` —— brief 特化：以字段为单位，把未保留字段换成
  基线值，避免把「字段不存在」也当成一次归约。

关键约束：

1. **test 必须是纯的、确定性的**。同一个候选调用两次结果要一样，否则
   ddmin 的收敛性没有意义。调用方负责把随机性固定下来（本项目用
   ``MockProvider`` + 固定种子）。
2. **1-minimal ≠ 全局最小**。算法保证「再删任一个组件就失败」，不保证
   这是所有最小失败集里最小的那个。这是 delta debugging 的标准语义，
   不声称找到唯一根因。
3. **不碰失败定义**。什么叫「失败」由 ``test`` 谓词决定（crash、不可序列化、
   某个特定拒绝码都行），本模块只做归约，不判断失败本身。

This module is intentionally stdlib-only and depends on nothing in the
pipeline, so it can be unit-tested without a provider or a knowledge base.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

T = TypeVar("T", bound=Hashable)


@dataclass
class Reduction:
    """一次归约的结果与诊断信息。"""

    components: tuple[Any, ...] = ()
    test_calls: int = 0
    converged: bool = False
    history: list[tuple[int, int]] = field(default_factory=list)

    @property
    def size(self) -> int:
        return len(self.components)


def ddmin(
    components: Iterable[T],
    test: Callable[[Sequence[T]], bool],
) -> Reduction:
    """Zeller 式的 delta debugging 归约。

    ``test(subset)`` 返回 True 表示「只保留 subset 里的组件仍然失败」。
    前置条件：``test(components)`` 必须为 True；否则异常输入无从归约。

    算法：从 n=2 开始把当前集合切成 n 份，逐份试「去掉这份」和「只留这份」；
    任一成功就缩小当前集合并降低 n。所有切分都失败时，若 n 还没到集合大小
    就加倍 n 重试，否则已收敛到 1-minimal。

    返回的 ``Reduction.components`` 顺序保持输入的相对顺序（便于稳定渲染），
    ``test_calls`` 与 ``history`` 让调用方能报告「归约花了多少代价」，这不是
    装饰：一个需要 10 万次调用才能收敛的归约在生产上并不实用。
    """
    calls = 0

    def probe(subset: Sequence[T]) -> bool:
        nonlocal calls
        calls += 1
        return bool(test(subset))

    current: list[T] = list(dict.fromkeys(components))
    if not current:
        return Reduction((), calls, converged=True, history=[])

    if not probe(current):
        # 空失败集无从归约；让调用方看到它传进来的并不是失败输入。
        return Reduction(tuple(current), calls, converged=False, history=[])

    history: list[tuple[int, int]] = []
    n = 2
    while len(current) >= 2:
        subsets = [current[i::n] for i in range(n)]
        subsets = [s for s in subsets if s]
        reduced = False
        for subset in subsets:
            before = len(current)
            complement = [c for c in current if c not in subset]
            if complement and probe(complement):
                current = complement
                n = max(n - 1, 2)
                reduced = True
                history.append((before, len(current)))
                break
            if probe(subset):
                current = list(subset)
                n = 2
                reduced = True
                history.append((before, len(current)))
                break
        if not reduced:
            if n >= len(current):
                break
            n = min(len(current), n * 2)

    return Reduction(tuple(current), calls, converged=True, history=history)


def is_one_minimal(
    components: Sequence[T],
    test: Callable[[Sequence[T]], bool],
) -> bool:
    """验证 1-minimal：去掉任一个组件后都不再失败。

    ``ddmin`` 自己对收敛的判断依赖同一套 probe，用独立函数再验一次可以
    抓住实现 bug（例如边界条件处理错误），也让门禁有一个不依赖归约路径的
    判定标准。
    """
    items = list(components)
    if not items:
        return False
    for i in range(len(items)):
        smaller = items[:i] + items[i + 1:]
        if test(smaller):
            return False
    return True


def minimize_brief(
    failing: Mapping[str, Any],
    baseline: Mapping[str, Any],
    fails: Callable[[Mapping[str, Any]], bool],
    fields: Sequence[str] | None = None,
) -> tuple[Reduction, dict[str, Any]]:
    """把失败的 brief 归约到最小责任字段集。

    对保留的字段取 ``failing`` 的值，其余字段取 ``baseline`` 的值。这样
    「字段存在但取基线值」和「字段不存在」被区分开：前者是本次归约的语义，
    后者是另一种变化（``fuzz.mutate`` 会删字段），不应混在一起。

    返回 ``(reduction, minimal_brief)``。调用方应先确认 ``fails(failing)`` 为
    True 且 ``fails(baseline)`` 为 False，否则归约结果无解释力。
    """
    keys = list(fields) if fields is not None else list(failing.keys())
    source: dict[str, Any] = {}
    for key in keys:
        if key not in failing:
            raise KeyError(f"failing brief has no field {key!r}")
        if key not in baseline:
            raise KeyError(f"baseline brief has no field {key!r}")
        source[key] = key

    def test(subset: Sequence[str]) -> bool:
        candidate = dict(baseline)
        for key in subset:
            candidate[key] = failing[key]
        return fails(candidate)

    reduction = ddmin(source.keys(), test)
    minimal = dict(baseline)
    for key in reduction.components:
        minimal[key] = failing[key]
    return reduction, minimal
