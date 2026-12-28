"""来源页面表读写。"""
from __future__ import annotations

from app.database.connection import get_connection, query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_PAGE, next_id, now_text


def create_page(
    *,
    source_id: str,
    page_number: int,
    width_pt: float,
    height_pt: float,
    rotation: int = 0,
    render_path: str | None = None,
    thumb_path: str | None = None,
    render_dpi: int = 150,
    text_content: str = "",
) -> str:
    with transaction() as conn:
        page_id = next_id(conn, SEQ_PAGE)
        conn.execute(
            "INSERT INTO source_pages(page_id, source_id, page_number, width_pt, height_pt, "
            "rotation, render_path, thumb_path, render_dpi, text_content, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                page_id, source_id, page_number, float(width_pt), float(height_pt),
                int(rotation) % 360, render_path, thumb_path, int(render_dpi),
                text_content or "", now_text(),
            ),
        )
    return page_id


def get_page(page_id: str) -> dict | None:
    return row_to_dict(
        query_one("SELECT * FROM source_pages WHERE page_id = ?", (page_id,))
    )


def list_pages(source_id: str) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT * FROM source_pages WHERE source_id = ? ORDER BY page_number", (source_id,)
        )
    )


def get_page_by_number(source_id: str, page_number: int) -> dict | None:
    return row_to_dict(
        query_one(
            "SELECT * FROM source_pages WHERE source_id = ? AND page_number = ?",
            (source_id, int(page_number)),
        )
    )


def count_pages(source_id: str) -> int:
    return int(
        query_value(
            "SELECT COUNT(*) FROM source_pages WHERE source_id = ?", (source_id,), default=0
        )
        or 0
    )


def update_page(page_id: str, **fields) -> None:
    allowed = {"rotation", "render_path", "thumb_path", "render_dpi", "text_content", "width_pt", "height_pt"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    assignments = ", ".join(f"{k} = ?" for k in sets)
    with transaction() as conn:
        conn.execute(
            f"UPDATE source_pages SET {assignments} WHERE page_id = ?",
            (*sets.values(), page_id),
        )


def delete_pages(source_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM source_pages WHERE source_id = ?", (source_id,))


def questions_using_page(page_id: str) -> int:
    """该页已被多少道「在用的」题引用，删除资料前提示用。

    必须关联 questions 过滤 deleted_at：题目删除是软删除（只写 deleted_at），
    question_assets 的行还在。只数 asset 会把回收站里的题也算成引用，
    导致资料文件永远删不掉（用户实测：题目已删，仍提示「被 N 处题目引用」）。
    """
    return int(
        query_value(
            "SELECT COUNT(DISTINCT a.question_id) "
            "FROM question_assets a "
            "JOIN questions q ON q.question_id = a.question_id "
            "WHERE a.source_page_id = ? AND q.deleted_at IS NULL",
            (page_id,),
            default=0,
        )
        or 0
    )


def all_page_texts(exclude_source_id: str = "") -> list[dict]:
    """导入时整页弱提示用：别人的每一页文字层，带资料名与页码。

    只看文字版 PDF 的 `text_content`（图片导入时是空串）。这是提示，
    不是判重结论：整页文字含页眉、校名、分节标题，误报本来就偏高。
    """
    where = "WHERE TRIM(COALESCE(p.text_content, '')) <> ''"
    params: list = []
    if exclude_source_id:
        where += " AND p.source_id <> ?"
        params.append(exclude_source_id)
    return rows_to_dicts(
        query_all(
            "SELECT p.page_id, p.source_id, p.page_number, p.text_content, "
            "s.name AS source_name "
            f"FROM source_pages p JOIN sources s ON s.source_id = p.source_id {where} "
            "ORDER BY p.created_at, p.page_id",
            params,
        )
    )
