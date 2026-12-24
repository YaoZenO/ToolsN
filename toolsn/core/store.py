# -*- coding: utf-8 -*-
"""SQLite + FTS5 bigram 倒排索引与检索存储（零 GUI 依赖）。"""
import os
import re
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

from toolsn.paths import (
    DB_PATH, IS_MACOS, IS_WINDOWS, KIND_DIR, KIND_FILE, SCHEMA_VERSION,
)
from toolsn.core.extractors import (
    MAX_FILE_SIZE, SUPPORTED_EXTS, build_match_expression, extract_text,
    is_searchable_dir, tokenize,
)


def _escape_like(text):
    """转义 LIKE 模式里的 \\ % _，必须配合 SQL 里的 ESCAPE '\\' 使用。

    不转义的话，目录名里的 _ 与 % 会被当成通配符：移除 `a_b` 这个索引文件夹时，
    `aXb` 下的文档会一起被删掉（已实测复现）。
    """
    return (str(text).replace("\\", "\\\\").replace("%", "\\%")
            .replace("_", "\\_"))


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
        """构造「该文件夹下所有条目」的 LIKE 前缀，分隔符按当前平台取。

        前缀里的 \\ % _ 必须转义并配合 ESCAPE 使用，否则名字含 _ 或 % 的目录
        会把别的目录的条目一起匹配进来（remove_folder / _drop_stale 会误删）。
        分隔符要和路径一起进转义：单独拼上去的裸反斜杠会把末尾的 % 吃掉。
        """
        stripped = folder_path.rstrip("\\/")
        if not stripped:              # 根目录：/ 或 C:\ 被 rstrip 吃掉了
            return _escape_like(folder_path) + "%"
        return _escape_like(stripped + os.sep) + "%"

    def list_folders(self):
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, path, last_scan FROM folders ORDER BY id").fetchall()
            result = []
            for row in rows:
                prefix = self._child_prefix(row["path"])
                count = self.conn.execute(
                    "SELECT COUNT(*) FROM docs WHERE kind=? AND path LIKE ? ESCAPE '\\'",
                    (KIND_FILE, prefix)).fetchone()[0]
                dirs = self.conn.execute(
                    "SELECT COUNT(*) FROM docs WHERE kind=? AND path LIKE ? ESCAPE '\\'",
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
        """按 folders.id 移除索引文件夹及其下所有条目。

        参数是 id 而不是路径：路径里有 _ 或 % 时按路径匹配会误伤别的目录。
        """
        with self.lock:
            row = self.conn.execute(
                "SELECT path FROM folders WHERE id = ?", (folder_id,)).fetchone()
            if not row:
                return 0
            prefix = self._child_prefix(row["path"])
            ids = [item[0] for item in self.conn.execute(
                "SELECT id FROM docs WHERE path LIKE ? ESCAPE '\\'",
                (prefix,)).fetchall()]
            for doc_id in ids:
                self.conn.execute("DELETE FROM fts WHERE rowid = ?", (doc_id,))
            self.conn.execute("DELETE FROM docs WHERE path LIKE ? ESCAPE '\\'",
                              (prefix,))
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
                "SELECT id, path FROM docs WHERE path LIKE ? ESCAPE '\\'",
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


    def update_paths(self, pairs):
        """批量同步改名后的文件路径与小写文件名，不动 SCHEMA_VERSION。

        批量改名在后台线程里执行，这里必须与检索共用同一把锁，
        否则主线程同时检索会撞上正在提交的写事务。
        """
        if not pairs:
            return 0
        rows = [(str(dst), Path(dst).name.lower(), str(src)) for src, dst in pairs]
        with self.lock:
            try:
                with self.conn:
                    cur = self.conn.executemany(
                        "UPDATE docs SET path = ?, name = ? WHERE path = ?", rows)
                return cur.rowcount
            except Exception:
                try:
                    with self.conn:
                        self.conn.execute(
                            "INSERT OR REPLACE INTO meta(key, value)"
                            " VALUES('needs_reindex', '1')")
                except Exception:
                    pass
                return -1

    def update_path_prefix(self, old_prefix, new_prefix):
        """文件夹改名后同步索引：docs 与 folders 里以 old_prefix 开头的路径整体换前缀。

        只认「恰好等于」或「old_prefix + 分隔符开头」两种，避免把同前缀的
        兄弟目录（20261224 与 20261224备份）误改。失败时打 needs_reindex 标记。
        """
        old = str(old_prefix).rstrip("/\\")
        new = str(new_prefix).rstrip("/\\")
        if not old or old == new:
            return 0
        changed = 0
        try:
            with self.lock, self.conn:
                for table in ("docs", "folders"):
                    rows = self.conn.execute(
                        "SELECT id, path FROM %s WHERE path = ? OR path LIKE ? OR path LIKE ?"
                        % table,
                        (old, old + "/%", old + "\\%")).fetchall()
                    for row_id, path in rows:
                        if path == old:
                            target = new
                        elif path.startswith(old + "/") or path.startswith(old + "\\"):
                            target = new + path[len(old):]
                        else:
                            continue
                        if table == "docs":
                            self.conn.execute(
                                "UPDATE docs SET path = ?, name = ? WHERE id = ?",
                                (target, Path(target).name.lower(), row_id))
                        else:
                            self.conn.execute(
                                "UPDATE folders SET path = ? WHERE id = ?",
                                (target, row_id))
                        changed += 1
            return changed
        except Exception:
            try:
                with self.lock, self.conn:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO meta(key, value) VALUES('needs_reindex', '1')")
            except Exception:
                pass
            return -1

def _like_pattern(term):
    """把用户输入包成 LIKE 模式，顺便转义 % 与 _。

    不转义的话，搜「100%」会把 % 当通配符，搜「a_b」会连 aXb 一起命中。
    """
    return "%" + _escape_like(term) + "%"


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
