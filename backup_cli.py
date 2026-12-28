"""命令行备份工具（供 backup.bat 调用）。

用法：
    python backup_cli.py            创建一份手动备份
    python backup_cli.py --list     列出最近备份
    python backup_cli.py --check    运行数据完整性检查
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def main(argv: list[str]) -> int:
    from app.database import init_database
    from app.services import backup_service

    init_database()

    if "--list" in argv:
        records = backup_service.list_backups(20)
        if not records:
            print("暂无备份记录。")
            return 0
        for r in records:
            size = (r["size_bytes"] or 0) / 1024 / 1024
            print(f"{r['created_at']}  {r['kind']:<11} {r['status']:<8} "
                  f"{size:7.1f}MB  {Path(r['file_path']).name}")
        return 0

    if "--check" in argv:
        info = backup_service.check_environment()
        print(f"数据库完整性：{info['db_message']}")
        print(f"外键异常：{len(info['foreign_keys'])} 处")
        print(f"缺失文件：{len(info['missing_files'])} 个")
        for item in info["missing_files"][:10]:
            print(f"  - {item['path']}（{item['source']}）")
        return 0 if info["db_ok"] else 1

    result = backup_service.create_backup("manual")
    print(result["message"])
    if not result["ok"]:
        return 1
    print(f"备份文件：{result['data']['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
