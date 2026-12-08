# -*- coding: utf-8 -*-
"""本地文档全文检索工具（Windows 7 及以上通用）。

兼容性目标：Python 3.8.10 起（Win7 官方支持的最后一个大版本），不依赖
SQLite 3.34 才有的 trigram 分词器，因此 Python 3.8 自带的 SQLite 3.31 也能检索中文。

用法：
    python ftsearch.py                 打开图形界面
    python ftsearch.py index <目录>...  命令行建立索引
    python ftsearch.py search <关键词>  命令行检索
    python ftsearch.py stats           查看索引规模
    python ftsearch.py doctor          环境自检（依赖、库、目录是否就绪）
    python ftsearch.py selftest        界面自检（不显示窗口）

索引文件默认存放位置：
  Windows  %LOCALAPPDATA%\\YaoKit\\index.db
  Linux    ~/.local/share/YaoKit/index.db（遵循 XDG 规范）
正文抽取：纯文本/Office 2007+/PDF 只用标准库与 pypdf；97-2003 与 WPS 的老格式
（doc/xls/ppt/wps/et/dps）由同目录 lib 下的 olefile、xlrd 完成，均为纯 Python，免安装。
本文件同时兼容 Windows（7/10/11）与 Linux（银河麒麟、中标麒麟、UOS、Ubuntu）。
"""

import json
import math
import os
import queue
import re
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
import zlib
from pathlib import Path

APP_NAME = "YaoKit"
APP_TITLE = "本地全文检索"
SCHEMA_VERSION = "3"

KIND_FILE = "file"
KIND_DIR = "dir"

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"

BASE_DIR = Path(__file__).resolve().parent


def _read_app_version():
    """从仓库根或打包目录的 VERSION 文件读取版本号，兜底 0.1.1。"""
    candidates = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "VERSION")
        candidates.append(Path(sys.executable).resolve().parent / "VERSION")
    candidates.extend([BASE_DIR / "VERSION", BASE_DIR.parent / "VERSION"])
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
        except Exception:
            pass
    return "0.1.1"


APP_VERSION = _read_app_version()


def _writable_dir(path):
    """真的往目录里写一个临时文件，比 os.access 可靠。

    Windows 上 os.access 只看只读属性位的组合，遇到 ACL、虚拟化重定向、
    或者 Program Files 这种需要提权的目录会给出错误结论；实际写一次才知道。
    """
    try:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        probe = path / (".write-probe-%d" % os.getpid())
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except Exception:
        return False


def _default_data_dir():
    """索引库位置：Windows 放 %LOCALAPPDATA%，macOS 放 Application Support，
    Linux 放 XDG 数据目录。

    Linux 上（含银河麒麟、中标麒麟、Ubuntu）若把库写在程序目录里，
    程序放在只读位置或多人共用目录时会失败，所以按 XDG 规范放到用户主目录下。

    绿色版例外：打包后的 exe 旁边如果有 data 目录，就只往那里写，一个字节都不
    落到系统目录，整个文件夹拷走就能带着走。

    回退顺序是写死的：绿色版 data 目录 → 用户数据目录 → 系统临时目录。
    放在别人电脑的 Program Files、只读 U 盘、网络盘里解压时，前一级写不进去
    就自动往下退，不会因为「建不了 index.db」在启动阶段直接崩掉。
    """
    try:
        exe_dir = Path(sys.executable).resolve().parent
    except Exception:
        exe_dir = BASE_DIR

    candidates = []
    if getattr(sys, "frozen", False) and (exe_dir / "data").is_dir():
        candidates.append(exe_dir / "data")
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(BASE_DIR)
    elif IS_MACOS:
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    # 应用改过两次名：FileSearch → yytools → YaoKit。这里做一次性搬家，
    # 否则老用户升级后等于索引清零，还得重新点一遍文件夹。
    # 目标目录已存在时不动，避免两份索引混在一起。
    target = Path(base) / APP_NAME
    for legacy_name in ("yytools", "FileSearch"):
        legacy = Path(base) / legacy_name
        if legacy.is_dir() and not target.exists():
            try:
                legacy.rename(target)
            except Exception:
                pass

    candidates.append(Path(base) / APP_NAME)
    candidates.append(Path(tempfile.gettempdir()) / APP_NAME)

    for candidate in candidates:
        if _writable_dir(candidate):
            return candidate
    return candidates[-1]


DATA_DIR = _default_data_dir()
DB_PATH = DATA_DIR / "index.db"

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".xml", ".html", ".htm",
    ".log", ".ini", ".cfg", ".conf", ".yaml", ".yml", ".rst", ".tex", ".srt", ".ass",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".c", ".cpp", ".h", ".hpp", ".cs",
    ".go", ".rs", ".rb", ".php", ".sql", ".sh", ".bat", ".cmd", ".ps1", ".vue",
}
DOCX_EXTS = {".docx", ".docm"}
PPTX_EXTS = {".pptx", ".pptm"}
XLSX_EXTS = {".xlsx", ".xlsm"}
PDF_EXTS = {".pdf"}
# 97-2003 / WPS 的老二进制格式，全部是 OLE2 复合文档（少数旧版 WPS 不是）
LEGACY_EXTS = {".doc", ".xls", ".ppt", ".wps", ".et", ".dps", ".dot", ".xlt", ".pot"}
SUPPORTED_EXTS = (TEXT_EXTS | DOCX_EXTS | PPTX_EXTS | XLSX_EXTS | PDF_EXTS | LEGACY_EXTS)

# 遍历时整枝剪掉的目录。判断标准只有一条：这里面的东西不是用户自己的资料。
# 版本库元数据、系统回收站、Python / Node 的依赖缓存都属于"重新生成得出来"，
# 收录进来只会把索引撑胖、把结果挤满。dist / build / env / .idea 这类
# 既是构建产物、又常被用户拿来当普通文件夹，所以不再跳过——跳过它们会让
# "明明存在却搜不到"重现。
SKIP_DIRS = {
    ".git", ".svn", ".hg", ".bzr", "node_modules", "__pycache__",
    ".venv", "venv", "$RECYCLE.BIN", "System Volume Information",
}
MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_PDF_PAGES = 300


def is_searchable_dir(name):
    """目录名是否值得走进去。

    隐藏目录（.git / .cache / .config 等）在资源管理器里默认不显示，
    里面多数是程序自己写的状态文件，一并跳过；其余目录一律递归。
    """
    if not name or name in SKIP_DIRS:
        return False
    if name.startswith("."):
        return False
    return True


# 便携依赖：若脚本同级目录下存在 lib\pypdf（离线解压好的库），优先从那里加载。
# 这样 Win7 机器不需要联网、不需要 pip，也不会污染系统 Python 的 site-packages。
def _vendor_root():
    """打包后依赖库里放哪儿。

    PyInstaller 会把 --add-data 放进去的东西解到 sys._MEIPASS（onefile 是临时
    目录，onedir 是 exe 旁边的 _internal），这时候 __file__ 已经不是真实路径了，
    照着脚本目录找 lib 会落空。
    """
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "lib"
    return Path(__file__).resolve().parent / "lib"


_VENDOR_LIB = _vendor_root()
if _VENDOR_LIB.is_dir():
    sys.path.insert(0, str(_VENDOR_LIB))

# 依赖加载失败的原始原因留着，自检时原样报出来——"组件缺失"这四个字对排查没用
PDF_ERROR = OLE_ERROR = XLRD_ERROR = None

try:
    from pypdf import PdfReader
    HAS_PDF = True
except Exception as _exc:
    PdfReader = None
    HAS_PDF = False
    PDF_ERROR = "%s: %s" % (type(_exc).__name__, _exc)

try:
    import olefile
    HAS_OLE = True
except Exception as _exc:
    olefile = None
    HAS_OLE = False
    OLE_ERROR = "%s: %s" % (type(_exc).__name__, _exc)

try:
    import xlrd
    HAS_XLRD = True
except Exception as _exc:
    xlrd = None
    HAS_XLRD = False
    XLRD_ERROR = "%s: %s" % (type(_exc).__name__, _exc)

CJK_PATTERN = re.compile(u"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
WORD_PATTERN = re.compile(r"[a-z0-9_]+")


def tokenize(text):
    """把正文切成检索用的词元。

    中文按二元组切分（"会议纪要" 变成 会议 / 议纪 / 纪要），英文与数字按整词小写。
    查询时用同样规则切分再拼成短语，即可实现子串匹配，
    并且不依赖 SQLite 的 trigram 分词器，SQLite 3.9 以上的 FTS5 都能跑。
    """
    if not text:
        return []
    lowered = text.lower()
    tokens = []
    pending = []
    index = 0
    length = len(lowered)
    while index < length:
        char = lowered[index]
        if CJK_PATTERN.match(char):
            pending.append(char)
            index += 1
            continue
        if pending:
            tokens.extend(_cjk_bigrams(pending))
            pending = []
        match = WORD_PATTERN.match(lowered, index)
        if match:
            tokens.append(match.group(0))
            index = match.end()
            continue
        index += 1
    if pending:
        tokens.extend(_cjk_bigrams(pending))
    return tokens


def _cjk_bigrams(chars):
    if len(chars) == 1:
        return [chars[0]]
    return [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]


def build_match_expression(query):
    """把用户输入转成 FTS5 查询表达式。空格分隔的多个词按 AND 组合。"""
    parts = []
    for term in query.split():
        tokens = tokenize(term)
        if not tokens:
            continue
        parts.append('"%s"' % " ".join(tokens))
    if not parts:
        return None
    return " AND ".join(parts)


def extract_text(path):
    """抽取文件正文。返回 (文本, 错误原因)。"""
    suffix = path.suffix.lower()
    try:
        if suffix in TEXT_EXTS:
            return _text_file(path), None
        if suffix in DOCX_EXTS:
            return _docx_text(path), None
        if suffix in PPTX_EXTS:
            return _ooxml_text(path, r"^ppt/slides/slide\d+\.xml$"), None
        if suffix in XLSX_EXTS:
            return _xlsx_text(path), None
        if suffix in PDF_EXTS:
            if not HAS_PDF:
                return "", "缺少 pypdf，无法解析 PDF"
            return _pdf_text(path), None
        if suffix in LEGACY_EXTS:
            return _legacy_text(path), None
        return "", "不支持的扩展名"
    except Exception as exc:
        return "", "%s: %s" % (type(exc).__name__, exc)


def _text_file(path):
    raw = path.read_bytes()
    if b"\x00" in raw[:8192]:
        return ""
    for encoding in ("utf-8-sig", "gb18030", "utf-16", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ""


def _docx_text(path):
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(str(path)) as archive:
        xml = archive.read("word/document.xml")
    root = ET.fromstring(xml)
    lines = []
    for para in root.iter():
        if not para.tag.endswith("}p"):
            continue
        pieces = [node.text for node in para.iter()
                  if node.tag.endswith("}t") and node.text]
        lines.append("".join(pieces))
    return "\n".join(lines)


def _ooxml_text(path, name_pattern):
    import xml.etree.ElementTree as ET

    pattern = re.compile(name_pattern)
    parts = []
    with zipfile.ZipFile(str(path)) as archive:
        for name in sorted(archive.namelist()):
            if not pattern.match(name):
                continue
            try:
                root = ET.fromstring(archive.read(name))
            except Exception:
                continue
            pieces = [node.text for node in root.iter()
                      if node.tag.endswith("}t") and node.text]
            parts.append(" ".join(pieces))
    return "\n".join(parts)


def _xlsx_text(path):
    import xml.etree.ElementTree as ET

    parts = []
    with zipfile.ZipFile(str(path)) as archive:
        for name in archive.namelist():
            if not (name == "xl/sharedStrings.xml" or name.startswith("xl/worksheets/sheet")):
                continue
            try:
                root = ET.fromstring(archive.read(name))
            except Exception:
                continue
            pieces = [node.text for node in root.iter()
                      if node.tag.endswith("}t") and node.text]
            if pieces:
                parts.append(" ".join(pieces))
    return "\n".join(parts)


def _pdf_text(path):
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return ""
    parts = []
    for page in reader.pages[:MAX_PDF_PAGES]:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(parts)


# --------------------------------------------------------------- 97-2003 / WPS

def _u16(blob, offset):
    return blob[offset] | (blob[offset + 1] << 8)


def _i32(blob, offset):
    value = (blob[offset] | (blob[offset + 1] << 8)
             | (blob[offset + 2] << 16) | (blob[offset + 3] << 24))
    return value - 0x100000000 if value & 0x80000000 else value


def _clean(text):
    return re.sub(u"[\x00-\x08\x0b-\x1f\x7f]", "", text).strip()


def _legacy_text(path):
    """抽取 .doc / .xls / .ppt / .wps / .et / .dps 的正文。

    Word、Excel、PowerPoint 的 97-2003 格式以及 WPS 的对应格式，本质都是 OLE2
    复合文档，只是内部流名不同。所以先看魔数，再按流名判断真实类型，
    这样即使文件被改名（.doc 存成 .wps）也能正确解析。
    """
    raw = path.read_bytes()
    if raw[:4] != b"\xd0\xcf\x11\xe0":
        # 不是 OLE2（例如 WPS 2000 的老格式），只能靠扫描可读文本兜底
        if path.suffix.lower() in (".xls", ".et") and HAS_XLRD:
            try:
                return _xls_text(path)
            except Exception:
                return _scan_readable(raw)
        return _scan_readable(raw)
    if not HAS_OLE:
        return _scan_readable(raw)

    workspace = olefile.OleFileIO(str(path))
    try:
        names = set()
        for entry in workspace.listdir():
            names.add(entry[-1])
        if "WordDocument" in names:
            return _doc_binary_text(workspace)
        if "Workbook" in names or "Book" in names:
            if HAS_XLRD:
                try:
                    return _xls_text(path)
                except Exception:
                    return _scan_readable(raw)
            return _scan_readable(raw)
        if "PowerPoint Document" in names:
            return _ppt_binary_text(workspace)
        # 流名不认识：把所有流里的可读文本都捞一遍
        chunks = []
        for entry in workspace.listdir():
            try:
                data = workspace.openstream(entry).read()
            except Exception:
                continue
            chunks.append(_scan_readable(data))
        return "\n".join(chunk for chunk in chunks if chunk)
    finally:
        try:
            workspace.close()
        except Exception:
            pass


def _doc_binary_text(workspace):
    """按 Word 97-2003 的分片表（piece table）还原正文。

    正文不是连续存放的，而是由若干分片拼成；分片表在 Table 流里，
    每片指向 WordDocument 流中的偏移，并标明是 8 位还是 UTF-16 编码。
    中文文档通常是 UTF-16 分片，所以直接按 utf-16-le 解码即可。
    """
    word = workspace.openstream("WordDocument").read()
    if len(word) < 0x01AA:
        return _scan_readable(word)

    flags = _u16(word, 0x000A)
    table_name = "1Table" if (flags >> 9) & 1 else "0Table"
    if not workspace.exists(table_name):
        table_name = "0Table" if table_name == "1Table" else "1Table"
    if not workspace.exists(table_name):
        return _scan_readable(word)
    table = workspace.openstream(table_name).read()

    fc_clx = _i32(word, 0x01A2)
    lcb_clx = _i32(word, 0x01A6)
    if fc_clx < 0 or lcb_clx <= 0 or fc_clx + lcb_clx > len(table):
        return _scan_readable(word)

    pcdt = _find_pcdt(table[fc_clx:fc_clx + lcb_clx])
    if not pcdt:
        return _scan_readable(word)

    pieces = []
    count = (len(pcdt) - 4) // 12
    if count <= 0:
        return _scan_readable(word)
    positions = [_i32(pcdt, 4 * index) for index in range(count + 1)]
    base = 4 * (count + 1)
    for index in range(count):
        length = positions[index + 1] - positions[index]
        if length <= 0 or base + 8 * index + 8 > len(pcdt):
            continue
        fc = _i32(pcdt, base + 8 * index + 2)
        if fc & 0x40000000:                      # 8 位字符（压缩分片）
            offset = (fc & 0x3FFFFFFF) // 2
            pieces.append(word[offset:offset + length].decode("cp1252", "ignore"))
        else:                                     # UTF-16 分片
            raw_piece = word[fc:fc + length * 2]
            pieces.append(raw_piece.decode("utf-16-le", "ignore"))

    text = _clean("\n".join(pieces))
    if len(text) < 8:
        return _scan_readable(word)
    return text


def _find_pcdt(clx):
    """在 Clx 结构里跳过 Prc 段落，取出分片表（Pcdt）。标签 2 即分片表。"""
    index = 0
    while index < len(clx):
        tag = clx[index]
        if tag == 1:                              # Prc：属性修改记录
            if index + 3 > len(clx):
                return None
            index += 3 + _u16(clx, index + 1)
            continue
        if tag == 2:                              # Pcdt：分片表
            length = _i32(clx, index + 1)
            if length <= 0:
                return None
            return clx[index + 5:index + 5 + length]
        return None
    return None


def _ppt_binary_text(workspace):
    """遍历 PowerPoint 记录流，收集文本原子（TextCharsAtom / TextBytesAtom）。

    .ppt 把每段文字存成独立的记录：0x0FA0 是 UTF-16 文本，0x0FA8 是 8 位文本。
    容器记录（类型标志低 4 位为 0xF）需要递归进去，否则拿不到幻灯片正文。
    """
    data = workspace.openstream("PowerPoint Document").read()
    collected = []
    _walk_ppt(data, 0, len(data), collected, 0)
    # 母版占位符会出现在每一页，留着会让“母版”这类词命中一堆无关幻灯片；
    # 纯星号的空文本原子也只是列表符号残留，一并丢掉
    collected = [chunk for chunk in collected
                 if u"单击此处编辑母版" not in chunk and chunk.strip(u" *\t\r\n")]
    text = _clean("\n".join(collected))
    if len(text) < 4:
        return _scan_readable(data)
    return text


def _walk_ppt(data, start, end, collected, depth):
    if depth > 12:
        return
    position = start
    while position + 8 <= end:
        version = _u16(data, position)
        record_type = _u16(data, position + 2)
        length = _i32(data, position + 4)
        body = position + 8
        if length < 0 or body + length > end:
            break
        if record_type == 0x0FA0:
            collected.append(data[body:body + length].decode("utf-16-le", "ignore"))
        elif record_type == 0x0FA8:
            collected.append(data[body:body + length].decode("cp1252", "ignore"))
        elif (version & 0x000F) == 0x000F:
            _walk_ppt(data, body, body + length, collected, depth + 1)
        position = body + length


def _xls_text(path):
    """用 xlrd 读 .xls（BIFF 格式）。单元格按行拼成制表符分隔的文本。"""
    workbook = xlrd.open_workbook(str(path), on_demand=True)
    parts = []
    try:
        for sheet in workbook.sheets():
            parts.append(sheet.name)
            for row_index in range(sheet.nrows):
                cells = []
                for cell in sheet.row(row_index):
                    value = cell.value
                    if value in ("", None):
                        continue
                    if isinstance(value, float) and value == int(value):
                        value = int(value)
                    cells.append(str(value))
                if cells:
                    parts.append("\t".join(cells))
    finally:
        try:
            workbook.release_resources()
        except Exception:
            pass
    return "\n".join(parts)


def _scan_readable(blob, limit=MAX_FILE_SIZE):
    """兜底抽取：从二进制里捞出成片的可读文本。

    用于旧版 WPS 格式、或 OLE 结构损坏的文件。宁可有噪声，也好过搜不到。
    """
    blob = blob[:limit]
    chunks = []
    for encoding in ("utf-16-le", "gb18030"):
        try:
            decoded = blob.decode(encoding, "ignore")
        except Exception:
            continue
        for run in re.findall(
                u"(?:[0-9A-Za-z\u4e00-\u9fff][0-9A-Za-z\u4e00-\u9fff ,.;:()\\-/%\u3000-\u303f]{5,})",
                decoded):
            if re.search(u"[0-9A-Za-z]", run) or len(run) >= 6:
                chunks.append(run.strip())
    seen = set()
    unique = []
    for chunk in chunks:
        if chunk and chunk not in seen:
            seen.add(chunk)
            unique.append(chunk)
    return "\n".join(unique)


class Store:
    """SQLite 存储层。正文存 docs.body，分词结果存 FTS5，两者用 rowid 对齐。

    docs 表现在同时收文件和文件夹：kind 区分两者，name 存小写后的名字，
    专门给「按名字搜」用。文件夹没有正文，所以不写 FTS，只靠自己那一行参与匹配。
    """

    def __init__(self, db_path=DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.fts_ready = True
        self._rebuilt = False
        self._init_schema()

    def _init_schema(self):
        with self.conn:
            try:
                self.conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.Error:
                pass
            self._migrate_if_needed()
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS folders ("
                " id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,"
                " added_at REAL, last_scan REAL)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS docs ("
                " id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,"
                " kind TEXT NOT NULL DEFAULT '%s', name TEXT,"
                " mtime REAL, size INTEGER, ext TEXT, body TEXT,"
                " indexed_at REAL)" % KIND_FILE)
            try:
                self.conn.execute(
                    "CREATE INDEX IF NOT EXISTS docs_name ON docs(name)")
            except sqlite3.Error:
                pass
            try:
                self.conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(tokens)")
            except sqlite3.Error:
                self.fts_ready = False
            self.conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema', ?)",
                (SCHEMA_VERSION,))
            if self._rebuilt:
                # 旧库结构对不上，docs 已清空。folders 保留，用户不用重新挑目录，
                # 但必须重扫一次才有名字可搜，所以留一个标记让界面提示。
                self.conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value)"
                    " VALUES ('needs_reindex', '1')")

    def _migrate_if_needed(self):
        """结构升级：只认能用的表，认不出就丢掉文档与全文索引后重建。

        这里刻意**不删 folders**：目录列表是用户的劳动成果，丢了要重新一个个点回来。
        """
        exists = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='docs'").fetchone()
        if not exists:
            return
        columns = [row[1] for row in
                   self.conn.execute("PRAGMA table_info(docs)").fetchall()]
        required = {"body", "indexed_at", "kind", "name"}
        if required.issubset(set(columns)):
            return
        self.conn.execute("DROP TABLE IF EXISTS fts")
        self.conn.execute("DROP TABLE IF EXISTS docs")
        self._rebuilt = True

    def needs_reindex(self):
        with self.lock:
            row = self.conn.execute(
                "SELECT value FROM meta WHERE key='needs_reindex'").fetchone()
        return bool(row and str(row["value"]) not in ("", "0"))

    def clear_needs_reindex(self):
        with self.lock:
            self.conn.execute("DELETE FROM meta WHERE key='needs_reindex'")
            self.conn.commit()

    def close(self):
        with self.lock:
            self.conn.close()

    def stats(self):
        with self.lock:
            documents = self.conn.execute(
                "SELECT COUNT(*) FROM docs WHERE kind=?", (KIND_FILE,)).fetchone()[0]
            directories = self.conn.execute(
                "SELECT COUNT(*) FROM docs WHERE kind=?", (KIND_DIR,)).fetchone()[0]
            folders = self.conn.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
            size = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {"documents": documents, "directories": directories,
                "folders": folders, "db_bytes": size}

    @staticmethod
    def _child_prefix(folder_path):
        """构造「该文件夹下所有条目」的 LIKE 前缀，分隔符按当前平台取。"""
        stripped = folder_path.rstrip("\\/")
        if not stripped:              # 根目录：/ 或 C:\ 被 rstrip 吃掉了
            stripped = folder_path
        return stripped + os.sep + "%"

    def list_folders(self):
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, path, last_scan FROM folders ORDER BY id").fetchall()
            result = []
            for row in rows:
                prefix = self._child_prefix(row["path"])
                count = self.conn.execute(
                    "SELECT COUNT(*) FROM docs WHERE kind=? AND path LIKE ?",
                    (KIND_FILE, prefix)).fetchone()[0]
                dirs = self.conn.execute(
                    "SELECT COUNT(*) FROM docs WHERE kind=? AND path LIKE ?",
                    (KIND_DIR, prefix)).fetchone()[0]
                result.append({"id": row["id"], "path": row["path"],
                               "count": count, "dirs": dirs,
                               "last_scan": row["last_scan"]})
        return result

    def add_folder(self, path):
        with self.lock:
            try:
                self.conn.execute(
                    "INSERT OR IGNORE INTO folders(path, added_at) VALUES (?, ?)",
                    (str(Path(path).resolve()), time.time()))
                self.conn.commit()
            except sqlite3.Error:
                pass

    def remove_folder(self, folder_id):
        with self.lock:
            row = self.conn.execute(
                "SELECT path FROM folders WHERE id = ?", (folder_id,)).fetchone()
            if not row:
                return 0
            prefix = self._child_prefix(row["path"])
            ids = [item[0] for item in self.conn.execute(
                "SELECT id FROM docs WHERE path LIKE ?", (prefix,)).fetchall()]
            for doc_id in ids:
                self.conn.execute("DELETE FROM fts WHERE rowid = ?", (doc_id,))
            self.conn.execute("DELETE FROM docs WHERE path LIKE ?", (prefix,))
            self.conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
            self.conn.commit()
        return len(ids)

    def clear_all(self):
        with self.lock:
            self.conn.execute("DELETE FROM fts")
            self.conn.execute("DELETE FROM docs")
            self.conn.execute("DELETE FROM folders")
            self.conn.commit()

    def _upsert(self, path, mtime, size, ext, body, kind=KIND_FILE):
        name = Path(path).name.lower()
        row = self.conn.execute("SELECT id FROM docs WHERE path = ?", (path,)).fetchone()
        if row:
            doc_id = row["id"]
            self.conn.execute(
                "UPDATE docs SET kind=?, name=?, mtime=?, size=?, ext=?, body=?,"
                " indexed_at=? WHERE id=?",
                (kind, name, mtime, size, ext, body, time.time(), doc_id))
            self.conn.execute("DELETE FROM fts WHERE rowid = ?", (doc_id,))
        else:
            cursor = self.conn.execute(
                "INSERT INTO docs(path, kind, name, mtime, size, ext, body, indexed_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (path, kind, name, mtime, size, ext, body, time.time()))
            doc_id = cursor.lastrowid
        if kind == KIND_FILE and self.fts_ready and body:
            self.conn.execute(
                "INSERT INTO fts(rowid, tokens) VALUES (?,?)",
                (doc_id, " ".join(tokenize(body))))
        return doc_id

    def _index_dir(self, path, stats, errors):
        """把一个子目录记进 docs。目录没有正文，只记名字与修改时间。"""
        key = str(path)
        try:
            info = path.stat()
        except OSError as exc:
            stats["failed"] += 1
            errors.append("%s: %s" % (key, exc))
            return
        with self.lock:
            row = self.conn.execute(
                "SELECT kind, mtime FROM docs WHERE path=?", (key,)).fetchone()
            if row and row["kind"] == KIND_DIR and row["mtime"] == info.st_mtime:
                stats["unchanged"] += 1
                return
            try:
                self._upsert(key, info.st_mtime, 0, "", "", kind=KIND_DIR)
                self.conn.commit()
                stats["dirs"] += 1
            except sqlite3.Error as exc:
                self.conn.rollback()
                errors.append("%s: %s" % (key, exc))

    def index_folder(self, folder, progress=None, should_stop=None):
        """递归扫描一个文件夹：每一级子目录与受支持的文档都入库。

        子目录本身也要收录。只收文件的话，一个"全是子文件夹"的目录
        会一条结果都搜不出来，用户看到的就是"搜什么都是空的"。
        """
        folder_path = Path(folder).resolve()
        stats = {"scanned": 0, "indexed": 0, "dirs": 0, "unchanged": 0,
                 "skipped": 0, "failed": 0, "removed": 0, "pdf_missing": 0}
        errors = []
        if not folder_path.exists():
            errors.append("%s 不存在" % folder)
            return stats, errors

        self.add_folder(str(folder_path))
        root = str(folder_path)
        root_key = root.rstrip("\\/") or root
        seen = set()
        stopped = False

        def on_walk_error(exc):
            errors.append("%s: %s" % (getattr(exc, "filename", "") or "?", exc))

        for current, dirnames, filenames in os.walk(root, onerror=on_walk_error):
            if should_stop and should_stop():
                stopped = True
                break
            dirnames[:] = sorted(name for name in dirnames if is_searchable_dir(name))
            current_path = Path(current)
            current_key = str(current_path)
            # 根目录自己由 folders 表代表，不再作为一条搜索结果出现
            if (current_key.rstrip("\\/") or current_key) != root_key:
                seen.add(current_key)
                self._index_dir(current_path, stats, errors)
            for filename in filenames:
                if filename.startswith(".") or filename.startswith("~$"):
                    continue
                file_path = Path(current) / filename
                suffix = file_path.suffix.lower()
                if suffix not in SUPPORTED_EXTS:
                    continue
                stats["scanned"] += 1
                try:
                    info = file_path.stat()
                except OSError:
                    continue
                if info.st_size > MAX_FILE_SIZE:
                    stats["skipped"] += 1
                    continue

                with self.lock:
                    row = self.conn.execute(
                        "SELECT id FROM docs WHERE path=? AND mtime=? AND size=?",
                        (str(file_path), info.st_mtime, info.st_size)).fetchone()
                if row:
                    seen.add(str(file_path))
                    stats["unchanged"] += 1
                    continue

                body, error = extract_text(file_path)
                if error and "pypdf" in error:
                    stats["pdf_missing"] += 1
                if not body.strip():
                    stats["failed"] += 1
                    continue

                with self.lock:
                    try:
                        self._upsert(str(file_path), info.st_mtime,
                                     info.st_size, suffix, body)
                        self.conn.commit()
                        seen.add(str(file_path))
                        stats["indexed"] += 1
                    except sqlite3.Error as exc:
                        self.conn.rollback()
                        errors.append("%s: %s" % (file_path, exc))
                if progress and stats["indexed"] % 5 == 0:
                    progress("正在索引第 %d 个：%s"
                             % (stats["indexed"], file_path.name))

        if not stopped:
            stats["removed"] = self._drop_stale(root, seen)
        with self.lock:
            self.conn.execute("UPDATE folders SET last_scan=? WHERE path=?",
                              (time.time(), root))
            self.conn.commit()
        if not stopped:
            self.clear_needs_reindex()
        if progress:
            progress("完成：新增 %d 篇文档、%d 个文件夹，未变 %d，失效移除 %d，失败 %d"
                     % (stats["indexed"], stats["dirs"], stats["unchanged"],
                        stats["removed"], stats["failed"]))
        return stats, errors

    def _drop_stale(self, root, seen):
        """删掉本次没有再见到的条目：文件被删、改名、或搬走之后不该还留在结果里。"""
        removed = 0
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, path FROM docs WHERE path LIKE ?",
                (self._child_prefix(root),)).fetchall()
            for row in rows:
                if row["path"] in seen:
                    continue
                self.conn.execute("DELETE FROM fts WHERE rowid = ?", (row["id"],))
                self.conn.execute("DELETE FROM docs WHERE id = ?", (row["id"],))
                removed += 1
            if removed:
                self.conn.commit()
        return removed

    def _name_hits(self, lowered_terms, phrase, limit):
        """名字与路径匹配，返回 [(row, 分数)]。

        先按 name 列匹配（真正的文件/文件夹名字），不够数再按完整路径补一轮，
        这样搜「出差」既能找到名为 出差 的文件夹，也能找到 出差/2024/报告.docx。
        """
        if not lowered_terms:
            return []
        like = [_like_pattern(term) for term in lowered_terms]
        clause = " AND ".join(["name LIKE ? ESCAPE '\\'"] * len(like))
        try:
            rows = self.conn.execute(
                "SELECT path, kind, name FROM docs WHERE " + clause +
                " ORDER BY length(name), name LIMIT ?", like + [limit]).fetchall()
        except sqlite3.Error:
            rows = []
        scored = []
        for row in rows:
            name = row["name"] or ""
            if name == phrase:
                score = 100
            elif name.startswith(phrase):
                score = 80
            else:
                score = 60
            scored.append((row, score))
        if len(scored) >= limit:
            return scored
        path_clause = " AND ".join(["path LIKE ? ESCAPE '\\'"] * len(like))
        try:
            more = self.conn.execute(
                "SELECT path, kind, name FROM docs WHERE " + path_clause +
                " LIMIT ?", like + [limit]).fetchall()
        except sqlite3.Error:
            more = []
        known = set(row["path"] for row, _ in scored)
        for row in more:
            if row["path"] in known:
                continue
            known.add(row["path"])
            scored.append((row, 40))
        return scored

    def _body_hits(self, query, limit):
        """正文匹配，返回 {路径: 正文}。FTS 不可用或没命中时退回 LIKE。"""
        rows = []
        expression = build_match_expression(query)
        if self.fts_ready and expression:
            try:
                rows = self.conn.execute(
                    "SELECT d.path, d.body FROM fts JOIN docs d ON d.id = fts.rowid"
                    " WHERE fts MATCH ? ORDER BY rank LIMIT ?",
                    (expression, limit)).fetchall()
            except sqlite3.Error:
                rows = []
        if not rows:
            rows = self.conn.execute(
                "SELECT path, body FROM docs WHERE kind=? AND body LIKE ? ESCAPE '\\'"
                " LIMIT ?", (KIND_FILE, _like_pattern(query), limit)).fetchall()
        hits = {}
        for row in rows:
            path = row["path"]
            if path not in hits:
                hits[path] = row["body"] or ""
        return hits

    def search(self, query, limit=80):
        """先按名字、再按上级目录名、最后按正文，依次给出结果。

        文件和文件夹同等对待：文件夹没有正文，只参与名字与路径两类匹配。
        """
        query = (query or "").strip()
        if not query:
            return []
        terms = [term for term in re.split(r"\s+", query) if term]
        lowered_terms = [term.lower() for term in terms]
        phrase = " ".join(lowered_terms)

        with self.lock:
            name_hits = self._name_hits(lowered_terms, phrase, limit * 3)
            body_hits = self._body_hits(query, limit * 2)

        name_hits.sort(key=lambda entry: (-entry[1], len(entry[0]["name"] or ""),
                                          entry[0]["name"] or ""))
        results = []
        seen = set()
        positions = {}
        for row, _score in name_hits:
            path = row["path"]
            if path in seen:
                continue
            seen.add(path)
            is_dir = row["kind"] == KIND_DIR
            positions[path] = len(results)
            results.append({"path": path,
                            "snippet": u"文件夹" if is_dir else u"（文件名命中）",
                            "kind": "dir" if is_dir else "name",
                            "is_dir": is_dir})

        for path, body in body_hits.items():
            snippet = _plain_snippet(body, query)
            if path in positions:
                # 名字命中的文件如果正文也命中，把片段换成真正的内容摘要
                results[positions[path]]["snippet"] = snippet
                continue
            if path in seen:
                continue
            seen.add(path)
            results.append({"path": path, "snippet": snippet,
                            "kind": "body", "is_dir": False})
        return results[:limit]


def _like_pattern(term):
    """把用户输入包成 LIKE 模式，顺便转义 % 与 _。

    不转义的话，搜「100%」会把 % 当通配符，搜「a_b」会连 aXb 一起命中。
    """
    escaped = (term.replace("\\", "\\\\").replace("%", "\\%")
               .replace("_", "\\_"))
    return "%" + escaped + "%"


def _plain_snippet(body, query, radius=36):
    lowered = body.lower()
    terms = [term for term in query.lower().split() if term]
    if not terms:
        terms = [query.lower()]
    anchor = -1
    anchor_term = terms[0]
    for term in terms:
        position = lowered.find(term)
        if position >= 0:
            anchor = position
            anchor_term = term
            break
    if anchor < 0:
        return body[:110].replace("\n", " ")

    start = max(0, anchor - radius)
    end = min(len(body), anchor + len(anchor_term) + radius)
    window = body[start:end].replace("\n", " ")
    window_lower = window.lower()
    marks = []
    for term in terms:
        cursor = 0
        while True:
            found = window_lower.find(term, cursor)
            if found < 0:
                break
            marks.append((found, found + len(term)))
            cursor = found + len(term)
    if not marks:
        return window
    marks.sort()
    merged = []
    for begin, finish in marks:
        if merged and begin <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], finish))
        else:
            merged.append((begin, finish))
    pieces = []
    cursor = 0
    for begin, finish in merged:
        pieces.append(window[cursor:begin])
        pieces.append("[[" + window[begin:finish] + "]]")
        cursor = finish
    pieces.append(window[cursor:])
    return "".join(pieces)


def _dir_summary(path):
    """预览面板里给文件夹一行"装着什么"，读不到就直说读不到。"""
    try:
        entries = list(os.scandir(str(path)))
    except OSError:
        return u"无法读取（可能已删除或没有权限）"
    folders = files = 0
    for entry in entries:
        try:
            if entry.is_dir():
                folders += 1
            else:
                files += 1
        except OSError:
            continue
    total = folders + files
    if total == 0:
        return u"空文件夹"
    return u"%d 个子文件夹、%d 个文件，共 %d 项" % (folders, files, total)


def open_path(path):
    """用系统默认程序打开文件。Windows 用 startfile，Linux 用 xdg-open。"""
    target = str(path)
    try:
        if IS_WINDOWS:
            os.startfile(target)
        else:
            subprocess.Popen(["xdg-open", target],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def reveal_path(path):
    """在文件管理器里定位文件。

    Windows 用 explorer /select；Linux 没有统一的“选中某个文件”接口，
    退一步打开所在目录——这仍然比直接打开文件更有用。
    """
    target = Path(path)
    try:
        if IS_WINDOWS:
            subprocess.Popen(["explorer", "/select,", str(target)])
        else:
            folder = target.parent if target.parent.exists() else Path.home()
            subprocess.Popen(["xdg-open", str(folder)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def run_cli(argv):
    command = argv[1] if len(argv) > 1 else "gui"
    # 自检必须在建库之前跑：库都建不出来的时候，恰恰最需要看到诊断结果
    if command == "doctor":
        return doctor()
    store = Store()

    if command == "index":
        default_folder = Path.home() / "Documents"
        if not default_folder.is_dir():
            default_folder = Path.home()          # Linux 上常是“文档”或直接放主目录
        folders = argv[2:] or [str(default_folder)]
        for folder in folders:
            stats, errors = store.index_folder(
                folder, progress=lambda message: print(message, flush=True))
            print("【%s】扫描 %d 篇文档、%d 个子文件夹，新增 %d，未变 %d，"
                  "失效移除 %d，跳过 %d，失败 %d"
                  % (folder, stats["scanned"], stats["dirs"], stats["indexed"],
                     stats["unchanged"], stats["removed"], stats["skipped"],
                     stats["failed"]))
            for line in errors[:3]:
                print("  " + line)
        store.close()
        return 0

    if command == "search":
        query = " ".join(argv[2:])
        if not query:
            print("请提供关键词")
            return 1
        for item in store.search(query):
            label = "[文件夹] " if item.get("is_dir") else ""
            print(label + item["path"])
            if item["snippet"]:
                print("    " + item["snippet"][:160])
        store.close()
        return 0

    if command == "reset":
        store.clear_all()
        print("索引已清空，索引库文件保留在：%s" % store.db_path)
        store.close()
        return 0

    if command == "stats":
        data = store.stats()
        print("文档数 %d，子文件夹 %d，索引文件夹 %d，索引体积 %.1f MB"
              % (data["documents"], data["directories"], data["folders"],
                 data["db_bytes"] / 1024 / 1024))
        for folder in store.list_folders():
            print("  %s  (%d 篇文档 / %d 个子文件夹)"
                  % (folder["path"], folder["count"], folder["dirs"]))
        store.close()
        return 0

    if command == "selftest":
        store.close()
        return selftest()

    store.close()
    return run_gui()


def selftest():
    import tkinter as tk
    try:
        root = tk.Tk()
        root.withdraw()
        app = SearchWindow(root)
        root.update_idletasks()
        root.update()
        app.store.close()
        root.destroy()
        print("界面自检通过：窗口构建未抛异常")
        return 0
    except Exception as exc:
        print("界面自检失败：%s: %s" % (type(exc).__name__, exc))
        return 1


# ============================================================ 诊断

def _module_version(name):
    """取一个依赖的版本号。打包后 dist-info 可能被裁掉，所以两条路都试。"""
    try:
        from importlib import metadata
        return metadata.version(name)
    except Exception:
        pass
    module = sys.modules.get(name)
    for attr in ("__version__", "VERSION", "version"):
        value = getattr(module, attr, None)
        if isinstance(value, str):
            return value
    return u"未知"


def _fts5_available():
    try:
        probe = sqlite3.connect(":memory:")
        try:
            probe.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
            return True
        finally:
            probe.close()
    except Exception:
        return False


def _collect_doctor_report():
    """把「能不能跑」拆成一条条可以直接判断的检查项。

    用户报「打不开」的时候，没有这份东西就只能靠猜；有了它，缺什么一眼可见。
    """
    report = [u"%s 自检报告" % APP_NAME, u"-" * 40]
    problems = []
    frozen = bool(getattr(sys, "frozen", False))
    report.append(u"版本：%s（索引结构 %s）" % (APP_VERSION, SCHEMA_VERSION))
    report.append(u"运行方式：%s" % (u"打包版" if frozen else u"源码运行"))
    bits = 64 if struct.calcsize("P") * 8 == 64 else 32
    report.append(u"Python：%s（%d 位）" % (sys.version.split()[0], bits))
    report.append(u"系统：%s %s" % (sys.platform, _os_version()))
    report.append(u"程序目录：%s" % _exe_dir())
    report.append(u"数据目录：%s（%s）" % (
        DATA_DIR, u"可写" if _writable_dir(DATA_DIR) else u"不可写"))
    if not _writable_dir(DATA_DIR):
        problems.append(u"数据目录不可写，索引无法保存")

    report.append(u"索引库：%s" % DB_PATH)
    try:
        probe = Store(DB_PATH)
        data = probe.stats()
        pending = probe.needs_reindex()
        probe.close()
        report.append(u"索引内容：%d 篇文档 / %d 个子文件夹 / %d 个索引文件夹"
                      % (data["documents"], data["directories"], data["folders"]))
        if pending:
            report.append(u"索引状态：结构已升级，尚未重建（打开程序后会提示重建）")
    except Exception as exc:
        problems.append(u"索引库无法打开：%s" % exc)
        report.append(u"索引内容：打不开（%s）" % exc)

    report.append(u"SQLite：%s（FTS5 %s）"
                  % (sqlite3.sqlite_version,
                     u"可用" if _fts5_available() else u"不可用"))
    if not _fts5_available():
        problems.append(u"SQLite 缺少 FTS5，只能退回逐字匹配，慢且易漏")

    for label, flag, version, detail in (
            (u"pypdf（PDF）", HAS_PDF, _module_version("pypdf"), PDF_ERROR),
            (u"olefile（doc/xls/ppt）", HAS_OLE, _module_version("olefile"), OLE_ERROR),
            (u"xlrd（xls）", HAS_XLRD, _module_version("xlrd"), XLRD_ERROR)):
        report.append(u"%s：%s %s" % (label, u"已加载" if flag else u"缺失", version))
        if not flag:
            problems.append(u"%s 组件缺失" % label)
            if detail:
                report.append(u"    原因：%s" % detail)

    if _TK_OK:
        report.append(u"图形界面：Tk %s" % str(tk.TkVersion))
    else:
        problems.append(u"缺少 tkinter，图形界面无法启动")
        report.append(u"图形界面：缺失 tkinter")

    report.append(u"-" * 40)
    if problems:
        report.append(u"结论：发现 %d 个问题" % len(problems))
        for line in problems:
            report.append(u"  · " + line)
    else:
        report.append(u"结论：各项检查通过")
    return report, problems


def _os_version():
    """Windows 10 和 11 的主版本号都是 10，只能看 build 号：22000 起是 11。"""
    if IS_WINDOWS:
        try:
            info = sys.getwindowsversion()
            name = "Windows 11" if info.build >= 22000 else "Windows %d" % info.major
            return "%s（%d.%d.%d）" % (name, info.major, info.minor, info.build)
        except Exception:
            return "Windows"
    return os.name


def _exe_dir():
    """程序所在目录。源码运行时是脚本目录，别报解释器目录。"""
    if not getattr(sys, "frozen", False):
        return BASE_DIR
    try:
        return Path(sys.executable).resolve().parent
    except Exception:
        return BASE_DIR


def doctor():
    """打印自检结果，并把同一份内容写到文件里。

    窗口程序没有控制台，print 出去的内容用户看不到，所以必须落盘。
    """
    report, problems = _collect_doctor_report()
    text = "\n".join(report)
    print(text)
    written = []
    for target in (_exe_dir() / u"诊断报告.txt", DATA_DIR / u"诊断报告.txt"):
        try:
            target.write_text(text, encoding="utf-8-sig")
            written.append(target)
        except Exception:
            continue
    for target in written:
        print(u"报告已写入：%s" % target)
    return 1 if problems else 0


def _write_crash_log(detail):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for base in (_exe_dir(), DATA_DIR, Path(tempfile.gettempdir())):
        try:
            Path(base).mkdir(parents=True, exist_ok=True)
            path = Path(base) / ("crash-%s.log" % stamp)
            path.write_text(detail, encoding="utf-8-sig")
            return path
        except Exception:
            continue
    return None


def _report_fatal(detail, log_path):
    """启动阶段就炸的情况：至少让用户看到一句话和一个日志路径。

    打包成窗口程序后没有控制台，异常直接静默退出——这正是"双击没反应"的来源。
    """
    last = [line for line in detail.strip().splitlines() if line.strip()]
    head = last[-1][:300] if last else u"未知错误"
    message = u"程序没能启动：\n\n%s\n\n详细信息：%s" % (
        head, str(log_path) if log_path else u"（日志写入失败）")
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(u"%s 启动失败" % APP_NAME, message)
        root.destroy()
    except Exception:
        try:
            sys.stderr.write(message + "\n")
        except Exception:
            pass


# 字体：界面里所有字都走这里的候选链。
#
# 用衬线体（宋体一路）：中文走思源宋体 / 华文宋体 / 宋体，西文交给它们自带的
# 衬线字形。优先选字重齐全、带 hinting 的版本——10pt 下的中文，字重缺一档
# 就会糊；思源宋体只装了 Heavy 的机器上反而不能选，那样整屏都会变粗体。
# 一个候选都不存在时退回 Tk 默认字体，至少不会出现豆腐块。
# 保持改字体之前的那条链：Windows 上落到微软雅黑，其余平台落到各自系统黑体。
# 这就是「当前默认」的观感，字体组合里 classic 一项不带额外设置、直接用它。
FONT_CANDIDATES = (
    "Microsoft YaHei UI", "Microsoft YaHei",
    "MiSans", "HarmonyOS Sans SC", "OPPOSans", "Alibaba PuHuiTi 3.0",
    "PingFang SC", "Noto Sans SC", "Noto Sans CJK SC",
    "Source Han Sans SC", "Source Han Sans CN",
    "Sarasa Gothic SC", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
    "DejaVu Sans",
)
# macOS / Linux 上换成系统自带的黑体，MiSans 这类放在后面兜底。
FONT_CANDIDATES_MACOS = (
    "PingFang SC", "Hiragino Sans GB", "MiSans", "Noto Sans SC",
    "Source Han Sans SC", "Microsoft YaHei UI", "DejaVu Sans",
)
FONT_CANDIDATES_LINUX = (
    "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC",
    "Source Han Sans CN", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei",
    "MiSans", "DejaVu Sans",
)
# 标题用衬线：页头与卡片标题带一点书卷气，正文仍然是黑体，小字号才清楚。
# Windows 上没有思源宋体时落到系统自带的宋体（SimSun），名字统一由候选链兜底。
FONT_CANDIDATES_SERIF = (
    # 预览是 Chrome 拿「思源宋体 Heavy」凑 600 字重：字形和墨量都对得上。
    # 华文宋体/华文中宋是另一套字面，宽度和笔画形状都不同，不能混用。
    "Source Han Serif SC Heavy", "Source Han Serif SC", "Noto Serif SC",
    "Songti SC", "STSong", "华文宋体", "华文中宋", "宋体", "SimSun",
)
FONT_CANDIDATES_SERIF_MACOS = (
    "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC",
    "PingFang SC",
)
FONT_CANDIDATES_SERIF_LINUX = (
    "Noto Serif CJK SC", "Noto Serif SC", "Source Han Serif SC",
    "AR PL UMing CN", "DejaVu Serif",
)
_ui_font_family = None


def _platform_asset():
    """返回 (图标资源名, 平台文案)。目前只做 Windows 两档，其余平台暂不显示。"""
    if not IS_WINDOWS:
        return None, u""
    try:
        major = sys.getwindowsversion().major
    except Exception:
        major = 10
    if major >= 10:
        return "windows11", u"Windows 10 / 11"
    return "windows", u"Windows 7 / 8"


def resolve_ui_font(root):
    """挑一个系统里真实存在的中文字体，并把它设成 Tk 的默认字体。

    Entry / Treeview 这些原生控件用的是 TkDefaultFont 之类的命名字体，
    只改自己画的控件不改它们，同一个窗口里就会出现两种字体。
    """
    global _ui_font_family, _ui_font_display
    try:
        import tkinter.font as tkfont
        available = set(tkfont.families(root))
    except Exception:
        available = set()
    if IS_MACOS:
        candidates = FONT_CANDIDATES_MACOS
        serif_candidates = FONT_CANDIDATES_SERIF_MACOS
    elif IS_WINDOWS:
        candidates = FONT_CANDIDATES
        serif_candidates = FONT_CANDIDATES_SERIF
    else:
        candidates = FONT_CANDIDATES_LINUX
        serif_candidates = FONT_CANDIDATES_SERIF_LINUX
    for name in candidates:
        if name in available:
            _ui_font_family = name
            break
    else:
        _ui_font_family = "TkDefaultFont"
    _ui_font_display = None
    for name in serif_candidates:
        if name in available:
            _ui_font_display = name
            break
    if _ui_font_family != "TkDefaultFont":
        try:
            import tkinter.font as tkfont
            for alias in ("TkDefaultFont", "TkTextFont", "TkMenuFont",
                          "TkHeadingFont", "TkCaptionFont", "TkSmallCaptionFont",
                          "TkTooltipFont", "TkIconFont"):
                try:
                    tkfont.nametofont(alias).configure(
                        family=_ui_font_family, size=10 + FONT_SIZE_BOOST)
                except Exception:
                    pass
        except Exception:
            pass
    return _ui_font_family


# 字号补偿：衬线体在同样磅值下比黑体显得小一圈。默认字体是无衬线，这里先归零；
# 等字体选择功能做出来，衬线选项再单独给自己加 1pt。
FONT_SIZE_BOOST = 0

# 标题与正文可以是两套字：衬线标题配无衬线正文是编辑类产品的常见做法，
# 既保留标题的气质，又不牺牲小字号的清晰度。
FONT_ROLE_DISPLAY = "display"
FONT_ROLE_BODY = "body"
_ui_font_display = None


def _font(size, weight=None, role=FONT_ROLE_BODY):
    """字号按设计稿的像素值走。

    传进来的 size 是"点"，乘 4/3 换成 96dpi 下的像素，再用负数告诉 Tk
    这个数是像素而不是点。这样无论系统缩放是 100% 还是 150%，控件里的
    字号都和 1180px 画布上的设计稿一一对应，不会整体放大一圈。
    """
    family = _ui_font_family
    if role == FONT_ROLE_DISPLAY and _ui_font_display:
        family = _ui_font_display
    family = family or "TkDefaultFont"
    pixels = max(1, int(round((size + FONT_SIZE_BOOST) * 96.0 / 72.0)))
    if weight:
        return (family, -pixels, weight)
    return (family, -pixels)


# ============================================================ 外观

# tkinter 只在真正要画界面时才需要。命令行模式（index/search/stats）即使机器上
# 没装 python3-tk 也要能跑，所以这里不能硬失败。
try:
    import tkinter as tk
    from tkinter import ttk
except Exception:
    tk = None
    ttk = None

_TK_OK = tk is not None
_BASE_FRAME = tk.Frame if _TK_OK else object
_BASE_CANVAS = tk.Canvas if _TK_OK else object

SETTINGS_PATH = DATA_DIR / "settings.json"


def _load_settings():
    try:
        # utf-8-sig：用记事本另存的 JSON 常带 BOM，按 utf-8 读会直接抛异常，
        # 设置就被整份丢掉了
        with open(str(SETTINGS_PATH), "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_setting(key, value):
    data = _load_settings()
    if data.get(key) == value:
        return
    data[key] = value
    try:
        if not DATA_DIR.is_dir():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(str(SETTINGS_PATH), "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except Exception:
        pass


def _human_size(size):
    """把字节数换成好读的单位。

    索引库空的时候只有二十几 KB，用 MB 一位小数会显示成 0.0，看着像出错，
    所以小体积一律按 KB 显示。
    """
    try:
        size = float(size)
    except (TypeError, ValueError):
        size = 0.0
    if size < 1024:
        return "%d B" % int(size)
    if size < 1024 * 1024:
        return "%.0f KB" % (size / 1024.0)
    if size < 1024 * 1024 * 1024:
        return "%.1f MB" % (size / 1048576.0)
    return "%.2f GB" % (size / 1073741824.0)



class Theme:
    """配色、圆角与阴影。

    只有一套外观（macOS 观感：大圆角卡片、灰底白卡、系统蓝），
    MODE 两档：light / dark。

    圆角统一从 METRICS 取，而且是「连续曲率」圆角（见 _corner_offsets），
    不是圆弧接直线：曲率从角上渐变到 0，所以再大的半径也不会出现拼接的折点。
    嵌套的时候内层 = 外层 - 间隙，两个角才是同心的。
    """

    # 深色遮罩层数：卡片下沿露出的软投影高度
    SHADOW_DROP = 3

    PALETTES = {
        ("mac", "light"): {
            # 纸感档案：暖白纸底、白卡、深墨字、克制的靛蓝。
            # 侧栏与内容同色，只靠 1px 线和留白分区。
            "BG": "#F3F1EB", "SIDEBAR": "#F3F1EB", "CARD": "#FFFFFF",
            "BORDER": "#E3DFD5", "HAIRLINE": "#EBE7DD",
            "TEXT": "#1B1A17", "MUTED": "#67635A", "FAINT": "#938E82",
            "ACCENT": "#1F4FD8", "ACCENT_HOVER": "#3A66E6",
            "ACCENT_PRESS": "#173FB0", "ACCENT_OFF": "#C3CEEE",
            "ACCENT_SOFT": "#E9EDFB", "ON_ACCENT": "#FFFFFF",
            # 选中底色是 accent 9% 压在纸底上的实测值，比 ACCENT_SOFT 更灰一点
            "NAV_ON": "#DFE2EA", "NAV_HOVER": "#EDEAE2",
            "BTN": "#FFFFFF", "BTN_HOVER": "#F7F5EF", "BTN_PRESS": "#EFECE3",
            "FIELD": "#FFFFFF", "FIELD_BORDER": "#DCD6C8",
            "SEG_BG": "#ECE9E1", "SEG_ON": "#FFFFFF",
            "SEG_ON_FG": "#1B1A17",
            "SELECT": "#E4E9F8", "SELECT_FG": "#1B1A17",
            "SCROLL": "#CFC9BA", "SCROLL_HOVER": "#B3AC9C",
            "HL_BG": "#F5DE9E", "HL_FG": "#5A3B00",
            "ZEBRA": "#FFFFFF", "HEADING": "#FFFFFF",
            "DANGER": "#C5443B", "PREVIEW": "#FAF8F3", "SHADOW": "#D9D3C5",
            "TILE_BG": "#FAF8F3",
            "FOLDER_SOFT": "#EDF1FF", "FOLDER_COLOR": "#3556C9",
            "MD_SOFT": "#E8F4FF", "MD_COLOR": "#1D6FB8",
            "TXT_SOFT": "#F1EFE9", "TXT_COLOR": "#6B675E",
        },
        ("mac", "dark"): {
            "BG": "#171614", "SIDEBAR": "#171614", "CARD": "#211F1B",
            "BORDER": "#35322B", "HAIRLINE": "#302D27",
            "TEXT": "#F4F1EA", "MUTED": "#A8A298", "FAINT": "#7E786E",
            "ACCENT": "#7EA0FF", "ACCENT_HOVER": "#99B5FF",
            "ACCENT_PRESS": "#6A8DF0", "ACCENT_OFF": "#3B4A75",
            "ACCENT_SOFT": "#2A3047", "ON_ACCENT": "#FFFFFF",
            "NAV_ON": "#2A3047", "NAV_HOVER": "#2B2822",
            "BTN": "#2B2822", "BTN_HOVER": "#35312A", "BTN_PRESS": "#3F3A31",
            "FIELD": "#26231E", "FIELD_BORDER": "#3E3A32",
            "SEG_BG": "#2B2822", "SEG_ON": "#3B362D",
            "SEG_ON_FG": "#F4F1EA",
            "SELECT": "#2B3040", "SELECT_FG": "#F4F1EA",
            "SCROLL": "#4A453B", "SCROLL_HOVER": "#625B4E",
            "HL_BG": "#6B5200", "HL_FG": "#FFE7A3",
            "ZEBRA": "#211F1B", "HEADING": "#211F1B",
            "DANGER": "#FF6B61", "PREVIEW": "#26231E", "SHADOW": "#0B0A09",
            "TILE_BG": "#26231E",
            "FOLDER_SOFT": "#2B3552", "FOLDER_COLOR": "#9DB8FF",
            "MD_SOFT": "#1D2A38", "MD_COLOR": "#8CCBFF",
            "TXT_SOFT": "#2A2822", "TXT_COLOR": "#B8B2A8",
        },
    }

    # 卡片 16 / 控件 10 / 输入框 12 / 导航 10：整套是同一把尺子，
    # 内层取外层减间隙，看起来才是同心的。
    METRICS = {
        "mac": {"RADIUS_CARD": 16, "RADIUS_CTRL": 10, "RADIUS_FIELD": 12,
                "RADIUS_NAV": 9, "RADIUS_INNER": 10,
                "PAD_CARD": 16, "GAP": 14, "ROW_H": 34,
                "NAV_W": 216, "USE_ZEBRA": False, "CORNER_N": 2.6,
                "SHADOW_DROP": 3},
    }

    STYLE = "mac"
    MODE = "light"

    @classmethod
    def apply(cls, style=None, mode=None):
        # 只剩一套风格。旧配置里可能存着 modern / classic / compact，
        # 读进来一律当 mac，不然 PALETTES 取不到键会直接抛 KeyError
        style = "mac"
        mode = str(mode or cls.MODE).lower()
        if mode not in ("light", "dark"):
            mode = "light"
        for key, value in cls.PALETTES[(style, mode)].items():
            setattr(cls, key, value)
        for key, value in cls.METRICS[style].items():
            setattr(cls, key, value)
        cls.STYLE = style
        cls.MODE = mode
        return cls.STYLE, cls.MODE


Theme.apply("mac", "light")



_RGB_CACHE = {}


def _under_of(widget, fallback=None):
    """取一个控件的底色，取不到可用的十六进制值就退回主题色。

    Toplevel 没显式设过 bg 时 cget 返回的是 "SystemButtonFace" 这种系统色名，
    _rgb() 认不了它，硬用会在生成贴图时炸掉。
    """
    try:
        value = widget.cget("bg")
    except Exception:
        value = None
    if isinstance(value, str) and value.startswith("#") and len(value) in (4, 7):
        return value
    return fallback or getattr(Theme, "BG", "#FFFFFF")


def _rgb(color):
    key = color
    cached = _RGB_CACHE.get(key)
    if cached is not None:
        return cached
    text = str(color).lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    value = (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    if len(_RGB_CACHE) > 4000:
        _RGB_CACHE.clear()
    _RGB_CACHE[key] = value
    return value


_MIX_CACHE = {}


def _mix(color_a, color_b, weight_a):
    """按比例混两个颜色，weight_a 是 a 占多少（0~1）。

    圆角逐像素调用它（一张卡片上千次），结果缓存起来；weight 按千分位
    量化，覆盖率本身就只到 1/256 级别，量化不会看出差别。
    """
    step = int(weight_a * 1000 + 0.5)
    key = (color_a, color_b, step)
    cached = _MIX_CACHE.get(key)
    if cached is not None:
        return cached
    ar, ag, ab = _rgb(color_a)
    br, bg, bb = _rgb(color_b)
    weight = step / 1000.0
    value = "#%02x%02x%02x" % (
        int(ar * weight + br * (1.0 - weight) + 0.5),
        int(ag * weight + bg * (1.0 - weight) + 0.5),
        int(ab * weight + bb * (1.0 - weight) + 0.5))
    if len(_MIX_CACHE) > 20000:
        _MIX_CACHE.clear()
    _MIX_CACHE[key] = value
    return value


def _corner_offsets(radius, n):
    """连续曲率圆角的每行缩进（只用于参考曲线形状，绘制走 _corner_coverage）。

    角的中心在 (radius, radius)，边界满足
        ((r-dx)/r)^n + ((r-dy)/r)^n = 1
    n=2 就是正圆；n 略大于 2 时曲率从角上平滑衰减到 0，弧线是「渐变成」直线的
    而不是圆弧硬接直线，这就是苹果那种圆角的形状。

    注意这里算的是 dx = r - r*(1-((r-dy)/r)^n)^(1/n)，
    不是 dx = r*(1-(dy/r)^n)^(1/n)——后者是拿角点当圆心的凹曲线，
    画出来角是往内塌的。
    """
    offsets = []
    power = float(n or 2.0)
    span = max(1.0, float(radius - 1))
    for index in range(radius):
        # v：从上边往下，0 在直边上，1 在圆角底部
        v = index / span
        inner = 1.0 - v
        if inner <= 0.0:
            offsets.append(0.0)
            continue
        u = (1.0 - inner ** power) ** (1.0 / power)
        offsets.append(radius * (1.0 - u))
    return offsets


_COVER_CACHE = {}


def _corner_coverage(radius, n, inset=0.0, samples=48):
    """左上角 radius×radius 区域内每个像素的覆盖率（0~1）。

    圆角在这个区域里，边界是一条 x = e(y) 的单调曲线：一行之内左边全在外、
    右边全在内，所以不必做二维采样——把每一行竖着切 samples 刀，对每个像素
    求「这条竖线有多长落在形状里」的平均值就行。横向是连续的分数，纵向
    够密，边缘就不会出现台阶（4×4 格点采样只有 17 级灰，放大看就是锯齿）。

    inset>0 表示向内缩进 inset 之后的内轮廓（描边内侧那条），用来把描边
    和填充拆开。
    """
    key = (radius, n, round(float(inset), 2), samples)
    cached = _COVER_CACHE.get(key)
    if cached is not None:
        return cached

    power = float(n or 2.0)
    outer = float(max(1, radius))
    inner = max(0.5, outer - float(inset))
    step = 1.0 / samples
    matrix = []
    for y in range(radius):
        # 这一行里每个子采样位置的边界 x 坐标
        edges = []
        for index in range(samples):
            py = y + (index + 0.5) * step
            b = (outer - py) / inner
            if b <= 0.0:
                edges.append(0.0)
                continue
            if b > 1.0:
                edges.append(outer)
                continue
            a = (1.0 - b ** power) ** (1.0 / power)
            edges.append(outer - inner * a)
        row = []
        for x in range(radius):
            total = 0.0
            for edge in edges:
                span = x + 1.0 - edge
                if span > 0.0:
                    total += 1.0 if span > 1.0 else span
            row.append(total * step)
        matrix.append(row)

    if len(_COVER_CACHE) > 240:
        _COVER_CACHE.clear()
    _COVER_CACHE[key] = matrix
    return matrix


# 生成好的贴图按尺寸缓存，窗口拖动缩放时不至于每次都重算
_PHOTO_CACHE = {}
_PHOTO_OWNER = [None]


def _rounded_photo(width, height, radius, fill, under, n=None, border=None,
                   border_w=1, corners="all"):
    """画一张带抗锯齿的连续曲率圆角贴图。

    Tk 没有圆角控件，只能自己生成图片。逐行算出该行左右两个边缘的精确位置：
    整数部分整段填充（一次 C 调用铺一整行），边缘那个像素按覆盖率与底色混合。
    这样得到的就是正确的面积覆盖率，边缘不会有锯齿，也不需要逐像素 Python 循环。

    border 给了颜色就在同一张图里画 1px 描边：如果分两张图叠（外层描边、
    内层缩 1px 铺底色），内层那张的四个角会带着自己的底色，把外层的角盖成
    一块方块——所以描边必须和填充一起画。
    """
    if not _TK_OK or width < 2 or height < 2:
        return None

    # 贴图属于某一个 Tk 解释器：根窗口换了（测试里会重建）就得整体丢弃，
    # 否则新窗口引用旧图会抛 image "pyimageN" doesn't exist
    owner = getattr(tk, "_default_root", None)
    if _PHOTO_OWNER[0] is not owner:
        _PHOTO_CACHE.clear()
        _PHOTO_OWNER[0] = owner

    if n is None:
        n = getattr(Theme, "CORNER_N", 2.0)
    key = (width, height, radius, fill, under, n, border, border_w, corners)
    cached = _PHOTO_CACHE.get(key)
    if cached is not None:
        return cached

    image = tk.PhotoImage(width=width, height=height)
    r = int(min(radius or 0, width // 2, height // 2))
    if r <= 0:
        image.put(fill, to=(0, 0, width, height))
        if border and width > 2 * border_w and height > 2 * border_w:
            image.put(border, to=(0, 0, width, border_w))
            image.put(border, to=(0, height - border_w, width, height))
            image.put(border, to=(0, 0, border_w, height))
            image.put(border, to=(width - border_w, 0, width, height))
    else:
        image.put(under, to=(0, 0, width, height))
        outer_m = _corner_coverage(r, n, 0.0)
        inner_m = _corner_coverage(r, n, border_w) if border else None

        def corner_colors(row):
            """一行角部像素的颜色，左角正序、右角由调用方镜像。"""
            out = []
            for x in range(r):
                cover = outer_m[row][x]
                if cover <= 0.0:
                    out.append(under)
                    continue
                if inner_m is None:
                    out.append(_mix(fill, under, cover))
                    continue
                inner = inner_m[row][x]
                base = _mix(fill, under, inner)
                out.append(_mix(border, base, cover - inner))
            return out

        rows = [corner_colors(index) for index in range(r)]

        # 一次 put 铺一整块。之前是逐行刷中段（几百次 Tcl 调用），
        # 换主题重建界面时这些调用加起来能占掉一半时间。
        # 四个角共用同一组行，但下边两个角要把行序倒过来——rows[0] 是
        # 圆角最外侧那一行（只剩一小段），只该出现在最上/最下。
        def block(source, mirror=False):
            text = []
            for row in source:
                cells = list(reversed(row)) if mirror else row
                text.append(" ".join(cells))
            return "{" + "} {".join(text) + "}"

        image.put(fill, to=(0, 0, width, height))
        if corners != "bottom":
            image.put(block(rows), to=(0, 0))
            image.put(block(rows, True), to=(width - r, 0))
        image.put(block(reversed(rows)), to=(0, height - r))
        image.put(block(reversed(rows), True), to=(width - r, height - r))

        if border:
            # 直边段描边：上、下、左、右各一条，四次矩形就够。
            # 只圆下角时，上边和左右两侧都是完整的直边，不用给圆角留缺口。
            edge = 0 if corners == "bottom" else r
            image.put(border, to=(edge, 0, width - edge, border_w))
            image.put(border, to=(r, height - border_w, width - r, height))
            image.put(border, to=(0, edge, border_w, height - r))
            image.put(border, to=(width - border_w, edge, width, height - r))

    if len(_PHOTO_CACHE) > 260:
        _PHOTO_CACHE.clear()
    _PHOTO_CACHE[key] = image
    return image


class SlimScrollbar(_BASE_CANVAS):
    """细长圆角滚动条。

    ttk 的滑块是方头方块，主题里没有圆角可设，所以这里自己画：一条按当前位置
    算出来的圆角贴图，悬停时换深一档。接口照着 ttk.Scrollbar 来（set / command），
    _attach_scroll 不用改。
    """

    WIDTH = 8
    MIN_THUMB = 24

    def __init__(self, master, command=None, under=None, **kwargs):
        self.under = under or Theme.CARD
        _BASE_CANVAS.__init__(self, master, width=self.WIDTH, bg=self.under,
                           highlightthickness=0, bd=0, takefocus=0)
        self.command = command
        self.first, self.last = 0.0, 1.0
        self._hover = False
        self._grab_dy = 0.0
        self.bind("<Configure>", lambda event: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda event: setattr(self, "_grab_dy", None))

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self._redraw()

    def _span(self):
        height = max(1, self.winfo_height())
        top = int(round(self.first * height))
        bottom = int(round(self.last * height))
        thumb = max(self.MIN_THUMB, bottom - top)
        # 高度量化到 2px：贴图按尺寸缓存，逐像素变化会一直往缓存里塞新图
        thumb = min(max(self.MIN_THUMB, thumb // 2 * 2), height)
        top = max(0, min(top, height - thumb))
        return top, thumb

    def _redraw(self):
        self.delete("all")
        if self.last - self.first >= 0.999:
            return
        top, thumb = self._span()
        color = Theme.SCROLL_HOVER if self._hover else Theme.SCROLL
        photo = _rounded_photo(self.WIDTH, thumb, min(4, thumb // 2),
                               color, self.under)
        if photo is not None:
            self._photo = photo
            self.create_image(0, top, image=photo, anchor="nw")

    def _on_enter(self, event=None):
        self._hover = True
        self._redraw()

    def _on_leave(self, event=None):
        self._hover = False
        self._redraw()

    def _on_press(self, event):
        top, thumb = self._span()
        if top <= event.y <= top + thumb:
            self._grab_dy = event.y - top
        else:
            self._grab_dy = thumb / 2.0
            self._scroll_to(event.y - self._grab_dy)

    def _on_drag(self, event):
        if self._grab_dy is None:
            return
        self._scroll_to(event.y - self._grab_dy)

    def _scroll_to(self, y):
        height = max(1, self.winfo_height())
        span = max(0.02, self.last - self.first)
        target = float(y) / height
        target = max(0.0, min(1.0 - span, target))
        if self.command is not None:
            self.command("moveto", "%.4f" % target)


def _shadow_photos(width, height, radius, under):
    """卡片下方的软投影：离卡片越近越深，只在下沿露出几条。

    返回 [(dy, photo)]，按 dy 从大到小（从最淡到最深）画。
    """
    drop = getattr(Theme, "SHADOW_DROP", 0)
    photos = []
    if drop <= 0 or width < 2 or height < 2:
        return photos
    for dy in range(drop, 0, -1):
        strength = 0.60 - 0.22 * (dy - 1)
        color = _mix(Theme.SHADOW, under, max(0.05, strength))
        photo = _rounded_photo(width, height, radius, color, under)
        if photo is not None:
            photos.append((dy, photo))
    return photos


class RoundPanel(_BASE_FRAME):
    """圆角卡片。内容放进 .inner。

    border 给了颜色就画 1px 描边：外层铺描边色，内层缩 1px 铺底色，
    圆角半径同步减 1，两个角才咬得合（同心）。
    """

    def __init__(self, master, radius=None, fill=None, under=None, pad=None,
                 border=None, auto_height=False, shadow=None, pad_x=None,
                 corners="all", **kwargs):
        try:
            under = under if under is not None else _under_of(master)
        except Exception:
            under = Theme.BG
        fill = fill or Theme.CARD
        radius = Theme.RADIUS_CARD if radius is None else radius
        if pad is None:
            pad = Theme.PAD_CARD
        _BASE_FRAME.__init__(self, master, bg=under, **kwargs)
        self.radius = radius
        self.fill = fill
        self.under = under
        self.pad = pad
        # pad_x：内容区左右额外内缩。输入框这种 pad=0 的卡片，内层 Frame 是
        # 个矩形，会把圆角的四个角整块盖掉——左右各缩进一个半径，
        # 矩形的角就落在实心区里了
        self.pad_x = pad if pad_x is None else pad_x
        self.border = border
        self.auto_height = auto_height
        # 只圆下角：给"贴在卡片底部、左右到边"的预览条用
        self.corners = corners
        # 底部留给贴边子面板的高度：内容区要相应缩短，否则会压到它下面
        self.reserved = 0
        self.shadow = getattr(Theme, "SHADOW_DROP", 0) > 0 if shadow is None else shadow
        self._job = None
        self._fit_job = None
        self._drawn_key = None

        self.canvas = tk.Canvas(self, bg=under, highlightthickness=0, bd=0)
        if auto_height:
            # Canvas 的默认请求尺寸是 378x265，不压住就会把卡片撑成一大块空白
            self.canvas.configure(height=1)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=fill)
        self._window = self.canvas.create_window(self.pad_x, pad, anchor="nw",
                                                 window=self.inner)
        self.canvas.bind("<Configure>", self._on_configure)
        if auto_height:
            self.inner.bind("<Configure>", self._schedule_fit)

    def _drop(self):
        return getattr(Theme, "SHADOW_DROP", 0) if self.shadow else 0

    def set_fill(self, color):
        if color == self.fill:
            return
        self.fill = color
        self.inner.configure(bg=color)
        self._redraw()

    def set_border(self, color):
        if color == self.border:
            return
        self.border = color
        self._redraw()

    def _on_configure(self, event=None):
        width = event.width if event is not None else self.canvas.winfo_width()
        height = event.height if event is not None else self.canvas.winfo_height()
        # 最小化拉起或重复 Configure 时尺寸没变：直接跳过，避免无谓重画整张圆角图
        if self._drawn_key is not None and not self.auto_height:
            if (self._drawn_key[0] == width and self._drawn_key[1] == height
                    and self._drawn_key[2] == self.fill
                    and self._drawn_key[4] == self.border):
                return
        if self._job:
            self.canvas.after_cancel(self._job)
            self._job = None
        # 首次渲染直接同步画完，消除切页/换主题时延迟 16ms 导致的空白与错位；
        # 连续拖拽缩放时再做 16ms 节流。
        if self._drawn_key is None:
            self._redraw()
        else:
            self._job = self.canvas.after(16, self._redraw)

    def _schedule_fit(self, event=None):
        if not self.auto_height:
            return
        if self._fit_job:
            self.canvas.after_cancel(self._fit_job)
            self._fit_job = None
        if self._drawn_key is None:
            self._fit()
        else:
            self._fit_job = self.canvas.after(16, self._fit)

    def flush(self):
        """取消挂起的延迟重绘并立即同步绘完（切页与换主题前调用）。"""
        if self._fit_job:
            try:
                self.canvas.after_cancel(self._fit_job)
            except Exception:
                pass
            self._fit_job = None
        if self._job:
            try:
                self.canvas.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        if self.auto_height:
            self._fit()
        self._redraw()

    def _fit(self):
        """按内容把 canvas 高度收到刚好够用。"""
        self._fit_job = None
        need = self.inner.winfo_reqheight() + self.pad * 2 + self._drop()
        try:
            current = int(self.canvas.cget("height"))
        except Exception:
            current = 0
        if abs(need - current) > 1:
            self.canvas.configure(height=need)

    def _redraw(self):
        self._job = None
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()

        # 自动高度：先按内容把高度调齐并直接按目标高度画完，
        # 不再 return 等下一轮 Configure + 16ms，避免卡片背景晚一拍才出现。
        if self.auto_height:
            need = self.inner.winfo_reqheight() + self.pad * 2 + self._drop()
            if abs(need - height) > 1:
                self.canvas.configure(height=need)
                height = need

        if width < 2 or height < 2:
            return
        drop = self._drop()
        key = (width, height, self.fill, self.under, self.border,
               self.radius, self.corners, drop)
        if key == self._drawn_key:
            return

        self.canvas.delete("panel")
        body = max(2, height - drop)

        for dy, photo in _shadow_photos(width, body, self.radius, self.under):
            self.canvas.create_image(0, dy, image=photo, anchor="nw",
                                     tags="panel")
        image = _rounded_photo(width, body, self.radius, self.fill, self.under,
                               border=self.border, corners=self.corners)
        if image is not None:
            self.canvas.create_image(0, 0, image=image, anchor="nw",
                                     tags="panel")
        self.canvas.tag_lower("panel")
        inner_width = max(1, width - self.pad_x * 2)
        if self.auto_height:
            self.canvas.itemconfigure(self._window, width=inner_width)
        else:
            self.canvas.itemconfigure(
                self._window, width=inner_width,
                height=max(1, body - self.pad * 2 - self.reserved))
        self._drawn_key = key


def _flush_panels(widget):
    """自底向上递归同步刷新容器内所有 RoundPanel。

    必须先刷内嵌子卡片（如设置页的 path_row）并让几何生效，外层 auto_height
    卡片才能量到正确的 inner 高度，避免切页首帧出现卡片高度错位与重影。
    """
    try:
        children = widget.winfo_children()
    except Exception:
        children = ()
    changed = False
    for child in children:
        if _flush_panels(child):
            changed = True
    if isinstance(widget, RoundPanel):
        if changed:
            try:
                widget.update_idletasks()
            except Exception:
                pass
        try:
            old_key = widget._drawn_key
            widget.flush()
            if widget._drawn_key != old_key:
                changed = True
        except Exception:
            pass
    return changed


def _button_colors(kind, active=True):
    """按钮配色。macOS 的次要按钮是白底 + 极细描边，不是灰块。"""
    if kind == "primary":
        return {"fill": Theme.ACCENT, "hover": Theme.ACCENT_HOVER,
                "press": Theme.ACCENT_PRESS, "fg": Theme.ON_ACCENT,
                "off_fill": Theme.ACCENT_OFF, "off_fg": Theme.ON_ACCENT,
                "border": None}
    if kind == "danger":
        # 破坏性操作平时是白底红字，指上去才变红底，避免一屏红色块
        return {"fill": Theme.BTN, "hover": Theme.DANGER, "press": Theme.DANGER,
                "fg": Theme.DANGER, "hover_fg": Theme.ON_ACCENT,
                "off_fill": Theme.BG, "off_fg": Theme.FAINT,
                "border": Theme.DANGER}
    if kind == "link":
        return {"fill": None, "hover": None, "press": None,
                "fg": Theme.ACCENT, "hover_fg": Theme.ACCENT_HOVER,
                "off_fill": None, "off_fg": Theme.FAINT, "border": None}
    if kind == "ghost":
        return {"fill": None, "hover": Theme.NAV_HOVER,
                "press": Theme.BTN_PRESS, "fg": Theme.MUTED,
                "off_fill": None, "off_fg": Theme.FAINT,
                "border": None}
    return {"fill": Theme.BTN, "hover": Theme.BTN_HOVER,
            "press": Theme.BTN_PRESS, "fg": Theme.TEXT,
            "off_fill": Theme.BG, "off_fg": Theme.FAINT,
            "border": Theme.BORDER}


class RoundButton(_BASE_CANVAS):
    """圆角按钮。Canvas 自绘，两个平台、两种风格的圆角都一致。"""

    def __init__(self, master, text, command=None, kind="secondary", height=32,
                 radius=None, font_size=10, padx=16, width=None, under=None,
                 icon=None, **kwargs):
        import tkinter.font as tkfont

        if under is None:
            under = _under_of(master, Theme.BG)
        self._font = tkfont.Font(
            family=_ui_font_family or "TkDefaultFont",
            size=-max(1, int(round(font_size * 96.0 / 72.0))))
        text_width = self._font.measure(text) if text else 0
        if icon:
            text_width += 25
        self._width = width or (text_width + padx * 2)
        self._height = height
        _BASE_CANVAS.__init__(self, master, width=self._width, height=height,
                              bg=under, highlightthickness=0, bd=0,
                              cursor="hand2", **kwargs)
        self.text = text
        self.command = command
        self.kind = kind
        self.icon = icon
        self.radius = Theme.RADIUS_CTRL if radius is None else radius
        self.under = under
        self.enabled = True
        self._state = "normal"
        self._keep = []

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", self._on_resize)
        self._render()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.configure(cursor="hand2" if enabled else "arrow")
        self._render()

    def set_text(self, text):
        self.text = text
        self._render()

    def _on_enter(self, event=None):
        if self.enabled:
            self._state = "hover"
            self._render()

    def _on_leave(self, event=None):
        if self.enabled:
            self._state = "normal"
            self._render()

    def _on_press(self, event=None):
        if self.enabled:
            self._state = "press"
            self._render()

    def _on_release(self, event=None):
        if not self.enabled:
            return
        inside = (0 <= self.winfo_pointerx() - self.winfo_rootx() < self._width
                  and 0 <= self.winfo_pointery() - self.winfo_rooty() < self._height)
        self._state = "hover" if inside else "normal"
        self._render()
        if inside and self.command:
            self.command()

    def _on_resize(self, event):
        if event.width != self._width and event.width > 1:
            self._width = event.width
            self._render()

    def _render(self):
        colors = _button_colors(self.kind)
        fill = colors["fill"]
        fg = colors["fg"]
        border = colors["border"]
        if not self.enabled:
            fill = colors["off_fill"]
            fg = colors["off_fg"]
        elif self._state == "hover":
            fill = colors["hover"]
            fg = colors.get("hover_fg", fg)
        elif self._state == "press":
            fill = colors["press"]
            fg = colors.get("hover_fg", fg)
        if fill is None:
            fill = self.under

        self.delete("all")
        self._keep = []

        image = _rounded_photo(self._width, self._height, self.radius, fill,
                               self.under, border=border)
        if image is not None:
            self.create_image(0, 0, image=image, anchor="nw")
            self._keep.append(image)

        # 按下时内容整体下沉 1px：手指按下去的那种反馈，比只换底色更有实感
        sink = 2 if self._state == "press" else 0

        if self.icon and self.text:
            icon_size = max(15, min(17, self._height - 16))
            gap = 8
            text_width = self._font.measure(self.text)
            start = (self._width - (icon_size + gap + text_width)) / 2.0
            _draw_named_icon(self, self.icon, start,
                             (self._height - icon_size) / 2.0 + sink,
                             icon_size, fg, 1.4, bg=fill)
            self.create_text(start + icon_size + gap,
                             self._height / 2.0 + sink,
                             text=self.text, fill=fg, font=self._font, anchor="w")
        elif self.icon:
            _draw_named_icon(self, self.icon, (self._width - 16) / 2.0,
                             (self._height - 16) / 2.0 + sink, 16, fg, 1.5,
                             bg=fill)
        else:
            self.create_text(self._width / 2.0, self._height / 2.0 + sink,
                             text=self.text, fill=fg, font=self._font)


class Chip(_BASE_CANVAS):
    """圆角小标签，用来放最近搜索这类短词。

    原来是普通 Label，四四方方的，跟界面里其他圆角控件不是一套语言。
    """

    X_ZONE = 16

    def __init__(self, master, text, command=None, under=None, height=22,
                 pad_x=10, font_size=9, on_delete=None, **kwargs):
        import tkinter.font as tkfont
        under = under or _under_of(master, Theme.BG)
        self._font = tkfont.Font(
            family=_ui_font_family or "TkDefaultFont",
            size=-max(1, int(round(font_size * 96.0 / 72.0))))
        # 文字 + 左右内距 + 「6px 间隔 + 约 7px 的 ×」
        width = self._font.measure(text) + pad_x * 2 + 13
        _BASE_CANVAS.__init__(self, master, width=width, height=height,
                              bg=under, highlightthickness=0, bd=0,
                              cursor="hand2", **kwargs)
        self.text = text
        self.command = command
        self.on_delete = on_delete
        self.under = under
        self._pad_x = pad_x
        self._chip_w = width
        self._chip_h = height
        self._hover = False
        self._keep = []
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._render()

    def _on_enter(self, event=None):
        self._hover = True
        self._render()

    def _on_leave(self, event=None):
        self._hover = False
        self._render()

    def _on_click(self, event=None):
        # 右侧那一小条是删除区，其余部分点下去是"用这个词搜索"
        if event is not None and event.x >= self._chip_w - self.X_ZONE:
            if self.on_delete:
                self.on_delete(self.text)
            return
        if self.command:
            self.command(self.text)

    def _render(self):
        self.delete("all")
        self._keep = []
        # 圆角描边：悬停时整圈变强调色，和设计稿的 .chip:hover 一致
        outline = Theme.ACCENT if self._hover else Theme.BORDER
        photo = _rounded_photo(self._chip_w, self._chip_h, 8, Theme.CARD,
                               self.under, border=outline)
        if photo is not None:
            self.create_image(0, 0, image=photo, anchor="nw")
            self._keep.append(photo)
        self.create_text(self._pad_x, self._chip_h / 2.0, text=self.text,
                         fill=Theme.TEXT, font=self._font, anchor="w")
        self.create_text(self._chip_w - 12.5, self._chip_h / 2.0,
                         text=u"\u00d7",
                         fill=Theme.FAINT, font=_font(9), anchor="center")


class Segmented(_BASE_CANVAS):
    """分段控件。容器与选中块半径差 3，内外是同心的两圈圆角。"""

    def __init__(self, master, options, value, command=None, height=28,
                 font_size=10, padx=14, under=None, icons=None,
                 border=None, **kwargs):
        import tkinter.font as tkfont

        if under is None:
            under = _under_of(master, Theme.BG)
        self._font = tkfont.Font(
            family=_ui_font_family or "TkDefaultFont",
            size=-max(1, int(round(font_size * 96.0 / 72.0))))
        self.icons = list(icons or [])
        if self.icons:
            seg_width = height + 2
        else:
            widest = max(self._font.measure(label) for _, label in options)
            seg_width = widest + padx * 2
        width = seg_width * len(options) + 4
        _BASE_CANVAS.__init__(self, master, width=width, height=height, bg=under,
                              highlightthickness=0, bd=0, cursor="hand2", **kwargs)
        self.options = list(options)
        self.value = value
        self.command = command
        self.seg_width = seg_width
        self.box_height = height
        self.under = under
        self.border = border
        self._keep = []
        self._pill_item = None
        self._pill_x = None
        self._slide_job = None
        self.bind("<Button-1>", self._on_click)
        self._render()

    def set_value(self, value):
        if value == self.value:
            return
        self.value = value
        self._render()

    def _index_of(self, key):
        for index, (name, _) in enumerate(self.options):
            if name == key:
                return index
        return 0

    def _on_click(self, event):
        index = int(event.x // max(1, self.seg_width))
        index = max(0, min(len(self.options) - 1, index))
        key = self.options[index][0]
        if key == self.value:
            return
        start = self._pill_x if self._pill_x is not None else 2 + self._index_of(self.value) * self.seg_width
        self.value = key
        # 先按旧位置画一遍，再把白块滑到新格，滑完整体重画（换图标颜色）
        self._render(pill_x=start)
        self._slide_pill(2 + index * self.seg_width)
        if self.command:
            self.command(key)

    def _slide_pill(self, target):
        """选中块从旧格滑到新格。块是贴图，移动只要改坐标，不重建。"""
        if self._pill_item is None:
            self._render()
            return
        if self._slide_job is not None:
            try:
                self.after_cancel(self._slide_job)
            except Exception:
                pass
            self._slide_job = None
        start = self._pill_x if self._pill_x is not None else target
        steps = 7

        def step(index):
            self._slide_job = None
            try:
                if not self.winfo_exists():
                    return
                t = index / float(steps)
                eased = 1.0 - (1.0 - t) ** 2
                self._pill_x = start + (target - start) * eased
                self.coords(self._pill_item, self._pill_x, 2)
            except Exception:
                return
            if index < steps:
                self._slide_job = self.after(13, lambda: step(index + 1))
            else:
                self._render()

        step(1)

    def _render(self, pill_x=None):
        self.delete("all")
        self._keep = []
        width = self.seg_width * len(self.options) + 4
        height = self.box_height
        radius = Theme.RADIUS_CTRL
        inner_radius = max(0, radius - 3)

        base = _rounded_photo(width, height, radius, Theme.SEG_BG, self.under,
                              border=self.border)
        if base is not None:
            self.create_image(0, 0, image=base, anchor="nw")
            self._keep.append(base)

        for index, (key, label) in enumerate(self.options):
            x1 = 2 + index * self.seg_width
            center = x1 + self.seg_width / 2.0
            active = key == self.value
            if active:
                block = _rounded_photo(self.seg_width - 2, height - 4,
                                       inner_radius, Theme.SEG_ON, Theme.SEG_BG)
                if block is not None:
                    draw_x = x1 + 1 if pill_x is None else pill_x
                    self._pill_item = self.create_image(draw_x, 2, image=block,
                                                        anchor="nw")
                    self._pill_x = draw_x
                    self._keep.append(block)
            if self.icons:
                icon = self.icons[index]
                if active:
                    # 浅色下选中的块是白的，蓝图标最跳；深色下块本身是浅灰，
                    # 蓝色压上去发闷，改用白图标
                    color = (Theme.ACCENT if Theme.MODE == "light"
                             else Theme.SEG_ON_FG)
                else:
                    color = Theme.MUTED
                size = 14
                _draw_named_icon(self, icon, center - size / 2.0,
                                 (height - size) / 2.0, size, color, 1.5,
                                 bg=Theme.SEG_ON if active else Theme.SEG_BG)
            else:
                color = Theme.SEG_ON_FG if active else Theme.MUTED
                self.create_text(center, height / 2.0, text=label, fill=color,
                                 font=self._font)


_ICON_PHOTO_CACHE = {}
_ICON_PHOTO_OWNER = [None]


def _segment_distance(px, py, x1, y1, x2, y2):
    """点到线段的距离。"""
    dx, dy = x2 - x1, y2 - y1
    span = dx * dx + dy * dy
    if span <= 1e-9:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / span
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return math.hypot(px - (x1 + dx * t), py - (y1 + dy * t))


def _primitive_coverage(prim, px, py):
    """某个像素被一个图元覆盖的比例。

    用「到形状边界的有符号距离」算：距离为 0 时正好压线，覆盖率 0.5；
    往外 / 往里一个像素饱和到 0 / 1。Tk 的 create_oval / create_line 没有
    抗锯齿，小尺寸下圆的边缘全是台阶，所以图标改成自己栅格化。
    """
    kind = prim[0]
    if kind == "disc":
        _, cx, cy, radius = prim
        return min(1.0, max(0.0, radius + 0.5 - math.hypot(px - cx, py - cy)))
    if kind == "ring":
        _, cx, cy, radius, width = prim
        dist = math.hypot(px - cx, py - cy)
        return min(1.0, max(0.0, width * 0.5 + 0.5 - abs(dist - radius)))
    if kind == "line":
        _, x1, y1, x2, y2, width = prim
        dist = _segment_distance(px, py, x1, y1, x2, y2)
        return min(1.0, max(0.0, width * 0.5 + 0.5 - dist))
    if kind == "box":
        _, x0, y0, x1, y1, width = prim
        qx = abs(px - (x0 + x1) / 2.0) - (x1 - x0) / 2.0
        qy = abs(py - (y0 + y1) / 2.0) - (y1 - y0) / 2.0
        outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
        dist = abs(outside + min(max(qx, qy), 0.0))
        return min(1.0, max(0.0, width * 0.5 + 0.5 - dist))
    return 0.0


def _icon_primitives(name, size, width):
    """把图标描述成图元列表，坐标以左上角为原点。"""
    half = size / 2.0
    cx = cy = half
    prims = []

    if name == "search":
        # 镜环别太大，否则 17px 下手柄只剩一小截，整个图标会看成字母 Q
        radius = size * 0.30
        ox, oy = size * 0.41, size * 0.41
        prims.append((("ring", ox, oy, radius, width), "fg"))
        prims.append((("line", ox + radius * 1.02, oy + radius * 1.02,
                       size * 0.93, size * 0.93, width), "fg"))
    elif name == "display":
        left, right = size * 0.1, size * 0.9
        top, bottom = size * 0.18, size * 0.7
        prims.append((("box", left, top, right, bottom, width), "fg"))
        prims.append((("line", cx, bottom, cx, size * 0.86, width), "fg"))
        prims.append((("line", cx - size * 0.17, size * 0.86,
                       cx + size * 0.17, size * 0.86, width), "fg"))
    elif name == "sun":
        radius = size * 0.21
        prims.append((("ring", cx, cy, radius, width * 0.95), "fg"))
        # 射线要细、要短、离环远一点，否则 15px 下八条线挤成一圈齿轮
        ray = max(1.0, width * 0.78)
        for step in range(8):
            angle = step * math.pi / 4.0
            prims.append((("line",
                           cx + math.cos(angle) * size * 0.35,
                           cy + math.sin(angle) * size * 0.35,
                           cx + math.cos(angle) * size * 0.47,
                           cy + math.sin(angle) * size * 0.47,
                           ray), "fg"))
    elif name == "moon":
        radius = size * 0.38
        prims.append((("disc", cx, cy, radius), "fg"))
        # 挖掉一块就是月牙；挖的那块用底色，跟画布融成一体
        prims.append((("disc", cx + radius * 0.52, cy - radius * 0.34,
                       radius * 1.02), "bg"))
    elif name == "chevron":
        prims.append((("line", cx - size * 0.14, cy - size * 0.22,
                       cx + size * 0.1, cy, width), "fg"))
        prims.append((("line", cx + size * 0.1, cy,
                       cx - size * 0.14, cy + size * 0.22, width), "fg"))
    elif name == "folder":
        prims.append((("line", size * 0.12, size * 0.28,
                       size * 0.42, size * 0.28, width), "fg"))
        prims.append((("line", size * 0.42, size * 0.28,
                       size * 0.52, size * 0.4, width), "fg"))
        prims.append((("line", size * 0.52, size * 0.4,
                       size * 0.88, size * 0.4, width), "fg"))
        prims.append((("box", size * 0.12, size * 0.4,
                       size * 0.88, size * 0.8, width), "fg"))
    elif name == "sliders":
        for index, frac in enumerate((0.62, 0.34, 0.7)):
            ly = size * (0.26 + index * 0.24)
            prims.append((("line", size * 0.14, ly, size * 0.86, ly,
                           width), "fg"))
            prims.append((("disc", size * frac, ly,
                           max(1.9, width * 1.35)), "fg"))
    elif name == "hint":
        # 细圈 + 一个很小的感叹号：缩在标题旁边，不抢注意力，但一眼能看出
        # 是"点我看看这是啥"
        radius = size * 0.47
        prims.append((("ring", cx, cy, radius, max(1.0, size * 0.075)), "fg"))
        bar = max(1.1, size * 0.115)
        prims.append((("line", cx, cy - size * 0.235, cx, cy - size * 0.03,
                       bar), "fg"))
        prims.append((("disc", cx, cy + size * 0.175,
                       max(0.8, size * 0.062)), "fg"))
    elif name == "info":
        # 实心圆底 + 反白感叹号：空心细圈在小尺寸下会被看成向下的箭头
        radius = size * 0.48
        prims.append((("disc", cx, cy, radius), "fg"))
        bar = max(1.6, size * 0.115)
        prims.append((("line", cx, cy - size * 0.255, cx, cy - size * 0.02,
                       bar), "bg"))
        prims.append((("disc", cx, cy + size * 0.215,
                       max(1.15, size * 0.065)), "bg"))
    return prims


ASSET_DIR = BASE_DIR / "assets" / "icons"
_ASSET_CACHE = {}
_ASSET_PHOTO_CACHE = {}
_ASSET_PHOTO_OWNER = [None]


def _decode_png(data):
    """解一张 RGBA8 的 PNG，返回 (宽, 高, bytearray)。

    Tk 能直接读 PNG，但读进来之后拿不到逐像素的 alpha——图标要按主题色重染，
    必须自己拆开看。这里只处理 Edge 截出来的那种：8 位、RGBA、非交错。
    """
    import struct
    import zlib
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, width, height, depth, ctype = 8, 0, 0, 0, 0
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        chunk = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        if chunk == b"IHDR":
            width, height = struct.unpack(">II", payload[:8])
            depth, ctype = payload[8], payload[9]
        elif chunk == b"IDAT":
            idat.extend(payload)
        elif chunk == b"IEND":
            break
        pos += 12 + length
    if depth != 8 or ctype not in (6, 4):
        return None
    try:
        raw = zlib.decompress(bytes(idat))
    except Exception:
        return None
    bpp = 4 if ctype == 6 else 2
    stride = width * bpp
    out = bytearray(stride * height)
    prev = bytearray(stride)
    pos = 0

    def paeth(a, b, c):
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    for y in range(height):
        if pos >= len(raw):
            break
        mode = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        if mode == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif mode == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif mode == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif mode == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                upleft = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + paeth(left, prev[i], upleft)) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    if ctype == 4:  # 只有灰度+alpha 的话，补成 RGBA
        rgba = bytearray(width * height * 4)
        for i in range(width * height):
            g = out[i * 2]
            rgba[i * 4:i * 4 + 4] = bytes((g, g, g, out[i * 2 + 1]))
        return width, height, rgba
    return width, height, out


def _load_asset(name, size=None):
    """按名字加载 assets/icons 下的 PNG，解出 RGBA 并缓存。

    优先用按尺寸预渲染的 `name_16.png` 这种文件：1:1 取用不缩放，笔画才不糊；
    没有的话退回单张大图，交给下面的降采样。
    """
    key = (name, size)
    if key in _ASSET_CACHE:
        return _ASSET_CACHE[key]
    candidates = []
    if size:
        candidates.append(ASSET_DIR / ("%s_%d.png" % (name, size)))
    candidates.append(ASSET_DIR / ("%s.png" % name))
    # 尺寸没预渲染就退到大图，交给降采样：不留这条兜底的话，
    # 像 17px 这种非标准尺寸会直接取不到图，界面上就是空白
    for fallback in (96, 48, 24, 16, 12):
        candidates.append(ASSET_DIR / ("%s_%d.png" % (name, fallback)))
    result = None
    for path in candidates:
        if path.is_file():
            try:
                result = _decode_png(path.read_bytes())
                break
            except Exception:
                result = None
    _ASSET_CACHE[key] = result
    return result


def _tint_exact(name, size, source, color, under, tint, key):
    """按原尺寸上色：只做 alpha 混合，不重采样。"""
    width, height, rgba = source
    fg = _rgb(color)
    bg = _rgb(under)
    rows = []
    for y in range(height):
        cells = []
        base = y * width * 4
        for x in range(width):
            index = base + x * 4
            alpha = rgba[index + 3] / 255.0
            if tint:
                red = int(fg[0] * alpha + bg[0] * (1 - alpha) + 0.5)
                green = int(fg[1] * alpha + bg[1] * (1 - alpha) + 0.5)
                blue = int(fg[2] * alpha + bg[2] * (1 - alpha) + 0.5)
            else:
                red = int(rgba[index] * alpha + bg[0] * (1 - alpha) + 0.5)
                green = int(rgba[index + 1] * alpha + bg[1] * (1 - alpha) + 0.5)
                blue = int(rgba[index + 2] * alpha + bg[2] * (1 - alpha) + 0.5)
            cells.append("#%02x%02x%02x" % (red, green, blue))
        rows.append(" ".join(cells))
    image = tk.PhotoImage(width=width, height=height)
    image.put("{" + "} {".join(rows) + "}", to=(0, 0))
    _ASSET_PHOTO_CACHE[key] = image
    return image


def _asset_icon(name, size, color, under, tint=True):
    """把 PNG 图标缩到 size 并按主题色重染，返回可直接贴的 PhotoImage。

    tint=False 用于本身带颜色的图标（比如系统外观那两张日夜图），
    这时只做降采样和背景合成，不改色。
    """
    size = int(size)
    if size < 2:
        return None
    # 贴图属于某个 Tk 解释器：换窗口（测试、预览脚本）后旧图会失效，得整份丢掉
    owner = getattr(tk, "_default_root", None)
    if _ASSET_PHOTO_OWNER[0] is not owner:
        _ASSET_PHOTO_CACHE.clear()
        _ASSET_PHOTO_OWNER[0] = owner
    key = (name, size, color if tint else None, under)
    cached = _ASSET_PHOTO_CACHE.get(key)
    if cached is not None:
        return cached
    source = _load_asset(name, size)
    exact = (ASSET_DIR / ("%s_%d.png" % (name, size))).is_file()
    if source is None:
        return None
    if exact:
        # 尺寸正好，别再裁边缩放：放大镜下一看就糊
        return _tint_exact(name, size, source, color, under, tint, key)
    width, height, rgba = source

    # 先裁掉四周的透明留白，再按内容等比铺满目标尺寸。
    # 图标源的留白比例各不相同（太阳图留白多、月亮图留白少），直接缩放到同一边长，
    # 同一个 16px 里一个显得很小、一个显得很满——这就是"看着不居中"的根因。
    min_x, min_y, max_x, max_y = width, height, 0, 0
    for y in range(height):
        base = y * width * 4
        for x in range(width):
            if rgba[base + x * 4 + 3] > 8:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < min_x or max_y < min_y:
        return None
    box_w = max_x - min_x + 1
    box_h = max_y - min_y + 1
    scale = float(size) / max(box_w, box_h)
    draw_w = max(1, int(round(box_w * scale)))
    draw_h = max(1, int(round(box_h * scale)))
    offset_x = (size - draw_w) // 2
    offset_y = (size - draw_h) // 2

    fg = _rgb(color)
    bg = _rgb(under)
    rows = []
    step_x = box_w / float(draw_w)
    step_y = box_h / float(draw_h)
    for y in range(size):
        cells = []
        if y < offset_y or y >= offset_y + draw_h:
            rows.append(" ".join(["#%02x%02x%02x" % bg] * size))
            continue
        sy0 = min_y + int((y - offset_y) * step_y)
        sy1 = min_y + max(int((y - offset_y) * step_y) + 1,
                          int((y - offset_y + 1) * step_y))
        for x in range(size):
            if x < offset_x or x >= offset_x + draw_w:
                cells.append("#%02x%02x%02x" % bg)
                continue
            x0 = min_x + int((x - offset_x) * step_x)
            x1 = min_x + max(int((x - offset_x) * step_x) + 1,
                             int((x - offset_x + 1) * step_x))
            y0, y1 = sy0, sy1
            total_a = 0
            acc_r = acc_g = acc_b = 0
            count = 0
            for sy in range(y0, min(y1, height)):
                base = sy * width * 4
                for sx in range(x0, min(x1, width)):
                    index = base + sx * 4
                    alpha = rgba[index + 3]
                    total_a += alpha
                    # 两个分支都要累加 RGB：tint=False 时不累加，颜色就全是 0，
                    # 合成出来是一块纯黑——平台图标之前就是这么变黑的
                    acc_r += rgba[index]
                    acc_g += rgba[index + 1]
                    acc_b += rgba[index + 2]
                    count += 1
            if not count:
                cells.append("#%02x%02x%02x" % bg)
                continue
            alpha = total_a / float(count * 255)
            if tint:
                # 白色字形：用 alpha 混合主题色与底色
                red = int(fg[0] * alpha + bg[0] * (1 - alpha) + 0.5)
                green = int(fg[1] * alpha + bg[1] * (1 - alpha) + 0.5)
                blue = int(fg[2] * alpha + bg[2] * (1 - alpha) + 0.5)
            else:
                red = int(acc_r / float(count) * alpha + bg[0] * (1 - alpha) + 0.5)
                green = int(acc_g / float(count) * alpha + bg[1] * (1 - alpha) + 0.5)
                blue = int(acc_b / float(count) * alpha + bg[2] * (1 - alpha) + 0.5)
            cells.append("#%02x%02x%02x" % (red, green, blue))
        rows.append(" ".join(cells))
    image = tk.PhotoImage(width=size, height=size)
    image.put("{" + "} {".join(rows) + "}", to=(0, 0))
    if len(_ASSET_PHOTO_CACHE) > 200:
        _ASSET_PHOTO_CACHE.clear()
    _ASSET_PHOTO_CACHE[key] = image
    return image


def _icon_photo(name, size, color, under, width):
    """把图标栅格化成一张贴图，边缘按覆盖率做抗锯齿。"""
    global _ICON_PHOTO_OWNER
    owner = getattr(tk, "_default_root", None)
    if _ICON_PHOTO_OWNER[0] is not owner:
        _ICON_PHOTO_CACHE.clear()
        _ICON_PHOTO_OWNER[0] = owner

    key = (name, int(size), color, under, round(float(width), 2))
    cached = _ICON_PHOTO_CACHE.get(key)
    if cached is not None:
        return cached

    size = int(size)
    prims = _icon_primitives(name, size, width)
    fg = _rgb(color)
    bg = _rgb(under)
    rows = []
    for y in range(size):
        cells = []
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            red, green, blue = bg
            for prim, slot in prims:
                cover = _primitive_coverage(prim, px, py)
                if cover <= 0.0:
                    continue
                target = fg if slot == "fg" else bg
                if cover >= 1.0:
                    red, green, blue = target
                else:
                    red = int(red + (target[0] - red) * cover + 0.5)
                    green = int(green + (target[1] - green) * cover + 0.5)
                    blue = int(blue + (target[2] - blue) * cover + 0.5)
            cells.append("#%02x%02x%02x" % (red, green, blue))
        rows.append(" ".join(cells))

    image = tk.PhotoImage(width=size, height=size)
    image.put("{" + "} {".join(rows) + "}", to=(0, 0))
    if len(_ICON_PHOTO_CACHE) > 400:
        _ICON_PHOTO_CACHE.clear()
    _ICON_PHOTO_CACHE[key] = image
    return image


ASSET_ALIASES = {
    "search": ("search", True),
    "sliders": ("settings", True),
    "sun": ("sun", True),
    "moon": ("moon", True),
    "hint": ("info", True),
    "info": ("info", True),
    "folder": ("folder", True),
    "plus": ("plus", True),
    "dots": ("dots", True),
    "lock": ("lock", True),
    "display": ("display", True),
    "x": ("x-glass", True),
}


def _draw_named_icon(canvas, name, x, y, size, color, width=1.5, bg=None):
    """优先贴 assets 里的 PNG 图标，没有就回退到原来的矢量画法。

    统一走这一个入口，换图标只需要改 assets，不用动每个控件的绘制代码。
    """
    # 所有图标都走 assets 里由设计稿 SVG 栅格化的 PNG，不再手画
    asset, tint = ASSET_ALIASES.get(name, (None, True))
    if asset:
        under = bg or _under_of(canvas, Theme.BG)
        photo = _asset_icon(asset, size, color, under, tint=tint)
        if photo is not None:
            canvas.create_image(x, y, image=photo, anchor="nw")
            keep = getattr(canvas, "_keep", None)
            if isinstance(keep, list):
                keep.append(photo)
            else:
                setattr(canvas, "_asset_keep", photo)
            return True
    _draw_icon(canvas, name, x, y, size, color, width, bg=bg)
    return False


def _draw_icon(canvas, name, x, y, size, color, width=1.5, bg=None):
    """在 (x, y) 起的 size×size 方块里放一个线性图标。

    Tk 里用 Unicode 符号当图标会因字体缺字变成豆腐块，而 create_oval /
    create_line 又没有抗锯齿，所以图标自己栅格化成贴图再贴上去。

    bg 是图标要盖住的底色（控件被高亮时和画布底色不同），不传就取画布底色。
    """
    if not _TK_OK:
        return
    if bg is None:
        bg = _under_of(canvas, Theme.BG)
    image = _icon_photo(name, size, color, bg, width)
    if image is not None:
        canvas.create_image(int(round(x)), int(round(y)), image=image,
                            anchor="nw")


def _inline_hint(parent, text, bg=None, size=14, padx=4):
    """在标题旁边放一个小小的带圈感叹号，鼠标停上去解释这块是干什么的。

    只用在标题上：按钮上再挂一个感叹号会挤成一排小符号，反而更乱，
    按钮的解释挂在按钮自己的 Tooltip 上。
    """
    under = bg or Theme.CARD
    # 设计稿的 svg 是 14px 的 24 格画布：圆圈只占 17/24，不是整块 14px。
    # 之前把 14 当成圆的直径，画出来比设计稿大一圈、笔画也粗。
    svg = float(size)
    box = max(16, int(round(svg)) + 4)
    dot = _BASE_CANVAS(parent, width=box, height=box, bg=under,
                       highlightthickness=0, bd=0, cursor="hand2")
    dot.pack(side="left", padx=(padx, 0))

    def draw(color):
        dot.delete("all")
        # 汉字墨迹在行盒里略偏下：画布垂直居中后图标会高出一个像素，
        # 往下补 1px 才能和「索引库」的视觉中线齐平。
        _draw_named_icon(dot, "info", (box - svg) / 2.0,
                         (box - svg) / 2.0 + 1, int(round(svg)), color, 1.7,
                         bg=under)

    draw(Theme.FAINT)
    dot.bind("<Enter>", lambda event: draw(Theme.MUTED))
    dot.bind("<Leave>", lambda event: draw(Theme.FAINT))
    Tooltip(dot, text, placement="info")
    return dot


class Tooltip:
    """鼠标停一会儿弹出的说明。

    Tk 没有原生 tooltip，只能自己开一个无边框窗口。窗口挂在被说明的控件上，
    控件销毁时一起收掉，主题切换重建控件前也会统一清一遍。

    placement="info" 的提示按设计稿挂在带圈感叹号正下方；其余控件仍放在右侧，
    免得提示板压住按钮本身。
    """

    def __init__(self, widget, text, delay=350, wrap=300, placement="right"):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.wrap = wrap
        self.placement = placement
        self.job = None
        self.win = None
        self._hide_job = None
        self._anim_job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _cancel(self):
        if self.job is not None:
            try:
                self.widget.after_cancel(self.job)
            except Exception:
                pass
            self.job = None

    def _schedule(self, event=None):
        self._cancel()
        try:
            self.job = self.widget.after(self.delay, self.show)
        except Exception:
            self.job = None

    def show(self):
        """弹出说明板。

         Windows 上另开一个无边框窗口，用 -transparentcolor 把圆角外层抠掉；
        其他平台在主窗口里盖一层 Canvas。
        """
        self._cancel()
        job = getattr(self, "_hide_job", None)
        if job is not None:
            try:
                self.widget.after_cancel(job)
            except Exception:
                pass
            self._hide_job = None
        if self.win is not None:
            return
        try:
            host = self.widget.winfo_toplevel()
        except Exception:
            return
        if host is None:
            return

        info = self.placement == "info"
        # 设计稿：宽 268px、内边距 10/11、1px 描边、11px 字号、行高 1.65。
        radius = 9 if info else 10
        border = Theme.BORDER if info else None
        border_w = 1 if border else 0
        pad_x, pad_y = (11, 10) if info else (13, 10)
        wrap = 244 if info else self.wrap
        font = _font(8.25) if info else _font(9)

        import tkinter.font as tkfont
        measure = tkfont.Font(font=font)
        step = 18 if info else measure.metrics("linespace")
        lines = []
        for para in str(self.text).split("\n"):
            if not para.strip():
                lines.append("")
                continue
            current = ""
            for char in para:
                if measure.measure(current + char) <= wrap:
                    current += char
                else:
                    lines.append(current)
                    current = char
            if current:
                lines.append(current)
        if info:
            w = 268
        else:
            w = max([measure.measure(line) for line in lines] + [60]) + pad_x * 2
        h = step * max(1, len(lines)) + pad_y * 2 + border_w * 2
        tx, ty = pad_x + border_w, pad_y + border_w

        # 先算出落点，再按落点底下真正的底色画圆角。
        # 之前把「底色」写死成页面背景灰，提示板压在白卡片上时，圆角外侧那四个
        # 角就是四块灰方块——看着像没裁干净。
        try:
            host_w = host.winfo_width()
            host_h = host.winfo_height()
            ox = self.widget.winfo_rootx() - host.winfo_rootx()
            oy = self.widget.winfo_rooty() - host.winfo_rooty()
            widget_w = self.widget.winfo_width()
            widget_h = self.widget.winfo_height()
        except Exception:
            host_w, host_h, ox, oy, widget_w, widget_h = 1024, 768, 0, 0, 18, 18
        if info:
            # 设计稿：提示板在感叹号下方 6px，左边缘比 18px 图标框再往左 8px
            x = ox - 8
            y = oy + widget_h + 6
            if x + w > host_w - 8:
                x = ox + widget_w - w + 8
            if y + h > host_h - 8:
                y = oy - h - 6
        else:
            x = ox + widget_w + 8
            y = oy - 6
            if x + w > host_w - 8:
                x = ox - w - 8
            if y + h > host_h - 8:
                y = oy - h - 6
        x = max(8, min(x, max(8, host_w - w - 8)))
        y = max(8, min(y, max(8, host_h - h - 8)))

        if IS_WINDOWS:
            # Windows 上另开一个无边框窗口，用 -transparentcolor 把圆角外层抠掉。
            # 在主窗口里贴 Canvas 做不到真透明：提示板压到蓝色按钮上时，角上那四块
            # 只能填成按钮色或卡片色，怎么填都是错的——这就是"圆角没裁干净"的来源。
            veil = "#fefefe" if Theme.MODE == "light" else "#2c2c2f"
            top = tk.Toplevel(host)
            top.overrideredirect(True)
            top.configure(bg=veil)
            try:
                top.attributes("-topmost", True)
                top.attributes("-transparentcolor", veil)
                top.attributes("-alpha", 0.0)
            except Exception:
                pass
            canvas = tk.Canvas(top, width=w, height=h, bg=veil,
                               highlightthickness=0, bd=0)
            canvas.pack()
            if border:
                photo = _rounded_photo(w, h, radius, Theme.CARD, veil,
                                       border=border, border_w=border_w)
            else:
                photo = _rounded_photo(w, h, radius, Theme.CARD, veil)
            if photo is not None:
                canvas.create_image(0, 0, image=photo, anchor="nw")
                canvas.image = photo
            for index, line in enumerate(lines):
                canvas.create_text(tx, ty + index * step, text=line,
                                   anchor="nw", fill=Theme.MUTED, font=font,
                                   justify="left")
            top.update_idletasks()
            top.geometry("%dx%d+%d+%d" % (w, h, host.winfo_rootx() + x,
                                          host.winfo_rooty() + y))
            self.win = top
            self._fade_in(top)
            return

        under = self._background_at(host, x, y, w, h)
        layer = getattr(host, "_tooltip_layer", None)
        if layer is None or not layer.winfo_exists():
            layer = tk.Canvas(host, highlightthickness=0, bd=0, bg=under)
            host._tooltip_layer = layer
        layer.delete("all")
        layer.configure(width=w, height=h, bg=under)
        if border:
            photo = _rounded_photo(w, h, radius, Theme.CARD, under,
                                   border=border, border_w=border_w)
        else:
            photo = _rounded_photo(w, h, radius, Theme.CARD, under)
        if photo is not None:
            layer.create_image(0, 0, image=photo, anchor="nw")
            layer.tip_photo = photo
        for index, line in enumerate(lines):
            layer.create_text(tx, ty + index * step, text=line, anchor="nw",
                              fill=Theme.MUTED, font=font, justify="left")
        layer.place(x=x, y=y, width=w, height=h)
        try:
            layer.lift()
        except Exception:
            pass
        self.win = layer

    def _fade_in(self, top, frames=8, interval=15):
        """淡入：透明度按 ease-out 走 8 帧、约 120ms。

        Tk 的 alpha 是合成层属性，改它不触发重绘。一帧一帧用 after 排队，
        不要用 update_idletasks 连着刷——那样窗口根本没机会把中间帧送出去，
        看起来就是"啪"地一下出现。
        """

        def tick(step=0):
            self._anim_job = None
            try:
                if self.win is not top or not top.winfo_exists():
                    return
            except Exception:
                return
            k = float(step + 1) / frames
            eased = 1.0 - (1.0 - k) ** 3
            try:
                top.attributes("-alpha", max(0.02, eased))
            except Exception:
                return
            if step + 1 < frames:
                try:
                    self._anim_job = top.after(interval, tick, step + 1)
                except Exception:
                    self._anim_job = None

        tick()

    def hide(self, event=None):
        """延后 60ms 再收，别一离开就硬拔。

        鼠标划过按钮边缘时 Enter/Leave 会连着触发，立刻隐藏等于让提示板闪两下，
        每闪一次都要重画被它盖住的那块区域——观感上就是掉帧。留一点缓冲，
        指针在控件边界抖一下也不会来回开关。
        """
        self._cancel()
        if self.win is None:
            return
        job = getattr(self, "_hide_job", None)
        if job is not None:
            try:
                self.widget.after_cancel(job)
            except Exception:
                pass
        self._hide_job = self.widget.after(60, self._hide_now)

    def _hide_now(self):
        self._hide_job = None
        win = self.win
        self.win = None
        job = self._anim_job
        self._anim_job = None
        if job is not None and win is not None:
            try:
                win.after_cancel(job)
            except Exception:
                pass
        if win is None:
            return
        try:
            if isinstance(win, tk.Toplevel):
                if win.winfo_exists():
                    win.destroy()
            else:
                win.place_forget()
        except Exception:
            pass


_GDI_TITLE_CACHE = {}
_GDI_TITLE_OWNER = [None]


def _rgb_png(width, height, rgb):
    """把 RGB 字节串包成 PNG，Tk 8.6 的 PhotoImage 能直接读。"""
    import struct
    import zlib

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * width * 3:(y + 1) * width * 3])
    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _gdi_title_photo(text, family, pixels, color, bg):
    """用 GDI 的灰度抗锯齿把一行标题画成 Tk 图片。

    Tk 画字跟随系统 ClearType：同样 28px 的宋体，笔画比浏览器粗一成、边缘
    还带彩边，和设计稿并排就是两种字重。这里改用 ANTIALIASED_QUALITY 自己
    画一遍，墨量和浏览器只差几个百分点。返回 (图片, 左侧留白, 墨迹高度)。
    非 Windows 或失败时返回 None，调用方退回普通文字 Label。
    """
    if not IS_WINDOWS or not family or not text:
        return None
    # 图片归某个 Tk 解释器所有：换了根窗口就得整批丢掉，否则新窗口引用旧图会报
    # image "pyimageN" doesn't exist
    owner = getattr(tk, "_default_root", None)
    if _GDI_TITLE_OWNER[0] is not owner:
        _GDI_TITLE_CACHE.clear()
        _GDI_TITLE_OWNER[0] = owner
    key = (text, family, pixels, color, bg)
    if key in _GDI_TITLE_CACHE:
        return _GDI_TITLE_CACHE[key]
    try:
        import base64
        import ctypes
        import ctypes.wintypes as wt

        gdi = ctypes.windll.gdi32
        user = ctypes.windll.user32
        gdi.CreateCompatibleDC.restype = ctypes.c_void_p
        gdi.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        gdi.CreateDIBSection.restype = ctypes.c_void_p
        gdi.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                         ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
                                         ctypes.c_void_p, ctypes.c_uint]
        gdi.SelectObject.restype = ctypes.c_void_p
        gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        gdi.CreateFontW.restype = ctypes.c_void_p
        gdi.CreateFontW.argtypes = ([ctypes.c_int] * 5 + [ctypes.c_uint] * 8 +
                                    [ctypes.c_wchar_p])
        gdi.SetTextColor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        gdi.SetBkMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        gdi.TextOutW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_wchar_p, ctypes.c_int]
        gdi.GetTextExtentPoint32W.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                              ctypes.c_int, ctypes.POINTER(wt.SIZE)]
        user.GetDC.restype = ctypes.c_void_p
        user.GetDC.argtypes = [ctypes.c_void_p]
        user.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        class _Header(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long),
                        ("biHeight", ctypes.c_long), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]

        screen = user.GetDC(None)
        mem = gdi.CreateCompatibleDC(screen)
        extent = wt.SIZE()
        font = gdi.CreateFontW(-pixels, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 4, 0,
                               family)
        gdi.SelectObject(mem, font)
        gdi.GetTextExtentPoint32W(mem, text, len(text), ctypes.byref(extent))
        pad = 4
        width = extent.cx + pad * 2
        height = extent.cy + pad * 2
        header = _Header(ctypes.sizeof(_Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = gdi.CreateDIBSection(screen, ctypes.byref(header), 0,
                                   ctypes.byref(bits), None, 0)
        gdi.SelectObject(mem, bmp)
        buf = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        br, bgg, bb = _rgb(bg)
        for index in range(width * height):
            buf[index * 4 + 0] = bb
            buf[index * 4 + 1] = bgg
            buf[index * 4 + 2] = br
            buf[index * 4 + 3] = 255
        gdi.SetBkMode(mem, 1)          # TRANSPARENT
        fr, fg_, fb = _rgb(color)
        gdi.SetTextColor(mem, (fb << 16) | (fg_ << 8) | fr)
        gdi.TextOutW(mem, pad, pad, text, len(text))

        raw = bytes(buf)
        # 找到墨迹包围盒，顺便记下左边留白，贴到 Label 上时和浏览器对得齐
        x0, y0, x1, y1 = width, height, -1, -1
        for y in range(height):
            row = y * width * 4
            for x in range(width):
                offset = row + x * 4
                if (raw[offset] != bb or raw[offset + 1] != bgg or
                        raw[offset + 2] != br):
                    if x < x0:
                        x0 = x
                    if x > x1:
                        x1 = x
                    if y < y0:
                        y0 = y
                    if y > y1:
                        y1 = y
        result = None
        if x1 >= 0:
            out_w = x1 - x0 + 1
            out_h = y1 - y0 + 1
            data = bytearray()
            for y in range(y0, y1 + 1):
                row = y * width * 4
                for x in range(x0, x1 + 1):
                    offset = row + x * 4
                    data.extend((raw[offset + 2], raw[offset + 1], raw[offset]))
            image = tk.PhotoImage(
                data=base64.b64encode(_rgb_png(out_w, out_h, bytes(data)))
                .decode("ascii"))
            result = (image, x0, out_h)

        gdi.DeleteObject(ctypes.c_void_p(font & 0xFFFFFFFF))
        gdi.DeleteObject(ctypes.c_void_p(bmp & 0xFFFFFFFF))
        gdi.DeleteDC(ctypes.c_void_p(mem & 0xFFFFFFFF))
        user.ReleaseDC(None, ctypes.c_void_p(screen & 0xFFFFFFFF))
    except Exception:
        result = None
    _GDI_TITLE_CACHE[key] = result
    return result


class TitleLabel(tk.Label):
    """自绘标题：灰度抗锯齿 + 按设计稿行高落位。

    configure(fg=...) 和 configure(text=...) 照常能用，内部会重新出图；
    换成非衬线小字（空态那句提示）时自动退回普通文字 Label。
    """

    def __init__(self, master, text, color, bg, pixels, **kwargs):
        self._text = text
        self._color = color
        self._bg = bg
        self._pixels = pixels
        self._photo = None
        self._plain_font = None
        tk.Label.__init__(self, master, bg=bg, bd=0, highlightthickness=0,
                          padx=0, pady=0, anchor="w",
                          font=_font(pixels * 72.0 / 96.0, None, FONT_ROLE_DISPLAY),
                          **kwargs)
        self._render()

    def _render(self):
        if self._plain_font is not None:
            tk.Label.configure(self, image="", text=self._text,
                               fg=self._color, font=self._plain_font, padx=0)
            return
        got = _gdi_title_photo(self._text, _ui_font_display or _ui_font_family,
                               self._pixels, self._color, self._bg)
        if got is None:
            tk.Label.configure(self, text=self._text, fg=self._color,
                               font=_font(self._pixels * 72.0 / 96.0, None,
                                          FONT_ROLE_DISPLAY))
            self._photo = None
            return
        image, left, _ = got
        self._photo = image
        tk.Label.configure(self, image=image, text="", padx=left)

    def configure(self, cnf=None, **kw):
        changed = False
        if "fg" in kw:
            self._color = kw.pop("fg")
            changed = True
        if "text" in kw:
            self._text = kw.pop("text")
            changed = True
        if "font" in kw:
            spec = kw.pop("font")
            plain = None if spec is None else tuple(spec)
            if plain is not None and len(plain) >= 2 and plain[1] == -self._pixels:
                plain = None
            self._plain_font = plain
            changed = True
        if "bg" in kw:
            self._bg = kw["bg"]
            changed = True
        if changed:
            self._render()
        if cnf or kw:
            tk.Label.configure(self, cnf, **kw)

    config = configure


class NavItem(_BASE_CANVAS):
    """侧边栏导航项：图标 + 文字，整行圆角高亮。"""

    def __init__(self, master, key, label, icon, command, height=36, width=180,
                 font_size=10, radius=None, under=None, **kwargs):
        import tkinter.font as tkfont

        if under is None:
            under = _under_of(master, Theme.SIDEBAR)
        self._font = tkfont.Font(
            family=_ui_font_family or "TkDefaultFont",
            size=-max(1, int(round(font_size * 96.0 / 72.0))))
        # 选中态在设计稿里是 600 字重，Tk 只有 400/700 两档，直接用 bold 那一档
        self._font_bold = tkfont.Font(
            family=_ui_font_family or "TkDefaultFont",
            size=-max(1, int(round(font_size * 96.0 / 72.0))), weight="bold")
        _BASE_CANVAS.__init__(self, master, width=width, height=height,
                              bg=under, highlightthickness=0, bd=0,
                              cursor="hand2", **kwargs)
        self.key = key
        self.label = label
        self.icon = icon
        self.command = command
        self.radius = Theme.RADIUS_NAV if radius is None else radius
        self.under = under
        self._width = width
        self.active = False
        self.hover = False
        self._hover_k = 0.0
        self._hover_job = None
        self._active_k = 0.0
        self._active_job = None
        self._keep = []

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", lambda event: self.command(self.key))
        self.bind("<Configure>", self._on_resize)
        self._render()

    def set_active(self, active):
        if active == self.active:
            return
        self.active = bool(active)
        self._animate_active(1.0 if self.active else 0.0)

    def _animate_active(self, target):
        """选中态不用瞬切：底色和左侧那条指示都走 5 帧，切页才像"移过去"。

        动画只改这一个几十像素的 Canvas，不触发排版，所以不会掉帧。
        """
        if self._active_job is not None:
            try:
                self.after_cancel(self._active_job)
            except Exception:
                pass
            self._active_job = None
        start = self._active_k
        steps = 5

        def step(index):
            self._active_k = start + (target - start) * index / float(steps)
            self._render()
            if index < steps:
                self._active_job = self.after(14, lambda: step(index + 1))
            else:
                self._active_k = target
                self._active_job = None
        step(1)

    def _on_enter(self, event=None):
        self.hover = True
        self._animate_hover(1.0)

    def _on_leave(self, event=None):
        self.hover = False
        self._animate_hover(0.0)

    def _animate_hover(self, target):
        """悬停底色不用瞬间切换，6 帧约 100ms 过渡过去，鼠标划过才不刺眼。"""
        if self._hover_job is not None:
            try:
                self.after_cancel(self._hover_job)
            except Exception:
                pass
            self._hover_job = None
        start = self._hover_k
        steps = 6

        def step(index):
            self._hover_k = start + (target - start) * index / float(steps)
            self._render()
            if index < steps:
                self._hover_job = self.after(16, lambda: step(index + 1))
            else:
                self._hover_k = target
                self._hover_job = None
        step(1)

    def _on_resize(self, event):
        if event.width > 1 and event.width != self._width:
            self._width = event.width
            self._render()

    def _render(self):
        self.delete("all")
        self._keep = []
        height = int(self.cget("height"))
        active_k = max(0.0, min(1.0, self._active_k))
        hover_k = max(0.0, min(1.0, self._hover_k))
        fill = _mix(Theme.NAV_HOVER, self.under, hover_k)
        if active_k > 0:
            fill = _mix(Theme.NAV_ON, fill, active_k)
        image = _rounded_photo(self._width, height, self.radius, fill, self.under)
        if image is not None:
            self.create_image(0, 0, image=image, anchor="nw")
            self._keep.append(image)

        color = _mix(Theme.TEXT, Theme.MUTED, hover_k)
        if active_k > 0:
            color = _mix(Theme.ACCENT, color, active_k)
        font = self._font_bold if active_k >= 0.5 else self._font
        _draw_named_icon(self, self.icon, 13, (height - 17) / 2.0, 17, color,
                         1.5, bg=fill)
        self.create_text(40, height / 2.0, text=self.label, anchor="w",
                         fill=color, font=font)


def set_titlebar_dark(root, dark, immediate=False):
    """让系统标题栏和界面同色，整块窗口从上到下连成一片。

    两件事：
      - 属性 20/19 是 DWMWA_USE_IMMERSIVE_DARK_MODE（Win10 20H1 起，更老的用 19），
        让标题栏文字跟深色底走；
      - 属性 35/34/36（Win11 22000+）直接指定标题栏、边框、标题文字的颜色，
        这才是「白条 + 灰面」消失的关键。老系统不认，静默跳过。

    两个坑：
      1. Tk 的 winfo_id() 是内层窗口，DWM 只认外层 Toplevel，必须先 GetParent；
      2. ctypes 里 GetParent 不声明 restype 会被截成 32 位有符号数，句柄一大就
         变成负数，之后每个 DwmSetWindowAttribute 都返回 E_HANDLE 而静默失败
         （界面看着"设了没生效"就是这么来的）。
    窗口刚创建时还没映射，设属性会返回 E_INVALIDARG，所以失败要重试。
    """
    if not IS_WINDOWS:
        return

    import ctypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    user32.GetParent.restype = ctypes.c_void_p
    user32.GetParent.argtypes = [ctypes.c_void_p]
    dwmapi.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                             ctypes.c_void_p, ctypes.c_uint]

    def colorref(hex_color):
        text = (hex_color or "").lstrip("#")
        if len(text) != 6:
            return None
        red = int(text[0:2], 16)
        green = int(text[2:4], 16)
        blue = int(text[4:6], 16)
        return (blue << 16) | (green << 8) | red

    def set_int(hwnd, attr, value):
        data = ctypes.c_int(value)
        return dwmapi.DwmSetWindowAttribute(
            hwnd, attr, ctypes.byref(data), ctypes.sizeof(data)) == 0

    def apply(attempt=0):
        try:
            inner = root.winfo_id()
            hwnd = user32.GetParent(ctypes.c_void_p(inner)) or inner
            if not hwnd:
                # 窗口还没映射，取不到外层句柄，等一下再来
                if attempt < 12:
                    root.after(120, lambda: apply(attempt + 1))
                return
            for attr in (20, 19):
                if set_int(hwnd, attr, 1 if dark else 0):
                    break

            # 只有标题栏颜色这一项值得重试：窗口没映射时它必然失败，
            # 而深色属性那时可能已经成功，不能拿它当"整体成功"的标志
            caption = colorref(getattr(Theme, "BG", None))
            painted = False
            if caption is not None:
                painted = set_int(hwnd, 35, caption)
                if painted:
                    set_int(hwnd, 34, caption)
                    text = colorref(getattr(Theme, "TEXT", None))
                    if text is not None:
                        set_int(hwnd, 36, text)
            # 返回值不可靠：窗口还没真正合成时它会返回成功，DWM 却在首帧
            # 把颜色重置回去。所以前 1.2 秒无脑重设几遍，反正只是几次
            # DwmSetWindowAttribute，代价可以忽略。
            if attempt < 10:
                root.after(120, lambda: apply(attempt + 1))
        except Exception:
            pass

    try:
        if immediate:
            apply(10)
        else:
            root.after(30, apply)
    except Exception:
        pass


def _resize_png_rgba(rgba, src_w, src_h, dst_w, dst_h):
    """把 RGBA 位图平滑缩放到目标尺寸（双线性，按 alpha 预乘）。

    侧栏签名只有 128×46 的源图，直接放大到 172 宽才不会在侧栏里显得小；
    预乘 alpha 是为了深色模式下白墨四周不出现一圈黑边。
    """
    out = bytearray(dst_w * dst_h * 4)
    for y in range(dst_h):
        fy = (y + 0.5) * src_h / float(dst_h) - 0.5
        if fy < 0:
            y0 = y1 = 0
            wy = 0.0
        else:
            y0 = int(fy)
            if y0 >= src_h:
                y0 = y1 = src_h - 1
                wy = 0.0
            else:
                y1 = min(src_h - 1, y0 + 1)
                wy = fy - y0
        for x in range(dst_w):
            fx = (x + 0.5) * src_w / float(dst_w) - 0.5
            if fx < 0:
                x0 = x1 = 0
                wx = 0.0
            else:
                x0 = int(fx)
                if x0 >= src_w:
                    x0 = x1 = src_w - 1
                    wx = 0.0
                else:
                    x1 = min(src_w - 1, x0 + 1)
                    wx = fx - x0
            corners = (
                ((y0 * src_w + x0) * 4, (1 - wx) * (1 - wy)),
                ((y0 * src_w + x1) * 4, wx * (1 - wy)),
                ((y1 * src_w + x0) * 4, (1 - wx) * wy),
                ((y1 * src_w + x1) * 4, wx * wy),
            )
            alpha = 0.0
            red = green = blue = 0.0
            for base, weight in corners:
                a = rgba[base + 3] / 255.0
                alpha += a * weight
                red += rgba[base] * a * weight
                green += rgba[base + 1] * a * weight
                blue += rgba[base + 2] * a * weight
            offset = (y * dst_w + x) * 4
            if alpha > 0:
                out[offset] = max(0, min(255, int(red / alpha + 0.5)))
                out[offset + 1] = max(0, min(255, int(green / alpha + 0.5)))
                out[offset + 2] = max(0, min(255, int(blue / alpha + 0.5)))
            out[offset + 3] = max(0, min(255, int(alpha * 255 + 0.5)))
    return out


def _wordmark_photo(under, width=172):
    """侧栏顶部的手写签名。

    浅色用黑墨、深色换米白墨，红笔两种底色下都保留；两枚都在构建时渲染好，
    运行时按当前明暗取用，并按侧栏底色做 alpha 合成。
    """
    variant = "dark" if getattr(Theme, "MODE", "light") == "dark" else "light"
    path = ASSET_DIR / ("wordmark-%s.png" % variant)
    if not path.is_file():
        return None
    key = ("wordmark-%s-%d" % (variant, width), under)
    owner = getattr(tk, "_default_root", None)
    if _ASSET_PHOTO_OWNER[0] is not owner:
        _ASSET_PHOTO_CACHE.clear()
        _ASSET_PHOTO_OWNER[0] = owner
    cached = _ASSET_PHOTO_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        src_w, src_h, rgba = _decode_png(path.read_bytes())
    except Exception:
        return None
    # 裁掉透明留白再居中：原图右侧留白比左侧多，按整张图居中会显得偏左、也显小
    min_x, min_y, max_x, max_y = src_w, src_h, -1, -1
    for y in range(src_h):
        row = y * src_w * 4
        for x in range(src_w):
            if rgba[row + x * 4 + 3] > 8:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < min_x or max_y < min_y:
        return None
    ink_w = max_x - min_x + 1
    ink_h = max_y - min_y + 1
    cropped = bytearray(ink_w * ink_h * 4)
    for y in range(ink_h):
        src_row = (min_y + y) * src_w * 4
        dst_row = y * ink_w * 4
        for x in range(ink_w):
            base = src_row + (min_x + x) * 4
            cropped[dst_row + x * 4:dst_row + x * 4 + 4] = rgba[base:base + 4]
    pad = 6
    target_w = max(1, int(width))
    inner_w = max(1, target_w - pad * 2)
    inner_h = max(1, int(round(ink_h * inner_w / float(ink_w))))
    scaled = _resize_png_rgba(cropped, ink_w, ink_h, inner_w, inner_h)
    canvas_w = target_w
    canvas_h = inner_h + pad * 2
    canvas = bytearray(canvas_w * canvas_h * 4)
    for y in range(inner_h):
        src_start = y * inner_w * 4
        dst_start = ((pad + y) * canvas_w + pad) * 4
        canvas[dst_start:dst_start + inner_w * 4] = scaled[src_start:src_start + inner_w * 4]
    return _tint_exact("wordmark-%s-%d" % (variant, width), canvas_w,
                       (canvas_w, canvas_h, canvas), "#000000", under, False, key)


def _ensure_icon_files(variant="light"):
    """返回预生成的品牌图标 (png 路径, ico 路径)。

    由 dev/build_app_icons.py 在构建期生成，运行期直接读取，无需现解码现拼 ICO。
    """
    png_path = ASSET_DIR / ("appicon-%s_256.png" % variant)
    ico_path = ASSET_DIR / ("appicon-%s.ico" % variant)
    return (png_path if png_path.is_file() else None,
            ico_path if ico_path.is_file() else None)


def _push_window_icon(root, ico_path):
    """再推一次 WM_SETICON。

    Tk 的 iconbitmap 只改窗口自己的图标，任务栏和 Alt+Tab 用的是
    ICON_BIG/ICON_SMALL 这两个槽位，改明暗之后要显式推一遍才会跟着换。
    """
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(root.winfo_id())
        if not hwnd:
            return
        image_icon, lr_loadfromfile, lr_defaultsize = 1, 0x0010, 0x0040
        wm_seticon, icon_small, icon_big = 0x0080, 0, 1
        user32.LoadImageW.restype = ctypes.c_void_p
        hicon = user32.LoadImageW(None, str(ico_path), image_icon, 0, 0,
                                  lr_loadfromfile | lr_defaultsize)
        if not hicon:
            return
        user32.SendMessageW(hwnd, wm_seticon, icon_big, hicon)
        user32.SendMessageW(hwnd, wm_seticon, icon_small, hicon)
        # 句柄交出去之后不能再销毁，留引用防止被回收
        handles = getattr(root, "_icon_handles", [])
        handles.append(hicon)
        root._icon_handles = handles
    except Exception:
        pass






def _elide_middle(text, limit=40):
    """路径太长时省略中段，保留开头与结尾，尾部往往是真正的目录名。"""
    if len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head - 1
    return text[:head] + u"\u2026" + text[-tail:]


def _attach_scroll(tree, bar, container, autohide=True, on_scroll=None):
    """给列表挂滚动条。新版风格内容不满一屏时自动收起（macOS 的做法）。

    on_scroll 在每次纵向滚动后调用：行高亮的圆角是靠贴图补的，行一动就得重贴。
    """
    def sync(first, last):
        bar.set(first, last)
        need = not (float(first) <= 0.001 and float(last) >= 0.999)
        if not autohide:
            need = True
        shown = bool(bar.winfo_manager())
        if need and not shown:
            bar.pack(side="right", fill="y", padx=(2, 0))
        elif not need and shown:
            bar.pack_forget()
        if on_scroll is not None:
            on_scroll()
    tree.configure(yscrollcommand=sync)
    if not autohide:
        bar.pack(side="right", fill="y")


# ---------------------------------------------------------------- 系统深浅色
# 与界面自身的明暗是两件事：这里改的是 Windows 全局主题（设置 → 个性化 → 颜色）。
# 做法与 theme-switcher 里的 PowerShell 脚本一致：写 HKCU 下的两个 DWORD，
# 再广播 WM_SETTINGCHANGE("ImmersiveColorSet") 让任务栏和已适配的应用立刻重绘。
SYSTEM_THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def system_theme_available():
    """这台机器有没有「全局深浅色」这一说。

    Win10/11：有（注册表项）；Win7 与麒麟/UOS 等 Linux：没有；
    macOS 10.14+：有，读的是 AppleInterfaceStyle。
    """
    if IS_MACOS:
        return True
    if not IS_WINDOWS:
        return False
    try:
        if sys.getwindowsversion().major < 10:
            return False
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SYSTEM_THEME_KEY) as key:
            winreg.QueryValueEx(key, "AppsUseLightTheme")
        return True
    except Exception:
        return False


def system_theme_is_dark():
    if IS_MACOS:
        try:
            done = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                                  capture_output=True, text=True, timeout=5)
            return "Dark" in (done.stdout or "")
        except Exception:
            return False
    if not IS_WINDOWS:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SYSTEM_THEME_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return int(value) == 0
    except Exception:
        return False


def _broadcast_color_change():
    """告诉所有窗口「配色变了」。个别机器上任务栏不跟随，重启资源管理器即可。

    必须扔到后台线程：这是 HWND_BROADCAST，主线程同步调就会一个一个等
    所有顶层窗口回消息，超时上限 2 秒——点一下外观「卡住几秒」就是这么来的。
    """
    def work():
        try:
            import ctypes
            result = ctypes.c_ulong()
            ctypes.windll.user32.SendMessageTimeoutW(
                0xFFFF,             # HWND_BROADCAST
                0x001A,             # WM_SETTINGCHANGE
                0, u"ImmersiveColorSet",
                0x0002,             # SMTO_ABORTIFHUNG
                2000, ctypes.byref(result))
        except Exception:
            pass

    try:
        import threading
        threading.Thread(target=work, daemon=True).start()
    except Exception:
        pass


def set_system_theme(dark):
    """切换全局深浅色，成功返回 True。

    Windows：同时写 AppsUseLightTheme（应用）与 SystemUsesLightTheme
    （系统与任务栏），避免出现「应用深色 + 任务栏浅色」的混搭。
    macOS：交给 System Events 改外观偏好，等同在系统设置里点一下。
    """
    if IS_MACOS:
        script = ('tell application "System Events" to tell appearance preferences '
                  'to set dark mode to %s' % ("true" if dark else "false"))
        try:
            done = subprocess.run(["osascript", "-e", script],
                                  capture_output=True, timeout=10)
            return done.returncode == 0
        except Exception:
            return False
    if not IS_WINDOWS:
        return False
    value = 0 if dark else 1
    try:
        import winreg
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, SYSTEM_THEME_KEY, 0,
                                 winreg.KEY_SET_VALUE)
        try:
            for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False
    _broadcast_color_change()
    return True


def _setup_style():
    """按当前风格与配色重新配置 ttk。

    固定用 clam：vista 主题只在 Windows 上存在，Linux 上没有，
    两个平台的界面就会长得不一样。
    """
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure(".", background=Theme.BG, foreground=Theme.TEXT, font=_font(10))
    style.configure("TFrame", background=Theme.BG)
    style.configure("TLabel", background=Theme.BG, foreground=Theme.TEXT)

    style.configure("TButton", background=Theme.BTN, foreground=Theme.TEXT,
                    bordercolor=Theme.BORDER, lightcolor=Theme.BTN,
                    darkcolor=Theme.BTN, relief="flat", padding=(10, 6),
                    font=_font(10))
    style.map("TButton",
              background=[("disabled", Theme.BTN), ("pressed", Theme.BTN_PRESS),
                          ("active", Theme.BTN_HOVER)],
              foreground=[("disabled", Theme.FAINT)])

    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("Treeview", background=Theme.CARD, fieldbackground=Theme.CARD,
                    foreground=Theme.TEXT, borderwidth=0, relief="flat",
                    rowheight=38, font=_font(10))
    style.map("Treeview",
              background=[("selected", Theme.SELECT)],
              foreground=[("selected", Theme.SELECT_FG)])
    style.configure("Treeview.Heading", background=Theme.HEADING,
                    foreground=Theme.FAINT, relief="flat", borderwidth=0,
                    padding=(6, 8), font=_font(9), lightcolor=Theme.HEADING,
                    darkcolor=Theme.HEADING, bordercolor=Theme.HEADING)
    style.map("Treeview.Heading", background=[("active", Theme.HEADING)])

    style.configure("Side.Treeview", background=Theme.CARD, fieldbackground=Theme.CARD,
                    foreground=Theme.TEXT, borderwidth=0, relief="flat",
                    rowheight=32, font=_font(10))
    style.map("Side.Treeview",
              background=[("selected", Theme.SELECT)],
              foreground=[("selected", Theme.SELECT_FG)])

    style.configure("Vertical.TScrollbar", background=Theme.SCROLL,
                    troughcolor=Theme.CARD, bordercolor=Theme.CARD,
                    arrowcolor=Theme.MUTED, relief="flat", arrowsize=10, width=10,
                    lightcolor=Theme.CARD, darkcolor=Theme.CARD)
    style.map("Vertical.TScrollbar", background=[("active", Theme.SCROLL_HOVER)])

    # 只留一条淡色滑块，去掉上下箭头
    style.layout("Slim.Vertical.TScrollbar", [
        ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Slim.Vertical.TScrollbar", background=Theme.SCROLL,
                    troughcolor=Theme.CARD, bordercolor=Theme.CARD,
                    lightcolor=Theme.SCROLL, darkcolor=Theme.SCROLL,
                    relief="flat", width=8)
    style.map("Slim.Vertical.TScrollbar",
              background=[("active", Theme.SCROLL_HOVER)])

    style.configure("Thin.Horizontal.TProgressbar", thickness=3,
                    background=Theme.ACCENT, troughcolor=Theme.BG,
                    bordercolor=Theme.BG, lightcolor=Theme.ACCENT,
                    darkcolor=Theme.ACCENT)


def _capture_window_photo(widget):
    """把窗口当前内容抓成一张贴图（Windows 专用，失败返回 None）。

    用途：换主题要整棵树重建，重建期间界面是半成品，看着一顿一顿。先把这一刻的
    画面冻住盖上去，重建完再淡出，用户看到的就是一次干净的切换。
    """
    if not IS_WINDOWS:
        return None
    try:
        import base64
        import ctypes
        import struct
        import zlib
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        # 显式声明签名：64 位下不声明，传 HDC 会被当成 int 溢出，直接抛 ArgumentError
        user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.GetWindowDC.argtypes = [ctypes.c_void_p]
        user32.GetWindowDC.restype = ctypes.c_void_p
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        user32.PrintWindow.restype = ctypes.c_int
        hwnd = user32.GetParent(widget.winfo_id())
        rect = ctypes.wintypes.RECT() if hasattr(ctypes, "wintypes") else None
        import ctypes.wintypes as wintypes
        # 只要客户区：整窗抓会把标题栏也画进去，盖回客户区时就整体下移一截
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width < 8 or height < 8:
            return None
        window_dc = user32.GetWindowDC(hwnd)
        mem_dc = gdi32.CreateCompatibleDC(window_dc)
        bmp = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        gdi32.SelectObject(mem_dc, bmp)
        user32.PrintWindow(hwnd, mem_dc, 0x1)  # PW_CLIENTONLY
        header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0,
                             width * height * 4, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(header + b"\x00" * (width * height * 4))
        rows = gdi32.GetDIBits(mem_dc, bmp, 0, height, ctypes.byref(buf, 40),
                               ctypes.byref(buf), 0)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, window_dc)
        if rows != height:
            return None
        # 严格按 w*h*4 切：create_string_buffer 末尾多一个 NUL，
        # 不截断的话逐像素交换到最后一个像素会越界
        raw = bytearray(buf.raw[40:40 + width * height * 4])
        # 用步长切片做 BGR→RGB 和补 alpha：逐像素循环要两百多毫秒，
        # 这一步才是抓图慢的主因，切片是 C 层实现的，几十万像素也就几毫秒
        raw[0::4], raw[2::4] = raw[2::4], bytes(raw[0::4])
        raw[3::4] = b"\xff" * (width * height)
        # 造一张 RGBA PNG，交给 PhotoImage 读；直接 put 一百万个像素太慢
        stride = width * 4
        lines = b"".join(b"\x00" + bytes(raw[y * stride:(y + 1) * stride])
                         for y in range(height))

        def chunk(tag, payload):
            body = tag + payload
            return (struct.pack(">I", len(payload)) + body +
                    struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))
        png = (b"\x89PNG\r\n\x1a\n" +
               chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
               chunk(b"IDAT", zlib.compress(lines, 3)) +
               chunk(b"IEND", b""))
        return tk.PhotoImage(data=base64.b64encode(png).decode("ascii"))
    except Exception:
        return None


class SearchWindow:
    """工具主窗口。

    外壳是侧边栏导航 + 右侧内容区，一个页面就是一个工具。以后要加新工具，
    在 PAGES 里登记一项、写一个 _build_xxx_page 就够了，不用动其他页面的代码。
    业务逻辑只有一份，风格与明暗只影响配色和圆角。
    """

    PLACEHOLDER = u"搜索文件名、文件夹名或正文，例如：合同、2024 预算"
    PLACEHOLDER_HERO = u"搜索文件、文件夹或正文"
    EMPTY_TEXT = u"搜索你的本地文件"
    TIPS = (u"在结果上双击可打开文件；文件夹结果双击即进入该文件夹。\n"
            u"右键可复制完整路径。Ctrl+F 回到搜索框，Esc 清空，"
            u"F5 重建选中文件夹的索引。")

    RECENT_H = 26

    MODE_OPTIONS = (("light", u""), ("dark", u""))
    MODE_ICONS = ["sun", "moon"]

    PAGES = (
        ("search", u"文件检索", "search"),
        ("theme", u"系统外观", "display"),
        ("settings", u"设置", "sliders"),
    )

    PAGE_HEADERS = {
        "search": (u"文件检索",
                   u"在已索引的文件夹里搜文件名、文件夹名与正文，"
                   u"各级子目录都会扫到"),
        "theme": (u"系统外观",
                  u"切换 Windows 的全局深浅色，任务栏和其他应用会跟随"),
        "settings": (u"设置",
                     u"索引库位置、占用与清理"),
    }

    def __init__(self, root):
        self.root = root
        self.store = Store()
        self.queue = queue.Queue()
        self.search_job = None
        self.results = []
        self.folders = []
        self.busy = False
        self.placeholder_active = True
        self.page = "search"
        self._poll_id = None
        # 分帧重建期间为 False：这时的键盘快捷键、轮询回填都得让路，
        # 否则会摸到已经被销毁的控件
        self._ready = False
        self._rebuild_queue = []
        self._pending_theme = ("", "search")
        # 初始界面也放进独立的 stage 容器里，换主题时新 stage 可以直接 place
        # 在旧 stage 底下完成全部布局与 RoundPanel 绘制，最后一次 lift() 原子翻面。
        self._active_stage = tk.Frame(root, bg=Theme.BG)
        self._active_stage.place(x=0, y=0, relwidth=1, relheight=1)
        self._host = self._active_stage
        self._stage = None
        self._queued_mode = None

        self.nav_items = {}
        self.pages = {}
        self.seg_mode = None
        self.tiles = {}
        self.theme_state = None
        self.theme_hint = None
        self.db_label = None

        saved = _load_settings()
        mode = saved.get("mode") or saved.get("theme") or "light"

        root.title(u"%s" % APP_NAME)
        root.geometry("1180x720")
        root.minsize(1020, 660)
        resolve_ui_font(root)
        Theme.apply("mac", mode)
        _setup_style()
        root.configure(bg=Theme.BG)
        self._active_stage.configure(bg=Theme.BG)
        # 图标有浅色 / 深色两枚，跟着窗口明暗换。标题栏颜色本来就跟着窗口
        # 明暗走，图标跟同一路信号，才不会出现深色图标贴在浅色标题栏上。
        # Windows 只走 ICO：任务栏和 Alt+Tab 只认 WM_SETICON 这个口，
        # iconphoto 塞过去也还是会被系统换成 exe 的默认图标。
        self.apply_window_icon()
        set_titlebar_dark(root, Theme.MODE == "dark")

        self._build_all()
        self._fade_in_window()

        def hotkey(func):
            return lambda event: func() if self._ready else None

        root.bind("<Control-f>", hotkey(self._focus_entry))
        root.bind("<Control-F>", hotkey(self._focus_entry))
        root.bind("<Escape>", hotkey(self.clear_search))
        root.bind("<F5>", hotkey(self.reindex_selected))
        root.bind("<Control-Key-1>", hotkey(lambda: self.show_page("search")))
        root.bind("<Control-Key-2>", hotkey(lambda: self.show_page("theme")))
        root.bind("<Control-Key-3>", hotkey(lambda: self.show_page("settings")))

        self._poll_id = root.after(120, self.poll_queue)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.hero_entry.focus_set()
        if self.store.needs_reindex():
            self.update_status(u"索引结构已更新：需要重建一次才能搜到文件夹名")
            root.after(900, self._prompt_reindex)

    # ------------------------------------------------------------ 外壳
    def _reset_maps(self):
        self.nav_items = {}
        self.pages = {}
        self.seg_mode = None
        self.tiles = {}
        self.theme_state = None
        self.theme_hint = None

    def _build_shell(self):
        """侧栏 + 分隔线 + 内容容器。切主题时分帧做，一帧只建一部分。"""
        self._build_sidebar()

        # 侧栏与内容之间一条 1px 细线：同色背景上不画线会分不清边界，
        # 画粗了又像两个程序拼在一起，1px 刚好
        divider = tk.Frame(self._host, bg=Theme.HAIRLINE, width=1)
        divider.pack(side="left", fill="y")

        self.content = tk.Frame(self._host, bg=Theme.BG)
        self.content.pack(side="left", fill="both", expand=True,
                          padx=(32, 32), pady=(26, 24))
        # 页面容器：place 铺满时用的是宿主控件自身的尺寸，不含 pack 的 padx/pady。
        # 直接铺在 content 上会把 34/26 的留白吃掉，输入框右端就顶到窗口边缘，
        # 圆角被切掉——之前"这里不是圆角"就是这么来的。
        self.page_host = tk.Frame(self.content, bg=Theme.BG)
        self.page_host.pack(fill="both", expand=True)

    def _build_pages(self):
        self.pages["search"] = self._build_search_page()
        self.pages["theme"] = self._build_theme_page()
        self.pages["settings"] = self._build_settings_page()
        self._stack_pages()

    def _stack_pages(self):
        """三页同时铺在内容区，靠 z 序决定谁在上面。

        全部常驻 place 后，切页只需 frame.lift()，不触发 place_forget/place
        引起的几何重排与 RoundPanel 重绘；最小化恢复时由 RoundPanel._drawn_key
        缓存直接跳过重绘。
        """
        current = self.pages.get(self.page) or next(iter(self.pages.values()))
        for frame in self.pages.values():
            try:
                frame.place(x=0, y=0, relwidth=1, relheight=1)
            except Exception:
                pass
        try:
            current.lift()
        except Exception:
            pass

    def _finish_build(self):
        self._build_menu()
        self.refresh_folders()
        self._reset_results()
        self._enter_empty_state()
        self._show_empty(self.EMPTY_TEXT)
        self._render_recent()
        self._sync_recent_visibility()
        self.update_status(u"就绪")
        self._refresh_theme_page()
        self._refresh_settings()
        if self._stage is None:
            self.show_page(self.page, focus=False)
        self._ready = True

    def _build_all(self):
        self._reset_maps()
        self._build_shell()
        self._build_pages()
        self._finish_build()

    def _build_sidebar(self):
        bar = tk.Frame(self._host, bg=Theme.SIDEBAR, width=Theme.NAV_W)
        bar.pack(side="left", fill="y")
        bar.pack_propagate(False)
        self.sidebar = bar

        head = tk.Frame(bar, bg=Theme.SIDEBAR)
        head.pack(side="top", fill="x", pady=(36, 26))
        # 手写签名做标识；贴图缺失时退回文字，至少不空着。
        # 居中对齐：签名放大了之后靠左会贴着窗口边，右侧空出一大块。
        logo = _wordmark_photo(Theme.SIDEBAR, width=168)
        if logo is not None:
            mark = tk.Label(head, image=logo, bg=Theme.SIDEBAR, bd=0,
                            highlightthickness=0, padx=0, pady=0)
            mark.image = logo
            mark.pack(anchor="center")
        else:
            tk.Label(head, text=u"%s" % APP_NAME, bg=Theme.SIDEBAR, fg=Theme.TEXT,
                     font=_font(15, "bold", FONT_ROLE_DISPLAY),
                     anchor="center").pack(fill="x")

        nav = tk.Frame(bar, bg=Theme.SIDEBAR, padx=12)
        nav.pack(side="top", fill="x")
        for key, label, icon in self.PAGES:
            item = NavItem(nav, key, label, icon, self.show_page,
                           height=38, font_size=9, under=Theme.SIDEBAR)
            item.pack(fill="x", pady=1)
            self.nav_items[key] = item

        foot = tk.Frame(bar, bg=Theme.SIDEBAR, padx=12, pady=18)
        foot.pack(side="bottom", fill="x")
        # 一行小字把「不联网」说清楚，放在明暗开关上面，不抢导航的注意力。
        # 用 Canvas 画：RoundPanel 的 Canvas 请求宽度是 378，放进侧栏会被撑满，
        # 胶囊就变成一根横贯侧栏的长条。
        import tkinter.font as tkfont
        text = u"仅本机 · 不联网"
        font = _font(8.25)
        text_w = tkfont.Font(font=font).measure(text)
        badge_w = 10 + 12 + 6 + text_w + 10
        badge_h = 26
        badge = tk.Canvas(foot, width=badge_w, height=badge_h,
                          bg=Theme.SIDEBAR, highlightthickness=0, bd=0)
        badge.pack(anchor="center", pady=(0, 8))
        self._pill(badge, 0, 0, badge_w, badge_h, Theme.CARD,
                   border=Theme.BORDER)
        _draw_named_icon(badge, "lock", 10, (badge_h - 12) / 2.0, 12,
                         Theme.MUTED, 1.7, bg=Theme.CARD)
        badge.create_text(10 + 12 + 6, badge_h / 2.0, text=text, anchor="w",
                          fill=Theme.MUTED, font=font)
        self.seg_mode = Segmented(foot, self.MODE_OPTIONS, Theme.MODE,
                                  self._switch_mode, height=32, padx=8,
                                  under=Theme.SIDEBAR, icons=self.MODE_ICONS,
                                  border=Theme.BORDER)
        # 侧栏底部这个开关原来靠左，右边空出一大截，跟上面的导航项对不齐；
        # 居中之后左右留白相等，视觉上才站得住
        self.seg_mode.pack(anchor="center")
        # 这里原本还压了一条分隔线，可它离滑块太远、又只画到一半，
        # 看着像一段没画完的框；同色侧栏本身也不需要这条线

    def _page_header(self, parent, key, trailing=None, subtitle=True):
        title, subtitle_text = self.PAGE_HEADERS[key]
        head = tk.Frame(parent, bg=Theme.BG)
        head.pack(fill="x", pady=(0, 20))
        text = tk.Frame(head, bg=Theme.BG)
        text.pack(side="left", fill="x", expand=True)
        # 设计稿标题的 line-height 是 1.15（28px → 33px），Tk 用字体自带行高
        # 会到 46px，整块内容跟着往下掉；这里把标题放进固定高度的槽里压回去。
        title_slot = tk.Frame(text, bg=Theme.BG, height=33)
        title_slot.pack(fill="x")
        title_slot.pack_propagate(False)
        title_label = TitleLabel(title_slot, title, Theme.TEXT, Theme.BG, 28)
        title_label.pack(fill="both", expand=True)
        # 切页时标题从底色淡入，给换页一个"落下来"的落点，不至于硬切
        parent.title_label = title_label
        if subtitle:
            sub = tk.Label(text, text=subtitle_text, bg=Theme.BG, fg=Theme.MUTED,
                           font=_font(9), anchor="w", justify="left")
            sub.pack(fill="x", pady=(7, 0))
            parent.subtitle_label = sub
        else:
            parent.subtitle_label = None
        if trailing is not None:
            holder = tk.Frame(head, bg=Theme.BG)
            holder.pack(side="right", anchor="n")
            trailing(holder)
        return parent.subtitle_label

    def show_page(self, key, focus=True):
        if key not in self.pages:
            return
        changed = (key != self.page)
        self.page = key
        self._last_page = key
        frame = self.pages[key]
        # 三页已全部 place，切页直接刷新数据 + 补齐首次未画的卡片 + lift()，
        # 不做 place_forget，避免几何重排闪烁。
        if key == "theme":
            self._refresh_theme_page()
        elif key == "settings":
            self._refresh_settings()
        try:
            if not frame.place_info():
                frame.place(x=0, y=0, relwidth=1, relheight=1)
            _flush_panels(frame)
            frame.lift()
        except Exception:
            pass
        for name, item in self.nav_items.items():
            item.set_active(name == key)
        if changed:
            self._fade_in_title(frame)
        if key == "search" and focus:
            self._active_entry().focus_set()

    # ------------------------------------------------------------ 检索页
    def _build_search_page(self):
        """检索页：结果态 = 页头 + 搜索框 + 工作区；空态只留工作区。

        两态共用左侧文件夹卡，右侧在「结果卡」和「居中 hero」之间切换。
        """
        page = tk.Frame(self.page_host, bg=Theme.BG)
        # 状态文字不占版面，但保留控件给回归和状态回显使用
        self.status = tk.Label(page, text=u"", bg=Theme.BG, fg=Theme.MUTED,
                               font=_font(8))
        self.search_state = "empty"
        self.sel_index = None
        self.hover_index = None
        self.folder_index = None
        self.folder_hover = None
        self.visible_results = []
        self.clear_buttons = []
        self.fields = {}
        self._row_keep = []

        self.head_wrap = tk.Frame(page, bg=Theme.BG)
        self.head_wrap.pack(fill="x")
        self._build_search_head(self.head_wrap)

        self.workspace = tk.Frame(page, bg=Theme.BG)
        self.workspace.pack(fill="both", expand=True, pady=(16, 0))

        self._build_folder_card(self.workspace)

        self.right_host = tk.Frame(self.workspace, bg=Theme.BG)
        self.right_host.pack(side="left", fill="both", expand=True, padx=(16, 0))
        self._build_results_card(self.right_host)
        self._build_hero(self.right_host)
        return page

    def _build_search_head(self, parent):
        head = tk.Frame(parent, bg=Theme.BG)
        # 20px 里扣掉搜索框外面那 3px 光晕留白，视觉间距才和设计稿一样
        head.pack(fill="x", pady=(0, 17))
        title_slot = tk.Frame(head, bg=Theme.BG, height=33)
        title_slot.pack(side="left", fill="both", expand=True)
        title_slot.pack_propagate(False)
        self.title_label = TitleLabel(
            title_slot, u"文件检索", Theme.TEXT, Theme.BG, 28)
        self.title_label.pack(fill="both", expand=True)
        self.subtitle_label = None

        metrics = tk.Frame(head, bg=Theme.BG)
        metrics.pack(side="right", pady=(8, 0))
        self.metrics = {}
        for key, caption in (("docs", u"文档"), ("dirs", u"文件夹"),
                             ("size", u"")):
            group = tk.Frame(metrics, bg=Theme.BG)
            group.pack(side="left", padx=(18, 0))
            value = tk.Label(group, text=u"0", bg=Theme.BG, fg=Theme.TEXT,
                             font=_font(10.5, "bold"))
            value.pack(side="left")
            if caption:
                tk.Label(group, text=caption, bg=Theme.BG, fg=Theme.MUTED,
                         font=_font(8)).pack(side="left", padx=(4, 0))
            self.metrics[key] = value

        self._build_searchbar(parent, 48, "top_entry", keycap=True)
        self.top_entry.bind("<Return>", lambda event: self.run_search())
        self.top_entry.bind(
            "<KeyRelease>",
            lambda event: (self.schedule_search(event),
                           self._sync_clear_button()))
        self.top_entry.bind("<Down>", self._jump_to_results)

    def _build_searchbar(self, parent, height, attr, keycap=False,
                         placeholder=False, pady=(0, 0),
                         placeholder_text=None):
        # 外面多留 3px 给聚焦光晕：设计稿是 1px 强调色描边 + 3px 淡蓝外圈，
        # 不是一条硬邦邦的深蓝线。
        wrap = tk.Frame(parent, bg=Theme.BG, height=height + 6)
        wrap.pack(fill="x", pady=pady)
        wrap.pack_propagate(False)
        glow = tk.Canvas(wrap, bg=Theme.BG, highlightthickness=0, bd=0)
        glow.pack(fill="both", expand=True)
        field = RoundPanel(glow, radius=14, fill=Theme.FIELD, under=Theme.BG,
                           pad=1, pad_x=14, border=Theme.FIELD_BORDER,
                           shadow=False)
        field_win = glow.create_window(3, 3, anchor="nw", window=field)
        row = field.inner

        def layout_glow(event=None):
            width = glow.winfo_width()
            box_h = glow.winfo_height()
            if width <= 6 or box_h <= 6:
                return
            glow.itemconfigure(field_win, width=width - 6, height=box_h - 6)
            glow.delete("glow")
            if getattr(field, "_focused", False):
                item = self._round_rect(glow, 0, 0, width, box_h, 17,
                                        Theme.ACCENT_SOFT, under=Theme.BG)
                glow.addtag_withtag("glow", item)

        def set_glow(on):
            field._focused = on
            layout_glow()

        field.set_glow = set_glow
        glow.bind("<Configure>", layout_glow)

        glass = tk.Canvas(row, width=18, height=18, bg=Theme.FIELD,
                          highlightthickness=0, bd=0)
        glass.pack(side="left", padx=(0, 10))
        _draw_named_icon(glass, "search", 0, 0, 18, Theme.MUTED, 1.5,
                         bg=Theme.FIELD)

        if keycap:
            # 设计稿里是个 6px 圆角、1px 描边的键帽，不是一块纯色文字
            import tkinter.font as tkfont
            cap_font = _font(7.5)
            cap_w = tkfont.Font(font=cap_font).measure(u"Ctrl F") + 14
            cap = tk.Canvas(row, width=cap_w, height=20, bg=Theme.FIELD,
                            highlightthickness=0, bd=0, cursor="hand2")
            cap.pack(side="right")
            photo = _rounded_photo(cap_w, 20, 6, Theme.PREVIEW, Theme.FIELD,
                                   border=Theme.BORDER)
            if photo is not None:
                cap.create_image(0, 0, image=photo, anchor="nw")
                cap.image = photo
            cap.create_text(cap_w / 2.0, 10, text=u"Ctrl F", fill=Theme.MUTED,
                            font=cap_font)
            clear = tk.Canvas(row, width=24, height=24, bg=Theme.FIELD,
                              highlightthickness=0, bd=0, cursor="hand2")
            clear.pack(side="right", padx=(0, 6))
            clear.bind("<Button-1>", lambda event: self.clear_search())
            clear.bind("<Enter>",
                       lambda event: self._paint_clear_button(clear, True))
            clear.bind("<Leave>",
                       lambda event: self._paint_clear_button(clear, False))
            self.clear_buttons.append((clear, attr, placeholder))

        entry = tk.Entry(row, font=_font(10), relief="flat", bd=0,
                         bg=Theme.FIELD, fg=Theme.TEXT,
                         insertbackground=Theme.TEXT, highlightthickness=0)
        entry.pack(side="left", fill="both", expand=True, padx=(0, 4))
        setattr(self, attr, entry)
        self.fields[attr] = field
        if keycap:
            cap.bind("<Button-1>",
                     lambda event, widget=entry: (widget.focus_set(),
                                                  widget.icursor("end")))
            Tooltip(cap, u"按 Ctrl+F 随时回到搜索框。")

        entry.bind("<FocusIn>", lambda event, f=field: self._on_focus_in(event, f))
        entry.bind("<FocusOut>", lambda event, f=field: self._on_focus_out(event, f))
        if placeholder:
            entry.insert(0, placeholder_text or self.PLACEHOLDER_HERO)
            entry.configure(fg=Theme.FAINT, insertwidth=1,
                            insertbackground=Theme.FIELD)
            entry.bind("<KeyPress>", self._on_key_press)
        return field, entry

    def _build_folder_card(self, parent):
        wrap = tk.Frame(parent, bg=Theme.BG, width=248)
        wrap.pack(side="left", fill="y")
        wrap.pack_propagate(False)
        card = RoundPanel(wrap, border=Theme.BORDER, pad=16)
        card.pack(fill="both", expand=True)
        self.folder_card = card
        inner = card.inner

        head = tk.Frame(inner, bg=Theme.CARD)
        head.pack(fill="x")
        tk.Label(head, text=u"索引文件夹", bg=Theme.CARD, fg=Theme.TEXT,
                 font=_font(10, "bold")).pack(side="left")
        self.folder_count = tk.Label(head, text="", bg=Theme.CARD,
                                     fg=Theme.MUTED, font=_font(8))
        self.folder_count.pack(side="left", padx=(8, 0))
        _inline_hint(head, u"检索只在这几个文件夹里进行。数字是已收录的文档篇数。"
                           u"索引只记住文件位置和正文片段，不会复制或移动原文件。",
                     bg=Theme.CARD, size=14, padx=3)
        self.btn_add = RoundButton(head, u"", self.choose_folder,
                                   kind="ghost", height=28, width=28,
                                   icon="plus", under=Theme.CARD)
        self.btn_add.pack(side="right")
        Tooltip(self.btn_add, u"选一个文件夹加进索引。第一次会把里面的文档全部读一遍，"
                              u"之后只处理改动过的文件。")

        foot = tk.Frame(inner, bg=Theme.CARD)
        foot.pack(side="bottom", fill="x", pady=(12, 0))
        meta = tk.Frame(foot, bg=Theme.CARD)
        meta.pack(fill="x", pady=(0, 10))
        tk.Label(meta, text=u"索引占用", bg=Theme.CARD, fg=Theme.MUTED,
                 font=_font(8)).pack(side="left")
        self.folder_size = tk.Label(meta, text="", bg=Theme.CARD,
                                    fg=Theme.MUTED, font=_font(8))
        self.folder_size.pack(side="right")
        actions = tk.Frame(foot, bg=Theme.CARD)
        actions.pack(fill="x")
        self.btn_refresh = RoundButton(actions, u"更新索引", self.reindex_selected,
                                       height=34, font_size=8.625,
                                       under=Theme.CARD)
        self.btn_refresh.pack(side="left", fill="x", expand=True)
        Tooltip(self.btn_refresh, u"重新扫一遍选中的文件夹：新加的文件补进来，"
                                  u"改过的重新抽取正文，没动过的直接跳过。\n\n"
                                  u"只读文件，不会修改它们。")
        more = tk.Canvas(actions, width=34, height=34, bg=Theme.CARD,
                         highlightthickness=0, bd=0, cursor="hand2")
        more.pack(side="left", padx=(6, 0))

        def draw_more(hover=False):
            more.delete("all")
            fill = Theme.CARD
            if hover:
                self._round_rect(more, 0, 0, 34, 34, 9, Theme.NAV_HOVER)
                fill = Theme.NAV_HOVER
            _draw_named_icon(more, "dots", 9.5, 9.5, 15, Theme.MUTED, 1.8,
                             bg=fill)

        draw_more()
        more.bind("<Enter>", lambda event: draw_more(True))
        more.bind("<Leave>", lambda event: draw_more(False))
        more.bind("<Button-1>", lambda event: self._show_folder_menu())
        self.btn_remove = more
        Tooltip(self.btn_remove, u"更多操作：打开、定位或移除选中的文件夹。")

        self.folder_canvas = tk.Canvas(inner, bg=Theme.CARD,
                                       highlightthickness=0, bd=0)
        self.folder_canvas.pack(fill="both", expand=True, pady=(12, 0))
        self.folder_canvas.bind("<Configure>",
                                lambda event: self._render_folders())
        self.folder_canvas.bind("<Button-1>", self._on_folder_click)
        self.folder_canvas.bind("<Motion>", self._on_folder_motion)
        self.folder_canvas.bind("<Leave>",
                                lambda event: self._set_folder_hover(None))
        self.folder_canvas.bind(
            "<MouseWheel>",
            lambda event: self.folder_canvas.yview_scroll(
                int(-event.delta / 120), "units"))

    def _build_results_card(self, parent):
        card = RoundPanel(parent, border=Theme.BORDER, pad=16)
        self.results_card = card
        inner = card.inner

        head = tk.Frame(inner, bg=Theme.CARD)
        head.pack(fill="x")
        tk.Label(head, text=u"搜索结果", bg=Theme.CARD, fg=Theme.TEXT,
                 font=_font(10, "bold")).pack(side="left")
        self.result_count = tk.Label(head, text="", bg=Theme.CARD,
                                     fg=Theme.MUTED, font=_font(8))
        self.result_count.pack(side="left", padx=(8, 0))
        self.result_filter = "all"
        self.seg_filter = Segmented(
            head, (("all", u"全部"), ("file", u"文件"), ("dir", u"文件夹")),
            "all", self.set_result_filter, height=28, font_size=8.625,
            under=Theme.CARD, padx=9)
        self.seg_filter.pack(side="right")

        # 预览条按设计稿贴住卡片左右和底边：挂在卡片画布上，不走 inner 的
        # 16px 内边距；只圆下角，上沿一条描边就是分隔线。
        self.preview = RoundPanel(card.canvas, radius=16, fill=Theme.PREVIEW,
                                  under=Theme.BG, pad=14, pad_x=16,
                                  auto_height=True, shadow=False,
                                  corners="bottom", border=Theme.BORDER)
        self._build_preview(self.preview.inner)
        self._preview_win = card.canvas.create_window(
            0, 0, anchor="nw", window=self.preview)
        card.canvas.bind("<Configure>", self._place_preview, add="+")
        self.preview.bind("<Configure>",
                          lambda event: self._place_preview())
        self._preview_visible = True

        holder = tk.Frame(inner, bg=Theme.CARD)
        holder.pack(fill="both", expand=True, pady=(10, 0))
        self.result_holder = holder
        self.result_canvas = tk.Canvas(holder, bg=Theme.CARD,
                                       highlightthickness=0, bd=0,
                                       takefocus=1)
        self.result_canvas.pack(side="left", fill="both", expand=True)
        self.result_scroll = SlimScrollbar(holder,
                                           command=self.result_canvas.yview,
                                           under=Theme.CARD)
        self.result_scroll.pack(side="right", fill="y", padx=(2, 0))
        self.result_canvas.configure(yscrollcommand=self.result_scroll.set)
        self.result_canvas.bind("<Configure>",
                                lambda event: self._render_results())
        self.result_canvas.bind("<MouseWheel>", self._on_result_wheel)
        self.result_canvas.bind("<Button-1>", self._on_result_click)
        self.result_canvas.bind("<Double-1>", lambda event: self.open_selected())
        self.result_canvas.bind("<Button-3>", self._on_result_context)
        self.result_canvas.bind("<Motion>", self._on_result_motion)
        self.result_canvas.bind("<Leave>",
                                lambda event: self._set_result_hover(None))
        self.result_canvas.bind("<Up>", lambda event: self._move_selection(-1))
        self.result_canvas.bind("<Down>", lambda event: self._move_selection(1))
        self.result_canvas.bind("<Return>", lambda event: self.open_selected())

    def _build_preview(self, parent):
        head = tk.Frame(parent, bg=Theme.PREVIEW)
        head.pack(fill="x")
        left = tk.Frame(head, bg=Theme.PREVIEW)
        left.pack(side="left", fill="x", expand=True)
        self.pv_name = tk.Label(left, text=u"预览", bg=Theme.PREVIEW,
                                fg=Theme.TEXT,
                                font=_font(10, "bold"),
                                anchor="w")
        self.pv_name.pack(side="left")
        self.pv_path = tk.Label(left, text="", bg=Theme.PREVIEW,
                                fg=Theme.MUTED, font=_font(8), anchor="w")
        self.pv_path.pack(side="left", padx=(8, 0))

        actions = tk.Frame(head, bg=Theme.PREVIEW)
        actions.pack(side="right")
        self.pv_open_btn = RoundButton(actions, u"打开文件", self.open_selected,
                                       kind="primary", height=30, font_size=8.25,
                                       padx=12, under=Theme.PREVIEW)
        self.pv_open_btn.pack(side="left")
        self.pv_copy_btn = RoundButton(actions, u"复制路径", self.copy_path,
                                       kind="ghost", height=30, font_size=8.25,
                                       padx=12, under=Theme.PREVIEW)
        self.pv_copy_btn.pack(side="left", padx=(6, 0))
        self.pv_open_btn.set_enabled(False)
        self.pv_copy_btn.set_enabled(False)

        self.pv_meta = tk.Frame(parent, bg=Theme.PREVIEW)
        self.pv_meta.pack(fill="x", pady=(8, 0))

        self.pv_text = tk.Text(parent, height=2, wrap="word", bd=0,
                               relief="flat", bg=Theme.PREVIEW,
                               fg=Theme.TEXT, font=_font(9), padx=0, pady=0,
                               highlightthickness=0, cursor="arrow")
        self.pv_text.pack(fill="x", pady=(8, 0))
        self.pv_text.tag_configure("hl", background=Theme.HL_BG,
                                   foreground=Theme.HL_FG)
        self.pv_text.configure(state="disabled")

    def _build_hero(self, parent):
        self.hero_panel = tk.Frame(parent, bg=Theme.BG)
        self.hero_inner = tk.Frame(self.hero_panel, bg=Theme.BG)
        self.hero_inner.place(relx=0.5, rely=0.5, anchor="center", width=520)

        # 32px 标题在设计稿里行高 1.15（37px），固定住槽高，下面的副标题才不掉位
        hero_slot = tk.Frame(self.hero_inner, bg=Theme.BG, height=37)
        hero_slot.pack(fill="x")
        hero_slot.pack_propagate(False)
        self.hero_title = TitleLabel(
            hero_slot, u"搜索你的本地文件", Theme.TEXT, Theme.BG, 32)
        self.hero_title.pack(expand=True)
        self.hero_sub = tk.Label(
            self.hero_inner,
            text=u"文件名、文件夹名、正文，一次搜完。只在本机，不联网。",
            bg=Theme.BG, fg=Theme.MUTED, font=_font(10))
        self.hero_sub.pack(pady=(10, 0))

        self._build_searchbar(self.hero_inner, 50, "hero_entry",
                              keycap=True, placeholder=True, pady=(24, 0),
                              placeholder_text=self.PLACEHOLDER_HERO)
        self.hero_entry.bind("<Return>", lambda event: self._submit_hero())
        self.hero_entry.bind("<Down>", self._jump_to_results)
        self.hero_entry.bind(
            "<KeyRelease>", lambda event: self._sync_clear_button())

        self.hero_recent = tk.Frame(self.hero_inner, bg=Theme.BG)
        self.hero_recent.pack(pady=(16, 0))
        self.recent_chips = []

        self.hero_examples = tk.Frame(self.hero_inner, bg=Theme.BG)
        self.hero_examples.pack(pady=(14, 0))
        tk.Label(self.hero_examples, text=u"试试", bg=Theme.BG,
                 fg=Theme.MUTED, font=_font(8.25)).pack(side="left")
        for word in (u"合同", u"预算", u"报销"):
            link = tk.Label(self.hero_examples, text=word, bg=Theme.BG,
                            fg=Theme.ACCENT, font=_font(8.25), cursor="hand2",
                            padx=5, pady=3)
            link.pack(side="left", padx=(3, 0))
            link.bind("<Button-1>",
                      lambda event, value=word: self._use_recent(value))

        self.hero_status = tk.Label(self.hero_inner, text="", bg=Theme.BG,
                                    fg=Theme.MUTED, font=_font(8.25))
        self.hero_status.pack(pady=(26, 0))

    # ------------------------------------------------------------ 系统外观页
    def _build_theme_page(self):
        page = tk.Frame(self.page_host, bg=Theme.BG)

        def trailing(holder):
            if system_theme_available():
                RoundButton(holder, u"系统颜色设置", self.open_color_settings,
                            kind="secondary", height=34, font_size=8.625,
                            padx=14, icon="sliders", under=Theme.BG).pack(
                                side="right", pady=(2, 0))

        self._page_header(page, "theme", trailing)

        if not system_theme_available():
            card = RoundPanel(page, border=Theme.BORDER, auto_height=True)
            card.pack(fill="x")
            row = tk.Frame(card.inner, bg=Theme.CARD)
            row.pack(fill="x", pady=10)
            icon = tk.Canvas(row, width=22, height=22, bg=Theme.CARD,
                             highlightthickness=0, bd=0)
            icon.pack(side="left", padx=(2, 12))
            _draw_named_icon(icon, "display", 0, 0, 22, Theme.FAINT, 1.5,
                             bg=Theme.CARD)
            self.theme_hint = tk.Label(
                row, text=u"这台机器的外观由系统自己决定，没有全局深浅色开关",
                bg=Theme.CARD, fg=Theme.MUTED, font=_font(9), anchor="w")
            self.theme_hint.pack(side="left")
            return page

        body = tk.Frame(page, bg=Theme.BG)
        body.pack(fill="both", expand=True)
        column = tk.Frame(body, bg=Theme.BG)
        column.place(x=0, y=0, width=820, relheight=1)
        wrap = tk.Frame(column, bg=Theme.BG)
        wrap.place(x=0, rely=0.5, anchor="w", width=820)

        card = RoundPanel(wrap, border=Theme.BORDER, pad=22,
                          auto_height=True)
        card.pack(fill="x")
        inner = card.inner
        inner.columnconfigure(0, weight=1)
        inner.columnconfigure(1, weight=0, minsize=380)

        copy = tk.Frame(inner, bg=Theme.CARD)
        copy.grid(row=0, column=0, sticky="nsew", padx=(0, 28))
        copy_body = tk.Frame(copy, bg=Theme.CARD)
        copy_body.place(relx=0, rely=0.5, anchor="w")
        tk.Label(copy_body, text=u"系统深浅色", bg=Theme.CARD, fg=Theme.TEXT,
                 font=_font(10.5, "bold"), anchor="w").pack(fill="x")
        tk.Label(copy_body,
                 text=u"只切换 Windows 的全局外观。\n"
                      u"YaoKit 窗口的明暗在左下角切换。",
                 bg=Theme.CARD, fg=Theme.MUTED, font=_font(9), justify="left",
                 anchor="w").pack(fill="x", pady=(7, 0))

        self.seg_system = Segmented(
            copy_body, (("light", u"浅色"), ("dark", u"深色")),
            "dark" if system_theme_is_dark() else "light",
            self.pick_system_mode, height=32, font_size=8.625, padx=14,
            under=Theme.CARD)
        self.seg_system.pack(anchor="w", pady=(18, 0))
        self.theme_state = tk.Label(copy_body, text="", bg=Theme.CARD,
                                    fg=Theme.MUTED, font=_font(8.25), anchor="w")
        self.theme_state.pack(fill="x", pady=(10, 0))

        right = tk.Frame(inner, bg=Theme.CARD)
        right.grid(row=0, column=1, sticky="nsew")
        self.mini = RoundPanel(right, radius=12, fill="#F3F1EB",
                               under=Theme.CARD, pad=1, pad_x=1,
                               border=Theme.BORDER, shadow=False,
                               width=380, height=250)
        self.mini.pack()
        self.mini.pack_propagate(False)
        self.mini_canvas = tk.Canvas(self.mini.inner, bg="#F3F1EB",
                                     highlightthickness=0, bd=0)
        self.mini_canvas.pack(fill="both", expand=True)

        foot = tk.Label(wrap, text="", bg=Theme.BG, fg=Theme.MUTED,
                        font=_font(8), anchor="w")
        foot.pack(fill="x", pady=(8, 0))
        self.theme_foot = foot

        self._refresh_theme_page()
        return page

    def _theme_mini_colors(self, dark):
        if dark:
            return {"bg": "#171614", "card": "#211F1B", "line": "#35322B",
                    "selected": "#333C54", "text": "#F4F1EA"}
        return {"bg": "#F3F1EB", "card": "#FFFFFF", "line": "#E3DFD5",
                "selected": "#E7EBF7", "text": "#1B1A17"}

    def _draw_theme_mini(self, dark):
        canvas = getattr(self, "mini_canvas", None)
        if canvas is None:
            return
        colors = self._theme_mini_colors(dark)
        bg, card = colors["bg"], colors["card"]
        line, selected = colors["line"], colors["selected"]
        text = colors["text"]
        if self.mini is not None:
            self.mini.set_fill(bg)
        canvas.configure(bg=bg)
        canvas.delete("all")
        width, height = 378, 248
        canvas.create_rectangle(0, 0, width, 26, fill=bg, outline="")
        canvas.create_rectangle(0, 26, width, 27, fill=line, outline="")
        canvas.create_rectangle(10, 9, 21, 20, fill=Theme.ACCENT, outline="")
        canvas.create_text(27, 14, text=u"Windows", anchor="w",
                           font=_font(6), fill=text)
        canvas.create_rectangle(64, 27, 65, height, fill=line, outline="")
        for index in range(4):
            top = 38 + index * 12
            bar_w = 46 if index < 3 else 33
            canvas.create_rectangle(
                8, top, 8 + bar_w, top + 6, outline="",
                fill=selected if index == 0 else line)
        canvas.create_rectangle(65, 27, width, height, fill=card, outline="")
        canvas.create_rectangle(75, 37, width - 18, 53, fill=bg, outline=line)
        for index in range(3):
            top = 61 + index * 27
            row_w = width - 18 - (54 if index == 2 else 0)
            canvas.create_rectangle(
                75, top, row_w, top + 22, outline="",
                fill=selected if index == 0 else bg)

    def _refresh_theme_page(self):
        if not getattr(self, "seg_system", None):
            return
        dark = system_theme_is_dark()
        self.seg_system.set_value("dark" if dark else "light")
        if self.theme_state is not None:
            self.theme_state.configure(
                text=u"当前：%s" % (u"深色" if dark else u"浅色"))
        if getattr(self, "theme_foot", None) is not None:
            asset, label = _platform_asset()
            self.theme_foot.configure(
                text=u"当前系统：%s" % (label or u"未知"))
        self._draw_theme_mini(dark)

    def pick_system_mode(self, mode):
        """点了分段开关，就把系统切到那一种明暗。"""
        if self.busy:
            self.update_status(u"正在索引中，完成后再切换系统外观")
            return
        if not system_theme_available():
            self.update_status(u"当前系统没有全局深浅色")
            return
        target_dark = (mode == "dark")
        if system_theme_is_dark() == target_dark:
            return
        if getattr(self, "seg_system", None) is not None:
            self.seg_system.set_value(mode)
        if not set_system_theme(target_dark):
            self.update_status(u"切换失败：可能是权限被限制")
            self._refresh_theme_page()
            return
        done = u"系统已切到%s模式" % (u"深色" if target_dark else u"浅色")
        self.update_status(u"正在切换系统外观…")
        self.root.after(10, lambda: self._apply_theme(mode=mode, note=done))

    def toggle_system_theme(self):
        """旧入口，留给验证脚本与命令行：在深浅之间翻一下。"""
        self.pick_system_mode("light" if system_theme_is_dark() else "dark")

    def open_color_settings(self):
        try:
            if IS_WINDOWS:
                os.startfile("ms-settings:colors")
            elif IS_MACOS:
                subprocess.Popen(["open",
                                  "x-apple.systempreferences:com.apple"
                                  ".Appearance-Settings.extension"])
            else:
                return
        except Exception:
            self.update_status(u"打不开系统设置，请手动在设置里找“外观”")

    # ------------------------------------------------------------ 设置页
    def _build_settings_page(self):
        page = tk.Frame(self.page_host, bg=Theme.BG)
        self._page_header(page, "settings")

        body = tk.Frame(page, bg=Theme.BG)
        body.pack(fill="both", expand=True)
        column = tk.Frame(body, bg=Theme.BG)
        column.place(x=0, y=0, width=820, relheight=1)

        db_card = RoundPanel(column, border=Theme.BORDER, pad=20,
                             auto_height=True)
        db_card.pack(fill="x")

        db_head = tk.Frame(db_card.inner, bg=Theme.CARD)
        db_head.pack(fill="x")
        db_title = tk.Label(db_head, text=u"索引库", bg=Theme.CARD,
                            fg=Theme.TEXT,
                            font=_font(10, "bold"),
                            anchor="w")
        db_title.pack(side="left")
        _inline_hint(db_head, u"索引库是本机的一个数据库文件，记录哪些文件夹建过"
                               u"索引、每篇文档的位置和正文片段。它不会复制或移动原文件，"
                               u"删掉它只会让检索结果变空。", bg=Theme.CARD,
                     size=14, padx=3)
        self.db_label = tk.Label(db_head, text="", bg=Theme.CARD,
                                 fg=Theme.MUTED, font=_font(8), anchor="e")
        self.db_label.pack(side="right")

        path_row = RoundPanel(db_card.inner, radius=9, fill=Theme.PREVIEW,
                              under=Theme.CARD, pad=9, pad_x=10,
                              auto_height=True, shadow=False)
        path_row.pack(fill="x", pady=(12, 0))
        path_icon = tk.Canvas(path_row.inner, width=14, height=14,
                              bg=Theme.PREVIEW, highlightthickness=0, bd=0)
        path_icon.pack(side="left")
        _draw_named_icon(path_icon, "folder", 0, 0, 14, Theme.MUTED, 1.6,
                         bg=Theme.PREVIEW)
        self.db_path_label = tk.Label(
            path_row.inner,
            text=_elide_middle(str(DATA_DIR / "index.db"), 70),
            bg=Theme.PREVIEW, fg=Theme.TEXT,
            font=("Consolas", -11), anchor="w")
        self.db_path_label.pack(side="left", fill="x", expand=True,
                                padx=(8, 10))
        Tooltip(self.db_path_label, u"上面这一行就是索引库文件的位置，"
                                    u"整个索引就只有这一个文件。", delay=500)
        RoundButton(path_row.inner, u"复制路径", self.copy_index_path,
                    kind="ghost", height=26, font_size=8.25, padx=10,
                    under=Theme.PREVIEW).pack(side="right")

        tk.Label(db_card.inner,
                 text=u"索引只记录文件位置和正文片段，不会复制或移动原文件。",
                 bg=Theme.CARD, fg=Theme.MUTED, font=_font(8.625),
                 anchor="w").pack(fill="x", pady=(10, 0))

        buttons = tk.Frame(db_card.inner, bg=Theme.CARD)
        buttons.pack(fill="x", pady=(14, 0))
        RoundButton(buttons, u"打开所在文件夹", self.open_data_dir, height=34,
                    font_size=8.625, under=Theme.CARD).pack(side="left")
        RoundButton(buttons, u"清空索引", self.clear_index, kind="danger",
                    height=34, font_size=8.625, under=Theme.CARD).pack(
                        side="left", padx=(8, 0))

        about = RoundPanel(column, border=Theme.BORDER, pad=20,
                           auto_height=True)
        about.pack(fill="x", pady=(16, 0))

        about_head = tk.Frame(about.inner, bg=Theme.CARD)
        about_head.pack(fill="x")
        tk.Label(about_head, text=u"关于", bg=Theme.CARD, fg=Theme.TEXT,
                 font=_font(10, "bold"),
                 anchor="w").pack(side="left")
        tk.Label(about_head, text=u"v%s" % APP_VERSION, bg=Theme.CARD,
                 fg=Theme.MUTED, font=_font(8), anchor="e").pack(side="right")

        grid = tk.Frame(about.inner, bg=Theme.CARD)
        grid.pack(fill="x", pady=(14, 0))
        grid.columnconfigure(0, weight=1, uniform="about")
        grid.columnconfigure(1, weight=1, uniform="about")
        items = (
            (u"运行方式", u"纯本地，不联网"),
            (u"支持格式", u"Word、Excel、PPT、PDF、WPS、纯文本"),
            (u"数据位置", u"只保存在这台电脑"),
            (u"版本", u"%s %s" % (APP_NAME, APP_VERSION)),
        )
        for index, (key, value) in enumerate(items):
            cell = tk.Frame(grid, bg=Theme.CARD)
            cell.grid(row=index // 2, column=index % 2, sticky="w",
                      padx=(0, 24),
                      pady=(0, 12) if index < 2 else 0)
            tk.Label(cell, text=key, bg=Theme.CARD, fg=Theme.MUTED,
                     font=_font(8), anchor="w").pack(fill="x")
            tk.Label(cell, text=value, bg=Theme.CARD, fg=Theme.TEXT,
                     font=_font(9), anchor="w").pack(fill="x", pady=(2, 0))

        self._build_platform_footer(column)
        return page

    def _build_platform_footer(self, page):
        """关于卡片下面一行小字：这版跑在哪个系统上。

        用页面底色（Theme.BG），不是卡片白——贴在卡片外面，底色用错了就是灰底上
        一块白方块，一眼就看出是贴上去的。
        """
        asset, label = _platform_asset()
        if not asset:
            return
        # 居中而不是左贴：这行是"落款"，左对齐会跟上面的卡片边缘形成一条硬边，
        # 居中更像一页的结尾
        foot = tk.Frame(page, bg=Theme.BG)
        foot.pack(pady=(18, 0))
        # 4 块窗格用设计稿的 windows11.svg 栅格化结果，不再自己拼方块
        mark = tk.Canvas(foot, width=12, height=12, bg=Theme.BG,
                         highlightthickness=0, bd=0)
        mark.pack(side="left")
        photo = _asset_icon("windows11", 12, Theme.MUTED, Theme.BG,
                            tint=False)
        if photo is not None:
            mark.create_image(0, 0, image=photo, anchor="nw")
            mark.image = photo
        tk.Label(foot, text=u"%s · %s %s" % (label, APP_NAME, APP_VERSION),
                 bg=Theme.BG, fg=Theme.MUTED, bd=0, highlightthickness=0,
                 font=_font(8)).pack(side="left", padx=(6, 0))

    def _refresh_settings(self):
        data = self.store.stats()
        if self.db_label is not None:
            self.db_label.configure(text=u"%d 篇文档 · %s"
                                         % (data["documents"],
                                            _human_size(data["db_bytes"])))

    def open_data_dir(self):
        if not DATA_DIR.is_dir():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not open_path(str(DATA_DIR)):
            self.update_status(u"打不开索引目录：%s" % DATA_DIR)

    def copy_index_path(self):
        """复制索引库文件的完整路径，方便贴到资源管理器或备份脚本里。"""
        self.root.clipboard_clear()
        self.root.clipboard_append(str(DATA_DIR / "index.db"))
        self.update_status(u"已复制索引库路径")

    def clear_index(self):
        from tkinter import messagebox
        if not messagebox.askyesno(
                u"清空索引",
                u"清空索引库里的全部记录？\n\n文件夹里的原文件不会被删除，"
                u"只是需要重新添加并建立索引。"):
            return
        removed = self.store.clear_all()
        self.refresh_folders()
        self._reset_results()
        self._show_empty(self.EMPTY_TEXT)
        self._refresh_settings()
        self.update_status(u"已清空索引，移除 %d 篇文档" % removed)

    # ------------------------------------------------------------ 列表绘制
    RESULT_ROW_H = 54
    FOLDER_ROW_H = 47

    def _round_rect(self, canvas, x1, y1, x2, y2, radius, fill,
                    outline="", width=1, under=None):
        """圆角矩形统一贴预渲染的圆角图。

        以前用 smooth 多边形凑圆角，8 个控制点被样条一拉，小尺寸下会鼓成
        鸡蛋形，描边也跟着发虚——标签、键帽、图块都中的是这一枪。
        """
        w = max(1, int(round(x2 - x1)))
        h = max(1, int(round(y2 - y1)))
        if under is None:
            under = _under_of(canvas, Theme.BG)
        photo = _rounded_photo(w, h, max(0, int(round(radius))), fill, under,
                               border=outline or None, border_w=width)
        if photo is None:
            return canvas.create_rectangle(x1, y1, x2, y2, fill=fill,
                                           outline=outline, width=width)
        image = canvas.create_image(int(round(x1)), int(round(y1)),
                                    image=photo, anchor="nw")
        keep = getattr(canvas, "_keep", None)
        if isinstance(keep, list):
            keep.append(photo)
        else:
            setattr(canvas, "_asset_keep", photo)
        return image

    def _pill(self, canvas, x1, y1, x2, y2, fill, border=None, under=None):
        """胶囊底：直接贴一张按尺寸预渲染的圆角图。

        以前用两个半圆 + 一个矩形拼，拼接处的 1px 描边会被抗锯齿咬出缺口，
        小徽章上看就是一圈断断续续的虚线。
        """
        w = max(1, int(round(x2 - x1)))
        h = max(1, int(round(y2 - y1)))
        if under is None:
            under = _under_of(canvas, Theme.CARD)
        photo = _rounded_photo(w, h, h // 2, fill, under, border=border)
        if photo is None:
            return
        item = canvas.create_image(int(round(x1)), int(round(y1)),
                                   image=photo, anchor="nw")
        keep = getattr(canvas, "_keep", None)
        if isinstance(keep, list):
            keep.append(photo)
        else:
            setattr(canvas, "_asset_keep", photo)
        return item

    def _elide_to_width(self, text, font, max_width):
        text = text or ""
        if max_width <= 0:
            return ""
        if font.measure(text) <= max_width:
            return text
        ellipsis = u"\u2026"
        ell_w = font.measure(ellipsis)
        if max_width <= ell_w:
            return ellipsis
        low, high, best = 0, len(text), ""
        while low <= high:
            mid = (low + high) // 2
            candidate = text[:mid]
            if font.measure(candidate) + ell_w <= max_width:
                best = candidate
                low = mid + 1
            else:
                high = mid - 1
        return best + ellipsis

    def _where_label(self, path):
        try:
            parts = [part for part in path.parent.parts
                     if part not in ("/", "\\", "")]
        except Exception:
            parts = []
        if not parts:
            return str(path.parent)
        if len(parts) >= 2:
            return parts[-2] + u" / " + parts[-1]
        return parts[-1]

    def _type_label(self, path):
        ext = path.suffix.lower().lstrip(".")
        known = {"md": "MD", "markdown": "MD", "txt": "TXT", "pdf": "PDF",
                 "doc": "DOC", "docx": "DOC", "xls": "XLS", "xlsx": "XLS",
                 "ppt": "PPT", "pptx": "PPT", "wps": "WPS", "et": "ET",
                 "dps": "DPS", "csv": "CSV", "json": "JSON"}
        return known.get(ext, (ext[:3] or "FILE").upper())

    def _type_name(self, path):
        ext = path.suffix.lower().lstrip(".")
        names = {"md": u"Markdown", "markdown": u"Markdown",
                 "txt": u"纯文本", "pdf": u"PDF", "doc": u"Word",
                 "docx": u"Word", "xls": u"Excel", "xlsx": u"Excel",
                 "ppt": u"PowerPoint", "pptx": u"PowerPoint",
                 "wps": u"WPS 文字", "csv": u"CSV", "json": u"JSON"}
        return names.get(ext, (ext.upper() or u"文件"))

    def _render_folders(self):
        canvas = getattr(self, "folder_canvas", None)
        if canvas is None:
            return
        import tkinter.font as tkfont
        canvas.delete("all")
        width = max(80, canvas.winfo_width())
        if not self.folders:
            canvas.create_text(width / 2.0, 34,
                               text=u"还没有索引文件夹\n点右上角 + 添加",
                               fill=Theme.FAINT, font=_font(9),
                               anchor="n", justify="center")
            canvas.configure(scrollregion=(0, 0, width, 90))
            return
        name_font = tkfont.Font(font=_font(9, "bold"))
        path_font = tkfont.Font(font=_font(8))
        badge_font = tkfont.Font(font=_font(8))
        for index, folder in enumerate(self.folders):
            y = index * self.FOLDER_ROW_H
            row_h = self.FOLDER_ROW_H - 3
            selected = (index == self.folder_index)
            hover = (index == self.folder_hover)
            row_fill = Theme.CARD
            if selected or hover:
                fill = Theme.SELECT if selected else Theme.NAV_HOVER
                row_fill = fill
                self._round_rect(canvas, 0, y, width, y + row_h, 10, fill)
                if selected:
                    self._round_rect(canvas, 2, y + 6, 4, y + row_h - 6, 1,
                                     Theme.ACCENT, under=row_fill)
            icon_x, icon_y = 8, y + 7
            self._round_rect(canvas, icon_x, icon_y, icon_x + 28,
                             icon_y + 28, 8, Theme.FOLDER_SOFT,
                             under=row_fill)
            _draw_named_icon(canvas, "folder", icon_x + 6.5, icon_y + 6.5, 15,
                             Theme.FOLDER_COLOR, 1.6,
                             bg=Theme.FOLDER_SOFT)
            path = Path(folder["path"])
            name = self._elide_to_width(path.name or folder["path"], name_font,
                                        width - 46 - 44)
            canvas.create_text(46, y + 6, text=name, fill=Theme.TEXT,
                               font=name_font, anchor="nw")
            where = self._elide_to_width(str(path), path_font, width - 46 - 40)
            canvas.create_text(46, y + 23, text=where, fill=Theme.MUTED,
                               font=path_font, anchor="nw")
            count = u"%d" % folder["count"]
            badge_w = max(22, badge_font.measure(count) + 12)
            bx2 = width - 6
            bx1 = bx2 - badge_w
            self._pill(canvas, bx1, y + 10, bx2, y + 28, Theme.PREVIEW,
                       border=Theme.BORDER, under=row_fill)
            canvas.create_text((bx1 + bx2) / 2.0, y + 19, text=count,
                               fill=Theme.MUTED, font=badge_font)
        total = len(self.folders) * self.FOLDER_ROW_H
        canvas.configure(scrollregion=(0, 0, width, total))

    def _set_folder_hover(self, index):
        if index == self.folder_hover:
            return
        self.folder_hover = index
        self._render_folders()

    def _on_folder_motion(self, event):
        index = int(self.folder_canvas.canvasy(event.y) // self.FOLDER_ROW_H)
        if 0 <= index < len(self.folders):
            self._set_folder_hover(index)
        else:
            self._set_folder_hover(None)

    def _on_folder_click(self, event):
        index = int(self.folder_canvas.canvasy(event.y) // self.FOLDER_ROW_H)
        if not (0 <= index < len(self.folders)):
            return
        self.folder_index = index
        self._render_folders()
        folder = self.folders[index]
        self.update_status(u"已选中：%s（%d 篇），双击或按 F5 重建索引"
                           % (_elide_middle(folder["path"], 34),
                              folder["count"]))

    def _open_selected_folder(self):
        folder = self._selected_folder()
        if folder:
            open_path(folder["path"])

    def _reveal_selected_folder(self):
        folder = self._selected_folder()
        if folder:
            reveal_path(folder["path"])

    def _close_popup(self):
        popup = getattr(self, "_popup", None)
        bind_id = getattr(self, "_popup_bind", None)
        if bind_id:
            try:
                self.root.unbind("<Button-1>", bind_id)
            except Exception:
                pass
            self._popup_bind = None
            self._popup_armed = False
        if popup is not None:
            try:
                popup.destroy()
            except Exception:
                pass
            self._popup = None

    def _show_folder_menu(self):
        """“…” 弹出的小菜单。

        直接画在文件夹卡内部：菜单不会超出这张白卡，四个圆角按卡片底色
        混合就是干净的，不用跟窗口管理器抢透明色或窗口区域。
        """
        self._close_popup()
        # 先把布局走完再量按钮位置：刚切页时 winfo_rooty 还是上一轮的旧值
        self.root.update_idletasks()
        entries = [
            (u"打开文件夹", self._open_selected_folder, False),
            (u"在资源管理器中显示", self._reveal_selected_folder, False),
            None,
            (u"移除索引", self.remove_selected, True),
        ]
        width = 188
        row_h = 34
        pad = 6
        height = pad * 2 + sum(row_h if item else 9 for item in entries)

        # 菜单本来就不会超出这张白卡，直接画在卡片内部：四个圆角按卡片
        # 底色混合就是干净的，不用再跟窗口管理器抢透明/区域。
        host = self.folder_card.inner
        canvas = tk.Canvas(host, width=width, height=height, bg=Theme.CARD,
                           highlightthickness=0, bd=0)
        photo = _rounded_photo(width, height, 10, Theme.CARD, Theme.CARD,
                               border=Theme.BORDER)
        if photo is not None:
            canvas.create_image(0, 0, image=photo, anchor="nw")
            canvas.image = photo

        y = pad
        for entry in entries:
            if entry is None:
                canvas.create_line(10, y + 4, width - 10, y + 4,
                                   fill=Theme.BORDER)
                y += 9
                continue
            label, action, danger = entry
            tag = "row%s" % y
            bg_tag = tag + "bg"
            canvas.create_rectangle(5, y + 1, width - 5, y + row_h - 1,
                                    fill=Theme.CARD, outline="",
                                    tags=(tag, bg_tag))
            canvas.create_text(16, y + row_h / 2.0, text=label, anchor="w",
                               fill=Theme.DANGER if danger else Theme.TEXT,
                               font=_font(9), tags=(tag,))

            def on_enter(event, rect=bg_tag):
                canvas.itemconfigure(rect, fill=Theme.PREVIEW)

            def on_leave(event, rect=bg_tag):
                canvas.itemconfigure(rect, fill=Theme.CARD)

            def on_click(event, callback=action):
                self._close_popup()
                callback()

            canvas.tag_bind(tag, "<Enter>", on_enter)
            canvas.tag_bind(tag, "<Leave>", on_leave)
            canvas.tag_bind(tag, "<Button-1>", on_click)
            y += row_h

        x = (self.btn_remove.winfo_rootx() - host.winfo_rootx()
             + self.btn_remove.winfo_width() - width)
        y = (self.btn_remove.winfo_rooty() - host.winfo_rooty()
             - height - 6)
        if y < 0:
            y = (self.btn_remove.winfo_rooty() - host.winfo_rooty()
                 + self.btn_remove.winfo_height() + 6)
        canvas.place(x=min(max(0, x), max(0, host.winfo_width() - width)),
                     y=y)
        self._popup = canvas
        self._popup_armed = False
        self.root.after(80, self._arm_popup_close)
        self._popup_bind = self.root.bind("<Button-1>",
                                          self._maybe_close_popup, add="+")

    def _arm_popup_close(self):
        if getattr(self, "_popup", None) is not None:
            self._popup_armed = True

    def _maybe_close_popup(self, event=None):
        menu = getattr(self, "_popup", None)
        if menu is None or not getattr(self, "_popup_armed", False):
            return
        try:
            under = self.root.winfo_containing(event.x_root, event.y_root)
        except Exception:
            under = None
        if under is not menu:
            self._close_popup()

    def _render_results(self):
        canvas = getattr(self, "result_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        self._row_keep = []
        width = max(120, canvas.winfo_width())
        if not self.visible_results:
            hint = getattr(self, "_empty_hint", None)
            if hint and getattr(self, "search_state", "") == "results":
                canvas.create_text(
                    width / 2.0, 34,
                    text=u"%s\n换个关键词，或把所在文件夹加进索引" % hint,
                    fill=Theme.FAINT, font=_font(9), anchor="n",
                    justify="center")
                canvas.configure(scrollregion=(0, 0, width, 90))
            else:
                canvas.configure(scrollregion=(0, 0, width, 1))
            return
        import tkinter.font as tkfont
        name_font = tkfont.Font(font=_font(10, "bold"))
        meta_font = tkfont.Font(font=_font(8))
        snip_font = tkfont.Font(font=_font(8.625))
        for index, item in enumerate(self.visible_results):
            self._draw_result_row(canvas, index, item,
                                  index * self.RESULT_ROW_H, width,
                                  name_font, meta_font, snip_font)
        total = len(self.visible_results) * self.RESULT_ROW_H
        canvas.configure(scrollregion=(0, 0, width, total))

    def _draw_result_row(self, canvas, index, item, y, width,
                         name_font, meta_font, snip_font):
        row_h = self.RESULT_ROW_H - 2
        selected = (index == self.sel_index)
        hover = (index == self.hover_index)
        row_fill = Theme.CARD
        if selected or hover:
            fill = Theme.SELECT if selected else Theme.NAV_HOVER
            row_fill = fill
            self._round_rect(canvas, 2, y, width - 2, y + row_h, 10, fill)
            if selected:
                self._round_rect(canvas, 2, y + 6, 4, y + row_h - 6, 1,
                                 Theme.ACCENT, under=row_fill)

        path = Path(item["path"])
        is_dir = bool(item.get("is_dir"))
        if is_dir:
            bg, fg = Theme.FOLDER_SOFT, Theme.FOLDER_COLOR
        elif path.suffix.lower() in (".md", ".markdown"):
            bg, fg = Theme.MD_SOFT, Theme.MD_COLOR
        else:
            bg, fg = Theme.TXT_SOFT, Theme.TXT_COLOR
        icon_y = y + (row_h - 30) // 2
        self._round_rect(canvas, 10, icon_y, 40, icon_y + 30, 8, bg,
                         under=row_fill)
        if is_dir:
            _draw_named_icon(canvas, "folder", 17, icon_y + 7, 16, fg, 1.6,
                             bg=bg)
        else:
            canvas.create_text(25, icon_y + 15, text=self._type_label(path),
                               fill=fg, font=_font(7, "bold"), anchor="center")

        text_x = 52
        right = width - 10
        where = self._where_label(path)
        where_text = self._elide_to_width(where, meta_font, 150)
        where_w = meta_font.measure(where_text)
        name_max = max(40, right - text_x - where_w - 14)
        canvas.create_text(text_x, y + 9,
                           text=self._elide_to_width(path.name or str(path),
                                                     name_font, name_max),
                           fill=Theme.TEXT, font=name_font, anchor="nw")
        canvas.create_text(right, y + 10, text=where_text, fill=Theme.MUTED,
                           font=meta_font, anchor="ne")
        self._draw_snippet(canvas, text_x, y + 31, item.get("snippet") or "",
                           right - text_x, snip_font)

    def _draw_snippet(self, canvas, x, y, text, max_width, font):
        if not text:
            return
        cursor = x
        limit = x + max_width
        for segment in re.split(r"(\[\[.*?\]\])", text):
            if not segment:
                continue
            highlight = segment.startswith("[[") and segment.endswith("]]")
            word = segment[2:-2] if highlight else segment
            word = " ".join(word.split())
            if not word:
                continue
            remaining = limit - cursor
            if remaining <= 6:
                break
            if font.measure(word) > remaining:
                canvas.create_text(cursor, y,
                                   text=self._elide_to_width(word, font,
                                                             remaining),
                                   fill=Theme.MUTED, font=font, anchor="nw")
                break
            word_w = font.measure(word)
            if highlight:
                line_h = font.metrics("linespace")
                canvas.create_rectangle(cursor - 1, y, cursor + word_w + 1,
                                        y + line_h, fill=Theme.HL_BG,
                                        outline="")
                canvas.create_text(cursor, y, text=word, fill=Theme.HL_FG,
                                   font=font, anchor="nw")
            else:
                canvas.create_text(cursor, y, text=word, fill=Theme.MUTED,
                                   font=font, anchor="nw")
            cursor += word_w

    def _set_result_hover(self, index):
        if index == self.hover_index:
            return
        self.hover_index = index
        self._render_results()

    def _on_result_motion(self, event):
        index = int(self.result_canvas.canvasy(event.y) // self.RESULT_ROW_H)
        if 0 <= index < len(self.visible_results):
            self._set_result_hover(index)
        else:
            self._set_result_hover(None)

    def _on_result_click(self, event):
        index = int(self.result_canvas.canvasy(event.y) // self.RESULT_ROW_H)
        if not (0 <= index < len(self.visible_results)):
            return
        self._select_result(index, focus=True)

    def _on_result_context(self, event):
        index = int(self.result_canvas.canvasy(event.y) // self.RESULT_ROW_H)
        if not (0 <= index < len(self.visible_results)):
            return
        self._select_result(index)
        is_dir = bool(self.visible_results[index].get("is_dir"))
        self.menu.entryconfigure(0,
                                 label=u"打开文件夹" if is_dir else u"打开文件")
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _on_result_wheel(self, event):
        steps = int(-event.delta / 120) * 3 or (-1 if event.delta > 0 else 1)
        self.result_canvas.yview_scroll(steps, "units")
        return "break"

    def _move_selection(self, delta):
        if not self.visible_results:
            return "break"
        current = self.sel_index if self.sel_index is not None else 0
        self._select_result(current + delta, focus=True)
        return "break"

    def _select_result(self, index, focus=False):
        if not self.visible_results:
            return
        index = max(0, min(len(self.visible_results) - 1, index))
        self.sel_index = index
        self._render_results()
        if focus:
            self.result_canvas.focus_set()
            self._scroll_to(index)
        self._update_preview(self.visible_results[index])

    def _scroll_to(self, index):
        try:
            total = max(1, len(self.visible_results) * self.RESULT_ROW_H)
            top = self.result_canvas.canvasy(0)
            height = self.result_canvas.winfo_height()
            y = index * self.RESULT_ROW_H
            if y < top:
                self.result_canvas.yview_moveto(y / float(total))
            elif y + self.RESULT_ROW_H > top + height:
                self.result_canvas.yview_moveto(
                    (y + self.RESULT_ROW_H - height) / float(total))
        except Exception:
            pass

    def _selected_item(self):
        if self.sel_index is None:
            return None
        try:
            return self.visible_results[self.sel_index]
        except (IndexError, TypeError):
            return None

    def _update_preview(self, item):
        import tkinter.font as tkfont
        path = Path(item["path"])
        self.pv_name.configure(text=path.name or str(path))
        meta_font = tkfont.Font(font=_font(8))
        self.pv_path.configure(
            text=self._elide_to_width(self._where_label(path), meta_font, 220))
        for child in self.pv_meta.winfo_children():
            child.destroy()
        chips = []
        if item.get("is_dir"):
            chips = [u"文件夹"]
        else:
            chips.append(self._type_name(path))
            try:
                chips.append(_human_size(os.path.getsize(str(path))))
            except OSError:
                pass
            try:
                chips.append(time.strftime("%Y-%m-%d",
                                           time.localtime(os.path.getmtime(
                                               str(path)))))
            except OSError:
                pass
        for text in chips:
            chip_w = meta_font.measure(text) + 14
            chip_h = 18
            chip = tk.Canvas(self.pv_meta, width=chip_w, height=chip_h,
                             bg=Theme.PREVIEW, highlightthickness=0, bd=0)
            self._pill(chip, 0, 0, chip_w, chip_h, Theme.CARD,
                       border=Theme.BORDER)
            chip.create_text(chip_w / 2.0, chip_h / 2.0, text=text,
                             fill=Theme.MUTED, font=meta_font)
            chip.pack(side="left", padx=(0, 6))

        self.pv_text.configure(state="normal")
        self.pv_text.delete("1.0", "end")
        if item.get("is_dir"):
            self.pv_text.insert("end", u"这是一个文件夹。")
            self.pv_text.insert("end", u"\n直接包含：%s" % _dir_summary(path))
        else:
            for segment in re.split(r"(\[\[.*?\]\])",
                                    item.get("snippet") or ""):
                if segment.startswith("[[") and segment.endswith("]]"):
                    self.pv_text.insert("end", segment[2:-2], "hl")
                else:
                    self.pv_text.insert("end", segment)
        self.pv_text.configure(state="disabled")
        for button in (self.pv_open_btn, self.pv_copy_btn):
            button.set_enabled(True)

    def _fade_in_window(self):
        """窗口整体从透明淡到不透明，约 160ms。

        Tk 的顶层窗口支持 -alpha；只在支持的时候做，不支持的平台上直接跳过，
        不能让一次装饰性动效把启动搞挂。
        """
        if IS_MACOS:
            return
        try:
            self.root.attributes("-alpha", 0.0)
        except Exception:
            return
        steps = 10

        def step(index):
            try:
                self.root.attributes("-alpha", min(1.0, index / float(steps)))
            except Exception:
                return
            if index < steps:
                self.root.after(16, lambda: step(index + 1))
            else:
                try:
                    self.root.attributes("-alpha", 1.0)
                except Exception:
                    pass
        step(1)

    def _show_switch_veil(self):
        """重建期间用一张静态快照盖住窗口。

        重建要跑满一秒，中间界面是半成品；盖住之后用户看到的只是一帧静止画面，
        换完再淡出，就不存在"一帧一帧地拼"的观感了。
        """
        self._veil = None
        photo = _capture_window_photo(self.root)
        if photo is None:
            return
        try:
            veil = tk.Toplevel(self.root)
            veil.overrideredirect(True)
            veil.attributes("-topmost", True)
            x = self.root.winfo_rootx()
            y = self.root.winfo_rooty()
            veil.geometry("%dx%d+%d+%d" % (self.root.winfo_width(),
                                           self.root.winfo_height(), x, y))
            canvas = tk.Canvas(veil, highlightthickness=0, bd=0)
            canvas.pack(fill="both", expand=True)
            canvas.create_image(0, 0, image=photo, anchor="nw")
            canvas.image = photo
            veil.attributes("-alpha", 1.0)
            veil.update_idletasks()
            self._veil = veil
        except Exception:
            self._veil = None

    def _fade_out_veil(self):
        veil = getattr(self, "_veil", None)
        if veil is None:
            return
        steps = 6

        def step(index):
            try:
                veil.attributes("-alpha", max(0.0, 1.0 - index / float(steps)))
            except Exception:
                pass
            if index < steps:
                self.root.after(18, lambda: step(index + 1))
            else:
                try:
                    veil.destroy()
                except Exception:
                    pass
                self._veil = None
        step(1)

    def visible_page(self):
        """当前真正显示在最上面的页签。三页是叠放的，用 z 序判断而不是 ismapped。"""
        try:
            children = self.pages["search"].master.winfo_children()
        except Exception:
            return self.page
        top = None
        for name, frame in self.pages.items():
            for index, child in enumerate(children):
                if child is frame and (top is None or index > top[0]):
                    top = (index, name)
        return top[1] if top else self.page

    def _fade_in_title(self, frame):
        """切页时标题与副标题从底色淡入。

        只改 fg，不动布局，所以不会抖也不会重排；8 帧约 170ms，
        足够看出来，又不至于让人等。
        """
        title = getattr(frame, "title_label", None)
        sub = getattr(frame, "subtitle_label", None)
        if title is None:
            return
        job = getattr(frame, "fade_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
            frame.fade_job = None
        steps = 8

        def step(index):
            frame.fade_job = None
            weight = index / float(steps)
            try:
                if title.winfo_exists():
                    title.configure(fg=Theme.TEXT if index >= steps
                                    else _mix(Theme.TEXT, Theme.BG, weight))
                if sub is not None and sub.winfo_exists():
                    sub.configure(fg=Theme.MUTED if index >= steps
                                  else _mix(Theme.MUTED, Theme.BG, weight))
            except Exception:
                return
            if index < steps:
                frame.fade_job = self.root.after(21, lambda: step(index + 1))

        step(1)

    def _build_menu(self):
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label=u"打开文件", command=self.open_selected)
        self.menu.add_command(label=u"在文件夹中显示", command=self.reveal_selected)
        self.menu.add_separator()
        self.menu.add_command(label=u"复制完整路径", command=self.copy_path)

    # ------------------------------------------------------------ 外观切换
    def _sync_theme_switches(self):
        if self.seg_mode is not None:
            self.seg_mode.set_value(Theme.MODE)

    def _switch_mode(self, mode):
        if mode == Theme.MODE:
            return
        # 等选中块滑完再重建界面：立刻重建的话，动画还没播完控件就被销毁了，
        # 看上去就跟没做动效一样
        self.update_status(u"正在切换外观…")
        self.root.after(95, lambda: self._apply_theme(mode=mode))

    def _switch_theme(self, mode):
        """旧名字，保留给验证脚本调用。"""
        self._apply_theme(mode=mode)

    def apply_window_icon(self, dark=None):
        """窗口图标跟着当前明暗换成对应的那一枚。

        本程序的明暗是独立记忆的，跟系统全局设置并不总是一致；标题栏与任务栏
        又都按窗口自己的明暗渲染，所以图标跟窗口走，而不是跟全局设置走。

        macOS 例外：Dock 图标取自 .app 包内的 icns，运行期换不掉，而且这个
        包里放的也是浅色那一枚，所以这里固定用浅色，免得干一份没有效果的事。
        """
        if IS_MACOS:
            dark = False
        elif dark is None:
            dark = (Theme.MODE == "dark")
        variant = "dark" if dark else "light"
        if getattr(self, "_icon_variant", None) == variant:
            return
        png_path, ico_path = _ensure_icon_files(variant)
        if IS_WINDOWS:
            if ico_path is None:
                return
            try:
                self.root.iconbitmap(default=str(ico_path))
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass
            _push_window_icon(self.root, ico_path)
        else:
            if png_path is None:
                return
            try:
                image = tk.PhotoImage(file=str(png_path))
                self.root.iconphoto(True, image)
                self._icon = image
            except Exception:
                return
        self._icon_variant = variant

    def _apply_theme(self, mode=None, style=None, note=None):
        """换明暗。分帧重建界面，别把事件循环堵死。

        整棵树重建（销毁 + 重新创建所有自绘控件）在本机要 300ms 上下，
        同步做完就是「点一下、窗口僵住、好了才能再点」。拆成四帧：
        点下立即重画控件本身，随后逐帧建侧栏、页、收尾，帧与帧之间
        Tk 会处理输入事件，手快点别的也不会丢。
        """
        if self.busy:
            self._sync_theme_switches()
            self.update_status(u"正在索引中，完成后再切换外观")
            return
        if not self._ready:
            # 上一轮还没换完：不另起一套，但把这次请求记下来，
            # 换完再补一刀，免得"点了深色又点浅色"最后停在深色、开关却显示浅色
            self._queued_mode = mode or Theme.MODE
            return
        self._pending_theme = (self._query(), self.page)
        self._pending_note = note
        Theme.apply("mac", mode or Theme.MODE)
        _save_setting("mode", Theme.MODE)
        self._stage = tk.Frame(self.root, bg=Theme.BG)
        self._host = self._stage
        self._ready = False
        self._rebuild_queue = [self._step_reset, self._step_shell,
                               self._step_page_search, self._step_page_theme,
                               self._step_page_settings, self._step_finish]
        self.root.after(1, self._rebuild_next)

    def _swap_in_ui(self):
        """把新界面铺在旧 stage 底下，让它在完全被遮挡的状态下拿到真实尺寸。"""
        stage = getattr(self, "_stage", None)
        if stage is None:
            return None
        old_stage = getattr(self, "_active_stage", None)
        stage.place(x=0, y=0, relwidth=1, relheight=1)
        stage.lower()
        if old_stage is not None:
            try:
                old_stage.lift()
            except Exception:
                pass
        self._stage = None
        self._host = stage
        return stage

    def _destroy_old_ui(self, keep_stage):
        """新 stage 全部画完后：同步改标题栏色 → 原子 lift() 翻面 → 销毁旧界面。"""
        self.root.configure(bg=Theme.BG)
        set_titlebar_dark(self.root, Theme.MODE == "dark", immediate=True)
        keep_stage.lift()
        self._active_stage = keep_stage
        for child in self.root.winfo_children():
            if child is not keep_stage:
                try:
                    child.destroy()
                except Exception:
                    pass
        self.apply_window_icon(dark=(Theme.MODE == "dark"))

    def _rebuild_next(self):
        queue = getattr(self, "_rebuild_queue", None)
        if not queue:
            return
        step = queue.pop(0)
        try:
            step()
            # 每步结束把布局算完，免得全部堆到换上去的那一瞬间
            self.root.update_idletasks()
        except tk.TclError:
            return
        if queue:
            try:
                self.root.after(1, self._rebuild_next)
            except tk.TclError:
                pass

    def _step_reset(self):
        _setup_style()
        self._reset_maps()

    def _step_shell(self):
        self._build_shell()

    def _step_page_search(self):
        self.pages["search"] = self._build_search_page()

    def _step_page_theme(self):
        self.pages["theme"] = self._build_theme_page()

    def _step_page_settings(self):
        self.pages["settings"] = self._build_settings_page()

    def _step_finish(self):
        keep_query, page = getattr(self, "_pending_theme", ("", "search"))
        self._stack_pages()
        self._finish_build()
        stage = self._swap_in_ui()
        self.show_page(page, focus=False)
        self.placeholder_active = True
        note = getattr(self, "_pending_note", None)
        if note:
            self._pending_note = None
            self.update_status(note)
        if keep_query:
            self.placeholder_active = False
            self.hero_entry.configure(fg=Theme.TEXT, insertwidth=2,
                                      insertbackground=Theme.TEXT)
            self.hero_entry.delete(0, "end")
            self.hero_entry.insert(0, keep_query)
            self.top_entry.delete(0, "end")
            self.top_entry.insert(0, keep_query)
            self._sync_clear_button()
            self.run_search()
        try:
            self.root.update_idletasks()
            active_page = self.pages.get(page)
            if active_page is not None:
                _flush_panels(active_page)
                self.root.update_idletasks()
        except Exception:
            pass
        if stage is not None:
            self._destroy_old_ui(stage)
        queued = getattr(self, "_queued_mode", None)
        if queued and queued != Theme.MODE:
            self._queued_mode = None
            self.root.after(1, lambda: self._apply_theme(mode=queued))

    # ------------------------------------------------------------ 输入框
    _NAV_KEYS = ("Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next",
                 "BackSpace", "Delete", "Tab", "Escape", "Shift_L", "Shift_R",
                 "Control_L", "Control_R", "Alt_L", "Alt_R", "Caps_Lock",
                 "Super_L", "Super_R", "Menu", "KP_Enter")

    def _on_focus_in(self, event=None, field=None):
        if field is not None:
            field.set_border(Theme.ACCENT)
            set_glow = getattr(field, "set_glow", None)
            if set_glow is not None:
                set_glow(True)
        self._sync_clear_button()

    def _on_focus_out(self, event=None, field=None):
        if field is not None:
            field.set_border(Theme.FIELD_BORDER)
            set_glow = getattr(field, "set_glow", None)
            if set_glow is not None:
                set_glow(False)
        if event is not None and event.widget is self.hero_entry:
            if not self.hero_entry.get().strip():
                self._restore_placeholder()
        self._sync_clear_button()

    def _on_key_press(self, event):
        if not self.placeholder_active:
            return
        if event.keysym in self._NAV_KEYS:
            return
        self._clear_placeholder()
        self._sync_clear_button()

    def _paint_clear_button(self, canvas, hover=False):
        canvas._hover = hover
        canvas.delete("all")
        if hover:
            disc = _rounded_photo(20, 20, 10, Theme.BTN_HOVER, Theme.FIELD)
            if disc is not None:
                canvas.create_image(1, 1, image=disc, anchor="nw")
                canvas.disc = disc
        photo = _asset_icon("x-glass", 12,
                            Theme.TEXT if hover else Theme.MUTED,
                            Theme.FIELD)
        if photo is not None:
            canvas.create_image(11, 11, image=photo, anchor="center")
            canvas.image = photo

    def _sync_clear_button(self):
        for clear, attr, is_placeholder in self.clear_buttons:
            entry = getattr(self, attr, None)
            if entry is None:
                continue
            has_value = bool(entry.get().strip())
            if is_placeholder and self.placeholder_active:
                has_value = False
            if has_value:
                self._paint_clear_button(clear, getattr(clear, "_hover", False))
            else:
                clear.delete("all")

    def _active_entry(self):
        if getattr(self, "search_state", "empty") == "results":
            return self.top_entry
        return self.hero_entry

    def _query(self):
        entry = self._active_entry()
        if entry is self.hero_entry and self.placeholder_active:
            return ""
        return entry.get().strip()

    def _clear_placeholder(self):
        if not self.placeholder_active:
            return
        self.placeholder_active = False
        self.hero_entry.delete(0, "end")
        self.hero_entry.configure(fg=Theme.TEXT, insertwidth=2,
                                  insertbackground=Theme.TEXT)

    def _restore_placeholder(self):
        self.placeholder_active = True
        self.hero_entry.delete(0, "end")
        self.hero_entry.insert(0, self.PLACEHOLDER_HERO)
        self.hero_entry.configure(fg=Theme.FAINT, insertwidth=1,
                                  insertbackground=Theme.FIELD)

    def _focus_entry(self):
        if self.page != "search":
            self.show_page("search", focus=False)
        entry = self._active_entry()
        entry.focus_set()
        if entry is self.top_entry and entry.get():
            entry.select_range(0, "end")
        return "break"

    def _submit_hero(self):
        query = self.hero_entry.get().strip()
        if self.placeholder_active or not query:
            return
        self.run_search()
        if self.search_state == "results":
            self.top_entry.focus_set()
            self.top_entry.icursor("end")

    def clear_search(self):
        self.placeholder_active = False
        self.hero_entry.delete(0, "end")
        self.top_entry.delete(0, "end")
        self._restore_placeholder()
        self._reset_results()
        self._enter_empty_state()
        self._show_empty(self.EMPTY_TEXT)
        self._sync_clear_button()
        self.hero_entry.focus_set()
        self.update_status(u"就绪")

    # ------------------------------------------------------------ 状态与列表
    def update_status(self, text):
        self._status_text = text
        try:
            self.status.configure(text=text)
        except Exception:
            pass

    def refresh_folders(self):
        self.folders = self.store.list_folders()
        if self.folders:
            if self.folder_index is None or self.folder_index >= len(self.folders):
                self.folder_index = 0
        else:
            self.folder_index = None
        data = self.store.stats()
        self.folder_count.configure(text=u"%d 个" % len(self.folders))
        values = (("docs", u"%d" % data["documents"]),
                  ("dirs", u"%d" % data["directories"]),
                  ("size", _human_size(data["db_bytes"])))
        for key, text in values:
            if key in self.metrics:
                self.metrics[key].configure(text=text)
        self.folder_size.configure(text=_human_size(data["db_bytes"]))
        self.hero_status.configure(text=u"已索引 %d 篇文档 · %d 个文件夹 · %s"
                                        % (data["documents"], data["directories"],
                                           _human_size(data["db_bytes"])))
        self._render_folders()
        if self.db_label is not None:
            self.db_label.configure(text=u"%d 篇文档 · %s"
                                         % (data["documents"],
                                            _human_size(data["db_bytes"])))

    def _selected_folder(self):
        if self.folder_index is None:
            return None
        try:
            return self.folders[self.folder_index]
        except (IndexError, TypeError):
            return None

    def _show_empty(self, text=None):
        """空态文案：默认给大字 + 说明 + 示例；无结果只换标题。"""
        text = self.EMPTY_TEXT if text is None else text
        default = (text == self.EMPTY_TEXT)
        self.hero_title.configure(
            text=text,
            fg=Theme.TEXT if default else Theme.MUTED,
            font=_font(24, None, FONT_ROLE_DISPLAY) if default
            else _font(12))
        self.hero_sub.configure(
            text=u"文件名、文件夹名、正文，一次搜完。只在本机，不联网。"
            if default else u"换个关键词，或先在左侧把所在文件夹加进索引")
        if default:
            if not self.hero_examples.winfo_manager():
                self.hero_examples.pack(pady=(14, 0), before=self.hero_status)
        else:
            self.hero_examples.pack_forget()
        self._render_recent(default)

    def _enter_empty_state(self, text=None):
        self.search_state = "empty"
        self.results_card.pack_forget()
        self.head_wrap.pack_forget()
        if not self.hero_panel.winfo_manager():
            self.hero_panel.pack(fill="both", expand=True)
        if text is not None:
            self._show_empty(text)

    def _enter_results_state(self, query=None):
        if query is None:
            query = self._query()
        self.search_state = "results"
        self.hero_panel.pack_forget()
        if not self.head_wrap.winfo_manager():
            self.head_wrap.pack(fill="x", before=self.workspace)
        if not self.results_card.winfo_manager():
            self.results_card.pack(fill="both", expand=True)
        target = query or ""
        if self.top_entry.get() != target:
            self.top_entry.delete(0, "end")
            self.top_entry.insert(0, target)
        self.top_entry.configure(fg=Theme.TEXT, insertwidth=2,
                                 insertbackground=Theme.TEXT)
        self._sync_clear_button()

    def _set_busy(self, busy):
        self.busy = busy
        for button in (self.btn_add, self.btn_refresh, self.btn_remove):
            if hasattr(button, "set_enabled"):
                button.set_enabled(not busy)
        if busy:
            self.update_status(u"正在处理…")

    # ------------------------------------------------------------ 检索
    def schedule_search(self, event=None):
        if self.search_job:
            self.root.after_cancel(self.search_job)
        self.search_job = self.root.after(
            240, lambda: self.run_search(remember=False))

    def _reset_results(self):
        self.results = []
        self.visible_results = []
        self.sel_index = None
        self.hover_index = None
        self._empty_hint = None
        if hasattr(self, "result_canvas"):
            self.result_canvas.delete("all")
            self.result_canvas.configure(scrollregion=(0, 0, 1, 1))
        if hasattr(self, "result_count"):
            self.result_count.configure(text="")
        self._clear_preview()

    def _clear_preview(self):
        if not hasattr(self, "pv_name"):
            return
        self.pv_name.configure(text=u"预览")
        self.pv_path.configure(text="")
        for child in self.pv_meta.winfo_children():
            child.destroy()
        self.pv_text.configure(state="normal")
        self.pv_text.delete("1.0", "end")
        self.pv_text.configure(state="disabled")
        for button in (self.pv_open_btn, self.pv_copy_btn):
            button.set_enabled(False)

    def _remember_query(self, query):
        query = (query or "").strip()
        if len(query) < 2:
            return
        try:
            recent = list(_load_settings().get("recent") or [])
        except Exception:
            recent = []
        recent = [item for item in recent
                  if item != query and not query.startswith(item)]
        recent.insert(0, query)
        _save_setting("recent", recent[:5])
        self._render_recent()

    def _render_recent(self, full=True):
        for child in self.hero_recent.winfo_children():
            child.destroy()
        self.recent_chips = []
        try:
            recent = list(_load_settings().get("recent") or [])
        except Exception:
            recent = []
        if not full or not recent:
            return
        tk.Label(self.hero_recent, text=u"最近", bg=Theme.BG, fg=Theme.MUTED,
                 font=_font(8)).pack(side="left", padx=(0, 6))
        for word in recent[:5]:
            chip = Chip(self.hero_recent, word, self._use_recent,
                        under=Theme.BG, height=28, font_size=8.25, pad_x=9,
                        on_delete=self._forget_recent)
            chip.pack(side="left", padx=(0, 6))
            self.recent_chips.append(chip)
        clear = tk.Label(self.hero_recent, text=u"清空", bg=Theme.BG,
                         fg=Theme.MUTED, font=_font(8), padx=6, pady=4,
                         cursor="hand2")
        clear.pack(side="left", padx=(2, 0))
        clear.bind("<Button-1>", lambda event: self._clear_recent())

    def _forget_recent(self, word):
        try:
            recent = [w for w in (_load_settings().get("recent") or [])
                      if w != word]
        except Exception:
            recent = []
        _save_setting("recent", recent)
        self._render_recent()

    def _clear_recent(self):
        _save_setting("recent", [])
        self._render_recent()

    def _sync_recent_visibility(self):
        self._render_recent(self.search_state == "empty" and not self._query())

    def _use_recent(self, word):
        self._clear_placeholder()
        self.hero_entry.delete(0, "end")
        self.hero_entry.insert(0, word)
        self.hero_entry.configure(fg=Theme.TEXT, insertwidth=2)
        self.top_entry.delete(0, "end")
        self.top_entry.insert(0, word)
        self.run_search()

    def run_search(self, remember=True):
        query = self._query()
        if not query:
            self._reset_results()
            self._enter_empty_state()
            self._show_empty(self.EMPTY_TEXT)
            self.update_status(u"就绪")
            return

        started = time.time()
        self.results = self.store.search(query)
        self._elapsed_ms = max(1, int((time.time() - started) * 1000))
        self._enter_results_state(query)
        self._fill_results()
        if remember:
            self._remember_query(query)
        if self.visible_results:
            self._select_result(0)
            self.update_status(u"找到 %d 条结果" % len(self.results))
        else:
            picked = self.result_filter
            hint = u"没有找到包含「%s」的文件或文件夹" % query
            if picked == "dir":
                hint = u"「%s」没有匹配的文件夹" % query
            elif picked == "file":
                hint = u"「%s」没有匹配的文件" % query
            # 停在结果态，保留顶部搜索框，用户可以直接改关键词
            self._show_results_empty(hint)
            self.update_status(u"没有匹配结果")

    def _visible_results(self):
        picked = getattr(self, "result_filter", "all")
        if picked == "file":
            return [item for item in self.results if not item.get("is_dir")]
        if picked == "dir":
            return [item for item in self.results if item.get("is_dir")]
        return list(self.results)

    def _show_results_empty(self, hint):
        """结果态下的空列表：隐藏预览，在列表里给一句提示。"""
        self.visible_results = []
        self.sel_index = None
        self.hover_index = None
        win = getattr(self, "_preview_win", None)
        if win is not None:
            self.results_card.canvas.itemconfigure(win, state="hidden")
            self.results_card.reserved = 0
            self.results_card._redraw()
        self._preview_visible = False
        self.result_count.configure(text=u"0 条")
        self._clear_preview()
        self._empty_hint = hint
        self._render_results()

    def _place_preview(self, event=None):
        """把贴边预览条放到卡片底部，并把内容区高度相应让出来。"""
        card = getattr(self, "results_card", None)
        win = getattr(self, "_preview_win", None)
        if card is None or win is None:
            return
        if not getattr(self, "_preview_visible", True):
            return
        canvas = card.canvas
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 2 or height < 2:
            return
        need = self.preview.winfo_reqheight()
        if need < 40:
            return
        if card.reserved != need:
            card.reserved = need
            card._redraw()
        canvas.coords(win, 0, max(0, height - need))
        canvas.itemconfigure(win, width=width, height=need)

    def _ensure_preview(self):
        win = getattr(self, "_preview_win", None)
        if win is None:
            return
        self.results_card.canvas.itemconfigure(win, state="normal")
        self._preview_visible = True
        self._place_preview()

    def _fill_results(self):
        self.visible_results = self._visible_results()
        self.sel_index = 0 if self.visible_results else None
        self.hover_index = None
        self._empty_hint = None
        if self.visible_results:
            self._ensure_preview()
        try:
            self.result_canvas.yview_moveto(0)
        except Exception:
            pass
        self._render_results()
        total = len(self.results)
        shown = len(self.visible_results)
        if total:
            text = u"%d 条" % total if shown == total \
                else u"%d / %d 条" % (shown, total)
            elapsed = getattr(self, "_elapsed_ms", 0)
            if elapsed:
                text += u" · %d 毫秒" % elapsed
            self.result_count.configure(text=text)
        else:
            self.result_count.configure(text="")
        if self.visible_results:
            self._select_result(0)

    def set_result_filter(self, key):
        if key == getattr(self, "result_filter", "all"):
            return
        self.result_filter = key
        if not self.results:
            return
        self._fill_results()
        if self.visible_results:
            self._select_result(0)
        else:
            self._show_results_empty(u"当前筛选下没有结果，换成「全部」试试")
            self.update_status(u"没有匹配结果")

    def _jump_to_results(self, event=None):
        if self.search_state == "results" and self.visible_results:
            self._select_result(0, focus=True)
        return "break"

    # ------------------------------------------------------------ 结果操作
    def open_selected(self):
        item = self._selected_item()
        if not item:
            return
        if not open_path(item["path"]):
            self.update_status(u"无法打开：%s" % item["path"])
        elif item.get("is_dir"):
            self.update_status(u"已打开文件夹：%s" % item["path"])

    def reveal_selected(self):
        item = self._selected_item()
        if not item:
            return
        reveal_path(item["path"])

    def copy_path(self):
        item = self._selected_item()
        if not item:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(item["path"])
        self.update_status(u"已复制完整路径")

    # ------------------------------------------------------------ 索引
    def choose_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(title=u"选择要建立索引的文件夹")
        if not folder:
            return
        self.store.add_folder(folder)
        self.refresh_folders()
        self.start_index(folder)

    def reindex_selected(self):
        folder = self._selected_folder()
        if not folder:
            self.update_status(u"请先在左侧选中一个文件夹")
            return
        self.start_index(folder["path"])

    def remove_selected(self):
        folder = self._selected_folder()
        if not folder:
            self.update_status(u"请先在左侧选中一个文件夹")
            return
        from tkinter import messagebox
        if not messagebox.askyesno(
                u"移除索引",
                u"从索引中移除：\n%s\n\n该文件夹里的文件不会被删除。" % folder["path"]):
            return
        removed = self.store.remove_folder(folder["id"])
        self.refresh_folders()
        self._reset_results()
        self._enter_empty_state()
        self._show_empty(self.EMPTY_TEXT)
        self.update_status(u"已移除 %d 个条目的索引（含子文件夹）" % removed)

    def start_index(self, folder):
        if self.busy:
            self.update_status(u"正在索引中，请等待当前任务结束")
            return
        self._set_busy(True)
        self.update_status(u"正在扫描：%s" % folder)
        thread = threading.Thread(target=self.index_worker, args=(folder,),
                                  daemon=True)
        thread.start()

    def index_worker(self, folder):
        try:
            self.store.index_folder(
                folder,
                progress=lambda message: self.queue.put(("status", message)))
        except Exception as exc:
            self.queue.put(("status", u"索引出错：%s" % exc))
        finally:
            self.queue.put(("refresh", None))

    # ------------------------------------------------------------ 重建旧索引
    def _prompt_reindex(self):
        """旧库升级之后，问一次要不要把已添加的文件夹重扫一遍。

        不问就默默重建会在几万文件的目录上卡住启动；问都不问又永远搜不到名字，
        所以给一个明确的「是 / 否」，选否就留在状态栏里提醒。
        """
        if self.busy or not self.folders:
            return
        if not self.store.needs_reindex():
            return
        from tkinter import messagebox
        answer = messagebox.askyesno(
            u"需要重建索引",
            u"这次升级让搜索可以命中文件夹名，旧索引要重扫一遍才生效。\n\n"
            u"现在就重建 %d 个已添加的文件夹吗？\n"
            u"（只读取文件，不会移动或修改任何东西）" % len(self.folders))
        if not answer:
            self.update_status(u"索引尚未重建：点左侧「更新索引」随时开始")
            return
        paths = [folder["path"] for folder in self.folders]
        self._set_busy(True)
        self.update_status(u"正在重建索引…")
        threading.Thread(target=self.rebuild_worker, args=(paths,),
                         daemon=True).start()

    def rebuild_worker(self, paths):
        try:
            for index, folder in enumerate(paths, 1):
                self.queue.put(("status", u"重建索引 %d/%d：%s"
                                % (index, len(paths), folder)))
                self.store.index_folder(
                    folder,
                    progress=lambda message: self.queue.put(("status", message)))
        except Exception as exc:
            self.queue.put(("status", u"重建出错：%s" % exc))
        finally:
            self.queue.put(("refresh", None))

    def poll_queue(self):
        if not self._ready:
            # 正在换主题重建：这一轮什么都不做，界面搭好后再接着轮询
            try:
                self._poll_id = self.root.after(120, self.poll_queue)
            except tk.TclError:
                pass
            return
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "status":
                    self.update_status(payload)
                elif kind == "refresh":
                    self._set_busy(False)
                    self.refresh_folders()
                    self.update_status(u"索引已更新")
                    if self._query():
                        self.run_search()
        except queue.Empty:
            pass
        except tk.TclError:
            return  # 窗口已经关了，不用再排下一轮
        try:
            self._poll_id = self.root.after(120, self.poll_queue)
        except tk.TclError:
            pass

    def on_close(self):
        """关窗时先撤掉排队中的轮询，再关库，避免回调打到已销毁的解释器。"""
        if self._poll_id is not None:
            try:
                self.root.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        try:
            self.store.close()
        except Exception:
            pass
        self.root.destroy()


def enable_dpi_awareness():
    """告诉 Windows「这个进程自己会按 DPI 缩放」。

    不声明的话，系统会把整窗按位图放大——125%/150% 缩放下字全部发虚，
    字号越小越糊。Tk 自己读得到真实 DPI，声明之后会按 1.33~2.0 的 scaling
    重新排布，字是直接画的，边缘清楚。
    """
    if not IS_WINDOWS:
        return
    try:
        # Win8.1+：1 = system aware，跨屏拖动不重排，但不再被位图拉伸
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def run_gui():
    if not _TK_OK:
        print(u"缺少 tkinter，无法打开图形界面。")
        print(u"麒麟 / UOS / Ubuntu 请先安装：sudo apt install python3-tk")
        print(u"或者改用命令行：python3 ftsearch.py search 关键词")
        return 1
    enable_dpi_awareness()
    root = tk.Tk()
    SearchWindow(root)
    root.mainloop()
    return 0


def main():
    # 打包成窗口程序后 stdout / stderr 是 None，任何一句 print 都会炸；
    # 命令行模式（index / search / stats）在打包版里也用不上了，直接兜住
    if sys.stdout is None:
        import io
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        import io as _io
        sys.stderr = _io.StringIO()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        return run_cli(sys.argv)
    except SystemExit:
        raise
    except BaseException:
        # 窗口程序抛异常会静默退出，用户看到的就是"双击没反应"。
        # 先落一份日志，再用对话框把最后一句话说出来。
        detail = traceback.format_exc()
        log_path = _write_crash_log(detail)
        try:
            sys.stderr.write(detail)
        except Exception:
            pass
        _report_fatal(detail, log_path)
        return 1


if __name__ == "__main__":
    sys.exit(main())
