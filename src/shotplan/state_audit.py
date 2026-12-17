"""五字段状态账本：把多轮 plan 修改里的 stale write 从静默变成可见。

这个模块不重写 ``followup`` 和 ``execution``，只在它们改 ``PlanRequest`` 的
边界上加一层审计。它回答的问题和并发存储的经典问题同构：两个写者都读到
版本 v，各自改完写回，后写者会不会静默覆盖先写者？

五字段（对齐可审计性规范，缺一不可）：

* ``writer_id``     —— 谁写的（会话 / agent / 调度器 id）
* ``version``       —— 这条写落库后的版本号；被 CAS 拒的为 ``None``
* ``parent_version``—— 这条写基于哪个版本（= 写者读到并据以修改的版本）
* ``write_set``     —— 声明改了哪些字段（字段名的集合）
* ``read_version``  —— 写者读取时看到的版本

两条不变量，分开测，因为它们是两件事：

1. **字段决定「能不能判」**：``write_set`` 或 ``writer_id`` 退化时，任何
   verdict 都带 ``vacuous``，不会被误读成「测过且干净」；
2. **CAS 决定「发不发生」**：关掉 CAS，两个写者基于同一版本写会静默丢
   更新，但 detector 靠五字段仍能 100% 抓到；打开 CAS，同样的 stale write
   被拒，状态保持正确。

这里刻意不声称「跨框架必要性」——只在这个实现内证明充分性：字段齐备
让冲突可判，CAS 让冲突不发生。要推广到别的调度器，需要各自重测。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any

from .domain.models import PlanRequest

# 缺一个就可能把「没判」当成「判过且没问题」。detector 把它当硬约束。
AUDIT_FIELDS = ("writer_id", "version", "parent_version", "write_set", "read_version")


@dataclass(frozen=True)
class Snapshot:
    """一次读的结果：读到的版本 + 那份 request 的独立副本。"""

    version: int
    request: PlanRequest


@dataclass(frozen=True)
class WriteRecord:
    """一条写审计记录。五字段之外只带一个 ``accepted`` 状态。"""

    writer_id: str
    version: int | None
    parent_version: int
    write_set: frozenset[str]
    read_version: int
    accepted: bool
    reason: str = ""

    @property
    def complete(self) -> bool:
        return bool(self.writer_id) and bool(self.write_set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "writer_id": self.writer_id,
            "version": self.version,
            "parent_version": self.parent_version,
            "write_set": sorted(self.write_set),
            "read_version": self.read_version,
            "accepted": self.accepted,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> WriteRecord:
        """容忍字段缺失，好让 detector 能把「退化」报成 vacuous。"""
        write_set = frozenset(str(item) for item in (raw.get("write_set") or []))
        parent = raw.get("parent_version")
        read = raw.get("read_version")
        return cls(
            writer_id=str(raw.get("writer_id") or ""),
            version=raw.get("version"),
            parent_version=parent if isinstance(parent, int) else 0,
            write_set=write_set,
            read_version=read if isinstance(read, int) else 0,
            accepted=bool(raw.get("accepted", True)),
            reason=str(raw.get("reason") or ""),
        )


@dataclass(frozen=True)
class CommitResult:
    ok: bool
    reason: str
    request: PlanRequest
    record: WriteRecord


@dataclass(frozen=True)
class Conflict:
    kind: str  # stale_accepted | fork | vacuous
    detail: str
    records: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "detail": self.detail,
            "records": list(self.records),
        }


class StateLedger:
    """一份 plan 的审计账本。``cas=False`` 只为对照实验存在。"""

    def __init__(self, request: PlanRequest, *, cas: bool = True) -> None:
        self._request = request.normalized()
        self._version = 1
        self.cas = cas
        self.records: list[WriteRecord] = []

    @property
    def version(self) -> int:
        return self._version

    @property
    def request(self) -> PlanRequest:
        return self._request

    def read(self, writer_id: str) -> Snapshot:
        """读当前状态。返回独立副本，写者改它不会改到账本。"""
        del writer_id  # 读取事件不入五字段，但保留参数让调用点写清「谁在读」
        return Snapshot(self._version, replace(self._request))

    def commit(
        self,
        writer_id: str,
        snapshot: Snapshot,
        new_request: PlanRequest,
        write_set: frozenset[str] | set[str],
    ) -> CommitResult:
        """写入一次 read-modify-write 的结果。

        ``new_request`` 是写者在自己那份快照上改完后的**整份** request。
        这正是丢写发生的形状：写者 B 基于旧快照改了 city，整份写回，把
        写者 A 同时改的 budget 一起还原成旧值。
        """
        stale = snapshot.version != self._version
        if stale and self.cas:
            record = WriteRecord(
                writer_id=writer_id,
                version=None,
                parent_version=snapshot.version,
                write_set=frozenset(write_set),
                read_version=snapshot.version,
                accepted=False,
                reason="STALE_WRITE",
            )
            self.records.append(record)
            return CommitResult(False, "STALE_WRITE", self._request, record)

        self._request = new_request.normalized()
        self._version += 1
        record = WriteRecord(
            writer_id=writer_id,
            version=self._version,
            parent_version=snapshot.version,
            write_set=frozenset(write_set),
            read_version=snapshot.version,
            accepted=True,
        )
        self.records.append(record)
        return CommitResult(True, "ok", self._request, record)


def detect_conflicts(records: list[WriteRecord] | list[dict[str, Any]]) -> list[Conflict]:
    """从五字段里判冲突。任何退化都先报 ``vacuous``，不假装测过。

    * ``stale_accepted`` —— 一条被接受的写，其 parent 落后于落库版本 >1，
      说明它基于旧版本静默覆盖了中间的写；
    * ``fork`` —— 两条被接受的写基于同一 parent 且 write_set 相交，即两个
      写者改了同一个字段而互相不知道。
    """
    typed = [
        item if isinstance(item, WriteRecord) else WriteRecord.from_dict(item)
        for item in records
    ]
    out: list[Conflict] = []

    incomplete = tuple(i for i, rec in enumerate(typed) if not rec.complete)
    if incomplete:
        out.append(
            Conflict(
                "vacuous",
                "有写的 writer_id 或 write_set 退化，verdict 不可判",
                incomplete,
            )
        )

    accepted = [(i, rec) for i, rec in enumerate(typed) if rec.accepted]
    for i, rec in accepted:
        if rec.parent_version < rec.version - 1:  # type: ignore[operator]
            out.append(
                Conflict(
                    "stale_accepted",
                    f"{rec.writer_id} 基于 v{rec.parent_version} 静默覆盖到 v{rec.version}",
                    (i,),
                )
            )

    by_parent: dict[int, list[tuple[int, WriteRecord]]] = defaultdict(list)
    for i, rec in accepted:
        by_parent[rec.parent_version].append((i, rec))
    for parent, group in sorted(by_parent.items()):
        for a in range(len(group)):
            for b in range(a + 1, len(group)):
                ia, ra = group[a]
                ib, rb = group[b]
                if ra.write_set & rb.write_set:
                    shared = ", ".join(sorted(ra.write_set & rb.write_set))
                    out.append(
                        Conflict(
                            "fork",
                            f"v{parent} 分叉：{ra.writer_id} 与 {rb.writer_id} 都改了 {shared}",
                            (ia, ib),
                        )
                    )
    return out
