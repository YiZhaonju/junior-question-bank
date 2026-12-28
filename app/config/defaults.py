"""全局常量与默认配置。

业务代码不得硬编码中文名称与数字阈值，一律从这里或字典表读取。
"""
from __future__ import annotations

APP_NAME = "初中学科题库与组卷系统"
APP_VERSION = "2.5.1"
SCHEMA_VERSION = 15
PHASE_LABEL = "V2 精简版"

UNSET_CODE = "unset"
UNSET_LABEL = "未设置"

# ---------------------------------------------------------------- 回收站
RECYCLE_BIN_DAYS = 15

# ---------------------------------------------------------------- 导入模式
IMPORT_MODES = {
    "single_q": "仅题目（单份 PDF）",
    "single_qa": "题目 + 答案同卷（单份 PDF）",
    "pair_qa": "题目 + 答案分册（两份 PDF）",
}

# ---------------------------------------------------------------- 组卷模式
PAPER_MODES = {
    "practice": "练习模式（不限题型，按顺序连续编号）",
    "exam": "标准试卷模式（按题型自动分大题编号）",
}

# ---------------------------------------------------------------- 自定义标签
TAG_COLORS = {
    "blue": "蓝色",
    "green": "绿色",
    "orange": "橙色",
    "red": "红色",
    "purple": "紫色",
    "gray": "灰色",
}
MAX_TAG_NAME_LENGTH = 24
MAX_TAGS_PER_QUESTION = 20
MAX_TAGS_TOTAL = 2000

# ---------------------------------------------------------------- 自定义页眉页脚
HEADER_FOOTER_TOKENS = {
    "{卷名}": "试卷名称",
    "{日期}": "生成日期",
    "{版本}": "学生版 / 答案版",
    "{页码}": "当前页码",
}
MAX_HEADER_FOOTER_LENGTH = 80
HF_BASE_FONT_SIZE = 8.5
HF_MIN_FONT_SIZE = 6.5

# ---------------------------------------------------------------- 学科
DEFAULT_SUBJECTS = [
    ("unset", "未设置", 0),
    ("math", "数学", 1),
    ("physics", "物理", 2),
    ("chemistry", "化学", 3),
    ("english", "英语", 4),
    ("chinese", "语文", 5),
]

# ---------------------------------------------------------------- 年级（兼容旧表结构）
DEFAULT_GRADES = [
    ("g7", "七年级", 7, 1),
    ("g8", "八年级", 8, 2),
    ("g9", "九年级", 9, 3),
]

SEMESTERS = ["上学期", "下学期", ""]

# ---------------------------------------------------------------- 题型
# (code, 名称, subject_id 或 None=通用, 是否有选项, 排序)
DEFAULT_QUESTION_TYPES = [
    ("unset", "未设置", None, 0, 0),
    ("choice", "选择题", None, 1, 1),
    ("fill", "填空题", None, 0, 2),
    ("judge", "判断题", None, 0, 3),
    ("calculation", "计算题", None, 0, 4),
    ("drawing", "作图题", None, 0, 5),
    ("experiment", "实验题", None, 0, 6),
    ("answer", "解答题", None, 0, 7),
    ("comprehensive", "综合题", None, 0, 8),
    ("other", "其他", None, 0, 9),
]

OPTION_LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H"]

# ---------------------------------------------------------------- 学生平时水平档位
DEFAULT_STUDENT_ABILITY_LEVEL = "standard"
STUDENT_ABILITY_LEVELS: dict[str, dict] = {
    "foundation": {
        "label": "🌱 夯实基础（默认锁 D1–D2，稳抓基本功）",
        "short": "夯实基础",
        "icon": "🌱",
        "default_min": 1,
        "default_max": 2,
        "floor_min": None,
        "ceil_max": 3,
        "prefer_harder": False,
        "skip_basic_qno": False,
    },
    "standard": {
        "label": "📘 常规均衡（按报告难度，默认不强限）",
        "short": "常规均衡",
        "icon": "📘",
        "default_min": 1,
        "default_max": 5,
        "floor_min": None,
        "ceil_max": None,
        "prefer_harder": False,
        "skip_basic_qno": False,
    },
    "advanced": {
        "label": "🚀 冲刺拔高（80+ 水平 · 硬锁 D3–D5，优先 D4–D5 避入门题）",
        "short": "冲刺拔高",
        "icon": "🚀",
        "default_min": 3,
        "default_max": 5,
        "floor_min": 3,
        "ceil_max": None,
        "prefer_harder": True,
        "skip_basic_qno": True,
    },
    "elite": {
        "label": "🔥 压轴专攻（90+ 水平 · 硬锁 D4–D5，专练综合压轴）",
        "short": "压轴专攻",
        "icon": "🔥",
        "default_min": 4,
        "default_max": 5,
        "floor_min": 4,
        "ceil_max": None,
        "prefer_harder": True,
        "skip_basic_qno": True,
    },
}

# ---------------------------------------------------------------- 难度
DIFFICULTY_LABELS = {
    1: "基础",
    2: "容易",
    3: "中等",
    4: "较难",
    5: "压轴",
}


def difficulty_text(level: int | None, is_set: int | bool = True) -> str:
    if not is_set or not level:
        return UNSET_LABEL
    level = max(1, min(5, int(level)))
    return "★" * level + " " + DIFFICULTY_LABELS[level]


def difficulty_stars(level: int | None, is_set: int | bool = True) -> str:
    if not is_set or not level:
        return "未设难度"
    level = max(1, min(5, int(level)))
    return "★" * level


# ---------------------------------------------------------------- 状态字典（兼容底层）
QUESTION_STATUS = {
    "normal": "正常",
    "pending": "正常",
    "archived": "已归档",
}

ANSWER_REVIEW_STATUS = {
    "none": "无答案",
    "pending": "有答案",
    "confirmed": "有答案",
    "questionable": "有疑问",
}

ANSWER_STATUS_COLOR = {
    "none": "gray",
    "pending": "green",
    "confirmed": "green",
    "questionable": "orange",
}

SOURCE_STATUS = {
    "imported": "已导入",
    "processing": "处理中",
    "processed": "已就绪",
    "failed": "失败",
    "archived": "已删除",
}

FILE_TYPE_LABELS = {
    "pdf": "PDF",
    "jpg": "图片",
    "jpeg": "图片",
    "png": "图片",
    "text": "文字",
}

# ---------------------------------------------------------------- 学生版 PDF 分题型作答留空默认值（单位：mm）
# 说明：选择题/填空题/判断题保持紧凑；物理实验题多为填空、作图题直接在原图上画，均只需较小间距；
# 解答题/计算题/综合题需要多行书写推导过程，默认留足 65~75 mm 作答空白，用户可在「备份与设置」微调。
DEFAULT_TYPE_ANSWER_SPACE_MM: dict[str, int] = {
    "choice": 4,
    "fill": 4,
    "judge": 4,
    "drawing": 8,
    "experiment": 10,
    "calculation": 65,
    "answer": 65,
    "comprehensive": 75,
    "other": 15,
    "unset": 6,
}

# ---------------------------------------------------------------- 默认配置
DEFAULT_CONFIG: dict = {
    "app": {
        "data_dir": "",
        "log_level": "INFO",
        "page_size": 20,
    },
    "import": {
        "render_dpi": 150,
        "thumb_dpi": 60,
        "crop_dpi": 300,
        "max_pdf_mb": 300,
        "max_image_mb": 40,
    },
    "pdf": {
        "font_path": "",
        "page_size": "A4",
        "margin_mm": 15,
        "answer_space_mm": 4,
        "enable_answer_space": True,
        "type_answer_space_mm": dict(DEFAULT_TYPE_ANSWER_SPACE_MM),
        "title_size": 15,
        "body_size": 10,
    },
    "backup": {
        "enabled": True,
        "dir": "",
        "keep_daily": 7,
        "keep_weekly": 4,
        "hour": 2,
    },
    "ui": {
        "thumb_width": 120,
        "page_zoom_default": 1.0,
    },
}
