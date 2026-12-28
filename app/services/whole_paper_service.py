"""三模式整卷自动识别编排器（仅题目 / 题答同卷 / 题答双文件）。

全程只读 PDF 文字层与几何外框（无本地 OCR / AI），产出候选框列表 `boxes`，
绝不直接写入正式题库（遵守 PROJECT_RULES.md 规则2：人工校对并明确确认后才入库）。
"""
from __future__ import annotations

from collections import defaultdict
from uuid import uuid4

from app.repositories import page_repo, source_repo
from app.services import box_ops, layout_service
from app.services.result import ServiceResult, fail, ok

MIN_REGION_PT = 10.0
MAX_QUESTIONS = 250

RESTART_MIN_PRIOR = 4
RESTART_FIRST_MAX = 2
RESTART_LOOKAHEAD = 1


def _find_restart_page(anchors: list[tuple[int, list[int]]]) -> int | None:
    """题号序列重启判据：题目已连续到 >= 4，随后某页首题号回到 1~2 且继续递增。"""
    numbered = [(pn, nums) for pn, nums in anchors if nums]
    max_seen = 0
    for index, (page_number, nums) in enumerate(numbered):
        first = nums[0]
        if first <= RESTART_FIRST_MAX and max_seen >= RESTART_MIN_PRIOR:
            tail = numbered[index:index + RESTART_LOOKAHEAD + 1]
            all_tail_nums = [n for _, ns in tail for n in ns]
            increasing = len(all_tail_nums) >= 2 and all_tail_nums[1] > all_tail_nums[0]
            within_peak = all(n <= max_seen + 2 for n in all_tail_nums)
            if increasing and within_peak:
                return page_number
        max_seen = max(max_seen, max(nums))
    return None


def _clip_region(page: dict, rect: list[float]) -> dict | None:
    width = float(page.get("width_pt") or 0)
    height = float(page.get("height_pt") or 0)
    if width <= 0 or height <= 0:
        return None
    x0, y0, x1, y1 = (float(v) for v in rect)
    x0, x1 = max(0.0, x0), min(width, x1)
    y0, y1 = max(0.0, y0), min(height, y1)
    if y1 - y0 < MIN_REGION_PT or x1 - x0 < 4.0:
        return None
    return {
        "page_id": page["page_id"],
        "page_number": int(page["page_number"]),
        "x0": round(x0, 3),
        "y0": round(y0, 3),
        "x1": round(x1, 3),
        "y1": round(y1, 3),
    }


def _page_groups(
    page: dict,
    info: dict,
    warnings: list[str],
    label: str,
    *,
    has_prior: bool,
) -> tuple[list[dict], list[dict]]:
    """将单页识别区域还原为有序锚点分组列表 + 页首跨页续段。"""
    page_number = int(page["page_number"])
    regions = info.get("regions") or []
    if not regions:
        return [], []

    method = info.get("method")
    points = info.get("anchor_points") or []
    meta = info.get("anchor_meta") or [
        {"y": float(y), "number": int(num), "kind": "std", "section_reset": False}
        for y, num in points
    ]

    if method != "题号" or not meta:
        if method != "续页" and not has_prior:
            warnings.append(f"{label}第 {page_number} 页未检出标准行首题号")
        return [], [r for r in (_clip_region(page, rect) for rect in regions) if r]

    leading: list[dict] = []
    rest = regions
    if info.get("leading"):
        first = _clip_region(page, regions[0])
        if first:
            leading.append(first)
        rest = regions[1:]

    grouped_regs: list[list[dict]] = [[] for _ in meta]
    for rect in rest:
        clipped = _clip_region(page, rect)
        if not clipped:
            continue
        center_y = (float(rect[1]) + float(rect[3])) / 2.0
        owner_idx = 0
        for idx, item in enumerate(meta):
            if float(item["y"]) - 1.5 <= center_y:
                owner_idx = idx
            else:
                break
        grouped_regs[owner_idx].append(clipped)

    groups: list[dict] = []
    for item, regs in zip(meta, grouped_regs):
        if not regs:
            continue
        groups.append({
            "number": int(item["number"]),
            "kind": str(item.get("kind") or "std"),
            "section_reset": bool(item.get("section_reset")),
            "regions": regs,
            "page_number": page_number,
        })
    return groups, leading


def _collect_section(
    source: dict,
    pages_spec: list[tuple[dict, float | None, float | None, bool]],
    warnings: list[str],
    label: str,
    *,
    allow_restart_continue: bool = False,
) -> dict[int, list[dict]]:
    """分析一组页面（可带页内 y_min/y_max 分界），按题号聚合成 {qno: [region, ...]}。"""
    parsed_pages: list[dict] = []
    seen_any_question = False

    for page, y_min, y_max, skip_ans_title in pages_spec:
        pno = int(page["page_number"])
        try:
            info = layout_service.analyze(
                source,
                page,
                whole_paper=True,
                y_min=y_min,
                y_max=y_max,
                skip_answer_title=skip_ans_title,
                has_prior_question=seen_any_question,
            )
        except Exception as exc:
            warnings.append(f"{label}第 {pno} 页分析异常：{exc}")
            continue

        groups, leading = _page_groups(
            page, info, warnings, label, has_prior=seen_any_question
        )
        if groups or (leading and not seen_any_question):
            seen_any_question = True

        parsed_pages.append({
            "pno": pno,
            "info": info,
            "groups": groups,
            "leading": leading,
        })

    # 过滤讲义模块首页的纯知识梳理页：本页不含任何题目特征词，且下一页紧接着从第 1 题开始正式练习
    kept_pages: list[dict] = []
    for idx, cur in enumerate(parsed_pages):
        if idx + 1 < len(parsed_pages):
            nxt = parsed_pages[idx + 1]
            cur_groups = cur["groups"]
            nxt_groups = nxt["groups"]
            is_module_start = (idx == 0) or bool(cur_groups and cur_groups[0]["section_reset"])
            next_restarts_one = bool(nxt_groups and nxt_groups[0]["number"] == 1)
            no_q_cues = not cur["info"].get("has_question_cues", True)
            if is_module_start and next_restarts_one and no_q_cues:
                looks_like_notes = (
                    (not cur_groups)
                    or (cur_groups[0]["number"] != 1)
                    or (not nxt_groups[0]["section_reset"])
                )
                if looks_like_notes:
                    continue
        kept_pages.append(cur)

    buckets: dict[int, list[dict]] = defaultdict(list)
    current_no: int | None = None
    offset = 0

    for p_idx, item in enumerate(kept_pages):
        pno = item["pno"]
        groups = item["groups"]
        leading = item["leading"]

        if leading:
            if current_no is not None:
                buckets[current_no].extend(leading)
            elif not groups:
                for idx, reg in enumerate(leading, start=1):
                    buckets[idx].append(reg)
                    current_no = idx

        for g_idx, grp in enumerate(groups):
            raw_number = int(grp["number"])
            kind = grp["kind"]
            regs = grp["regions"]

            if kind == "badge":
                # 讲义例题/变式胶囊徽章按阅读顺序连续顺延题号
                qno = (current_no or 0) + 1
                buckets[qno].extend(regs)
                current_no = qno
                continue

            number = raw_number + offset
            if current_no is not None and number <= current_no:
                # 查看紧邻的下一锚点（本页或下页）是否为 2，或本锚点前是否有模块/分节重启标题
                next_raw: int | None = None
                if g_idx + 1 < len(groups):
                    next_raw = int(groups[g_idx + 1]["number"])
                else:
                    for later in kept_pages[p_idx + 1:]:
                        if later["groups"]:
                            next_raw = int(later["groups"][0]["number"])
                            break

                can_restart = (
                    allow_restart_continue
                    and raw_number == 1
                    and (grp["section_reset"] or next_raw == 2)
                )
                if can_restart:
                    offset = current_no
                    number = raw_number + offset
                    buckets[number].extend(regs)
                    current_no = number
                else:
                    buckets[current_no].extend(regs)
                    warnings.append(
                        f"{label}第 {pno} 页题号 {raw_number} 未递增，已自动并入第 {current_no} 题"
                    )
            else:
                buckets[number].extend(regs)
                current_no = number

    return buckets


def _trim_reprinted_stems_in_answers(
    source: dict, pages: list[dict], answer_map: dict[int, list[dict]]
) -> None:
    """若答案区重印了原题干并在下方单列「【答案】」，自动将答案框起点精修到「【答案】」处。"""
    if not answer_map:
        return
    page_by_id = {p["page_id"]: p for p in pages}
    for ano in list(answer_map):
        regs = answer_map[ano]
        for idx, reg in enumerate(regs):
            page_row = page_by_id.get(reg["page_id"])
            if not page_row:
                continue
            trimmed, found = layout_service.trim_region_to_answer_marker(
                source, page_row, reg, require_below_top=(idx == 0)
            )
            if found and trimmed is not None:
                answer_map[ano] = [trimmed] + regs[idx + 1:]
                break


def _detect_single_qa_split(
    source: dict, pages: list[dict], warnings: list[str]
) -> tuple[int | None, float | None, str]:
    """检测单份 PDF 内的「题目 / 答案」分界位置：(split_page, split_y, reason)。"""
    for page in pages:
        pno = int(page["page_number"])
        y_split = layout_service.find_answer_title_split(source, page)
        if y_split is not None:
            height = float(page.get("height_pt") or 800.0)
            if y_split <= height * 0.18:
                return pno, None, f"第 {pno} 页检测到「参考答案」标题"
            return pno, y_split, f"第 {pno} 页中部检测到「参考答案」分界标题"

    anchors: list[tuple[int, list[int]]] = []
    seen = False
    for page in pages:
        pno = int(page["page_number"])
        try:
            info = layout_service.analyze(
                source, page, whole_paper=True, has_prior_question=seen
            )
            nums = info.get("anchor_numbers") or []
            if nums:
                seen = True
            anchors.append((pno, nums))
        except Exception as exc:
            warnings.append(f"第 {pno} 页预扫描失败：{exc}")
            anchors.append((pno, []))

    restart_page = _find_restart_page(anchors)
    if restart_page is not None:
        return restart_page, None, f"第 {restart_page} 页题号从 1 重新开始，自动判为答案区"

    return None, None, "未检测到答案区标题或题号重启，整卷暂按题目处理（可在右侧手工框选答案）"


def analyze_source(source_id: str, mode: str | None = None) -> ServiceResult:
    """统一识别入口：支持 single_q / single_qa / pair_qa。"""
    source = source_repo.get_source(source_id)
    if not source:
        return fail("试卷资料不存在，可能已被删除")
    if (source.get("file_type") or "").lower() != "pdf":
        return fail("自动识别仅支持 PDF 文件")

    q_pages = page_repo.list_pages(source_id)
    if not q_pages:
        return fail("该试卷没有可分析的页面")

    effective_mode = (mode or source.get("import_mode") or "single_qa").strip()
    if effective_mode not in ("single_q", "single_qa", "pair_qa"):
        effective_mode = "single_qa"

    warnings: list[str] = []
    total_text_len = sum(len((p.get("text_content") or "").strip()) for p in q_pages)
    if total_text_len < 20:
        warnings.append("检测到 PDF 缺少可提取文字层（疑似扫描或拍照件），请直接在画布中拖框或放弃导入")

    split_page: int | None = None
    split_reason = ""
    answer_source_id = str(source.get("answer_source_id") or "")
    answer_source = source_repo.get_source(answer_source_id) if answer_source_id else None

    if effective_mode == "single_q":
        q_spec = [(p, None, None, False) for p in q_pages]
        question_map = _collect_section(
            source, q_spec, warnings, "题目卷", allow_restart_continue=True
        )
        answer_map: dict[int, list[dict]] = {}
        split_reason = "仅题目模式：全卷按题目识别"

    elif effective_mode == "pair_qa" and answer_source:
        a_pages = page_repo.list_pages(answer_source_id)
        q_spec = [(p, None, None, False) for p in q_pages]
        a_spec = [(p, None, None, True) for p in a_pages]
        question_map = _collect_section(
            source, q_spec, warnings, "题目卷", allow_restart_continue=True
        )
        answer_map = _collect_section(
            answer_source, a_spec, warnings, "答案卷", allow_restart_continue=True
        )
        _trim_reprinted_stems_in_answers(answer_source, a_pages, answer_map)
        split_page = 1
        split_reason = f"双文件配对：左栏《{source['name']}》，右栏《{answer_source['name']}》"

    else:
        effective_mode = "single_qa"
        split_page, split_y, split_reason = _detect_single_qa_split(source, q_pages, warnings)
        q_spec = []
        a_spec = []
        for p in q_pages:
            pno = int(p["page_number"])
            if split_page is None or pno < split_page:
                q_spec.append((p, None, None, False))
            elif pno == split_page and split_y is not None:
                q_spec.append((p, None, split_y - 2.0, False))
                a_spec.append((p, split_y + 12.0, None, True))
            else:
                a_spec.append((p, None, None, True))

        question_map = _collect_section(
            source, q_spec, warnings, "题目区", allow_restart_continue=True
        )
        answer_map = (
            _collect_section(
                source, a_spec, warnings, "答案区", allow_restart_continue=True
            )
            if a_spec
            else {}
        )
        if answer_map:
            _trim_reprinted_stems_in_answers(source, q_pages, answer_map)
        if split_page is None:
            warnings.append(split_reason)

    q_numbers = sorted(question_map)
    if len(q_numbers) > MAX_QUESTIONS:
        return fail(f"单份试卷识别题数过多（{len(q_numbers)} 道 > {MAX_QUESTIONS} 道），请拆分 PDF 后导入")

    boxes: list[dict] = []
    seq = 1
    for qno in q_numbers:
        for reg in question_map[qno]:
            boxes.append({
                "id": f"b{seq}",
                "side": "q",
                "page_id": reg["page_id"],
                "page_number": reg["page_number"],
                "x0": reg["x0"],
                "y0": reg["y0"],
                "x1": reg["x1"],
                "y1": reg["y1"],
                "qno": int(qno),
            })
            seq += 1

    for ano in sorted(answer_map):
        for reg in answer_map[ano]:
            boxes.append({
                "id": f"b{seq}",
                "side": "a",
                "page_id": reg["page_id"],
                "page_number": reg["page_number"],
                "x0": reg["x0"],
                "y0": reg["y0"],
                "x1": reg["x1"],
                "y1": reg["y1"],
                "qno": int(ano),
            })
            seq += 1

    boxes = box_ops.normalize_boxes(boxes)
    summary = box_ops.summarize_boxes(boxes)

    if q_numbers:
        missing = [n for n in range(1, max(q_numbers) + 1) if n not in question_map]
        if missing:
            shown = "、".join(str(n) for n in missing[:10])
            more = "…" if len(missing) > 10 else ""
            warnings.append(f"题号存在跳号（缺少 {shown}{more}），请在画布中微调核对")
    else:
        warnings.append("未能自动识别出题号框，可直接在画布空白处拖动鼠标框选题目")

    msg = f"自动识别完成：共框出 {summary['question_count']} 道题"
    if summary["a_box_count"]:
        msg += f"，配对 {summary['matched_count']} 道答案"

    return ok(
        msg,
        {
            "schema_ver": 2,
            "token": uuid4().hex[:10],
            "mode": effective_mode,
            "source_id": source_id,
            "source_name": source["name"],
            "answer_source_id": answer_source["source_id"] if answer_source else "",
            "answer_source_name": answer_source["name"] if answer_source else "",
            "split_page": split_page,
            "split_reason": split_reason,
            "boxes": boxes,
            "warnings": warnings,
            "summary": summary,
        },
    )
