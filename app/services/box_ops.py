"""画布框选与题号顺延纯函数（前后端一致的确定性编号规则）。

数据结构约定：
每个框为一个 dict：
    {
        "id": str,            # 稳定唯一标识，如 "b1"
        "side": "q" | "a",    # "q"=题目框，"a"=答案框
        "page_id": str,
        "page_number": int,
        "x0": float, "y0": float, "x1": float, "y1": float,  # PDF point
        "qno": int,           # 题号 / 答案号 (>= 1)
    }

核心交互规则：
1. 删除单个框（delete_single_box）：
   - 删除该框；
   - 若同侧（side）已不存在相同 qno 的其它框（即并非多框题的其中一个子框），
     则同侧所有 qno > k 的框自动 qno -= 1（对侧不动，用于消除多识别出的误切框）。
2. 删除整道题（delete_whole_question）：
   - 同时删除题目侧与答案侧所有 qno == k 的框；
   - 双侧所有 qno > k 的框同步 qno -= 1。
3. 空白处新建框（insert_box_by_order）：
   - 按同侧阅读顺序 (page_number, y0, x0) 找到新框上方最近的一个框；
   - 若无上方框则新框 qno = 1，否则 qno = 上方框.qno + 1；
   - 同侧原有的 qno >= 新框.qno 的框全部 qno += 1。
4. 并入上一题（merge_with_previous）：
   - 找到同侧阅读顺序中排在当前框之前的框 prev；
   - 将当前框的 qno 设为 prev.qno（用于跨页题或题干+配图分框）；
   - 若原 qno 在同侧已无其它框占用且 prev.qno < 原 qno，同侧 qno > 原 qno 的框自动 qno -= 1。
5. 修改框题号（renumber_box）：
   - cascade=True（默认）：当前框设为 new_qno，同侧阅读顺序排在其后的框依次顺延（但原本共享同一题号的多区域框保持同号）；
   - cascade=False：仅将当前框改为 new_qno，不影响其它框。
"""
from __future__ import annotations

import copy


def sort_key(box: dict) -> tuple[int, float, float, str]:
    return (
        int(box.get("page_number") or 1),
        round(float(box.get("y0") or 0.0), 2),
        round(float(box.get("x0") or 0.0), 2),
        str(box.get("id") or ""),
    )


def normalize_boxes(boxes: list[dict]) -> list[dict]:
    out: list[dict] = []
    used_ids: set[str] = set()
    seq = 1
    for raw in boxes or []:
        side = "a" if str(raw.get("side") or "q") == "a" else "q"
        bid = str(raw.get("id") or "").strip()
        while not bid or bid in used_ids:
            bid = f"b{seq}"
            seq += 1
        used_ids.add(bid)
        x0 = float(raw.get("x0") or 0.0)
        y0 = float(raw.get("y0") or 0.0)
        x1 = float(raw.get("x1") or 0.0)
        y1 = float(raw.get("y1") or 0.0)
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        qno = max(1, int(raw.get("qno") or 1))
        out.append({
            "id": bid,
            "side": side,
            "page_id": str(raw.get("page_id") or ""),
            "page_number": max(1, int(raw.get("page_number") or 1)),
            "x0": round(x0, 3),
            "y0": round(y0, 3),
            "x1": round(x1, 3),
            "y1": round(y1, 3),
            "qno": qno,
        })
    out.sort(key=lambda b: (0 if b["side"] == "q" else 1, *sort_key(b)))
    return out


def delete_single_box(boxes: list[dict], box_id: str) -> list[dict]:
    items = copy.deepcopy(normalize_boxes(boxes))
    target = next((b for b in items if b["id"] == box_id), None)
    if not target:
        return items
    side = target["side"]
    k = int(target["qno"])
    remaining = [b for b in items if b["id"] != box_id]
    still_has_k = any(b["side"] == side and int(b["qno"]) == k for b in remaining)
    if not still_has_k:
        for b in remaining:
            if b["side"] == side and int(b["qno"]) > k:
                b["qno"] = int(b["qno"]) - 1
    return normalize_boxes(remaining)


def delete_whole_question(boxes: list[dict], qno: int) -> list[dict]:
    k = int(qno)
    items = copy.deepcopy(normalize_boxes(boxes))
    remaining = [b for b in items if int(b["qno"]) != k]
    if len(remaining) == len(items):
        return items
    for b in remaining:
        if int(b["qno"]) > k:
            b["qno"] = int(b["qno"]) - 1
    return normalize_boxes(remaining)


def insert_box_by_order(boxes: list[dict], new_box: dict) -> tuple[list[dict], str]:
    items = copy.deepcopy(normalize_boxes(boxes))
    side = "a" if str(new_box.get("side") or "q") == "a" else "q"
    same_side = sorted([b for b in items if b["side"] == side], key=sort_key)

    probe = {
        "id": str(new_box.get("id") or "__new__"),
        "side": side,
        "page_id": str(new_box.get("page_id") or ""),
        "page_number": max(1, int(new_box.get("page_number") or 1)),
        "x0": float(new_box.get("x0") or 0.0),
        "y0": float(new_box.get("y0") or 0.0),
        "x1": float(new_box.get("x1") or 0.0),
        "y1": float(new_box.get("y1") or 0.0),
        "qno": 1,
    }
    probe_pos = (probe["page_number"], probe["y0"], probe["x0"])

    prev_box = None
    for b in same_side:
        if (b["page_number"], b["y0"], b["x0"]) <= probe_pos:
            prev_box = b
        else:
            break

    target_qno = 1 if prev_box is None else int(prev_box["qno"]) + 1
    for b in items:
        if b["side"] == side and int(b["qno"]) >= target_qno:
            b["qno"] = int(b["qno"]) + 1

    probe["qno"] = target_qno
    if probe["id"] == "__new__":
        existing_ids = {b["id"] for b in items}
        idx = len(items) + 1
        while f"b{idx}" in existing_ids:
            idx += 1
        probe["id"] = f"b{idx}"

    items.append(probe)
    return normalize_boxes(items), probe["id"]


def merge_with_previous(boxes: list[dict], box_id: str) -> list[dict]:
    items = copy.deepcopy(normalize_boxes(boxes))
    target = next((b for b in items if b["id"] == box_id), None)
    if not target:
        return items
    side = target["side"]
    same_side = sorted([b for b in items if b["side"] == side], key=sort_key)
    pos = next((i for i, b in enumerate(same_side) if b["id"] == box_id), -1)
    if pos <= 0:
        return items
    prev_qno = int(same_side[pos - 1]["qno"])
    old_qno = int(target["qno"])
    if prev_qno == old_qno:
        return items

    target["qno"] = prev_qno
    still_has_old = any(
        b["side"] == side and b["id"] != box_id and int(b["qno"]) == old_qno
        for b in items
    )
    if not still_has_old and prev_qno < old_qno:
        for b in items:
            if b["side"] == side and b["id"] != box_id and int(b["qno"]) > old_qno:
                b["qno"] = int(b["qno"]) - 1
    return normalize_boxes(items)


def renumber_box(
    boxes: list[dict], box_id: str, new_qno: int, *, cascade: bool = True
) -> list[dict]:
    n = max(1, int(new_qno))
    items = copy.deepcopy(normalize_boxes(boxes))
    target = next((b for b in items if b["id"] == box_id), None)
    if not target:
        return items
    old_qno = int(target["qno"])
    if n == old_qno:
        return items

    if not cascade:
        target["qno"] = n
        return normalize_boxes(items)

    side = target["side"]
    same_side = sorted([b for b in items if b["side"] == side], key=sort_key)
    pos = next((i for i, b in enumerate(same_side) if b["id"] == box_id), -1)
    if pos < 0:
        return items

    # 当前框起，按原有相邻框是否同题号来决定是否递增，保证多区域题内部不被拆散
    prev_orig = old_qno
    current_assigned = n
    same_side[pos]["qno"] = current_assigned
    for b in same_side[pos + 1:]:
        orig = int(b["qno"])
        if orig != prev_orig:
            current_assigned += 1
            prev_orig = orig
        b["qno"] = current_assigned
    return normalize_boxes(items)


def summarize_boxes(boxes: list[dict]) -> dict:
    norm = normalize_boxes(boxes)
    q_boxes = [b for b in norm if b["side"] == "q"]
    a_boxes = [b for b in norm if b["side"] == "a"]
    q_nos = sorted({int(b["qno"]) for b in q_boxes})
    a_nos = sorted({int(b["qno"]) for b in a_boxes})
    q_set = set(q_nos)
    a_set = set(a_nos)
    return {
        "question_count": len(q_nos),
        "q_box_count": len(q_boxes),
        "a_box_count": len(a_boxes),
        "matched_count": len(q_set & a_set),
        "unanswered_qnos": sorted(q_set - a_set),
        "orphan_anos": sorted(a_set - q_set),
        "q_nos": q_nos,
        "a_nos": a_nos,
    }
