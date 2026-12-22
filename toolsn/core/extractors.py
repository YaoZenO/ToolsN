# -*- coding: utf-8 -*-
"""文档正文提取与中文 bigram 分词（零 GUI 依赖）。"""
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from toolsn.paths import _vendor_root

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
