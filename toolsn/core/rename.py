# -*- coding: utf-8 -*-
"""批量重命名核心引擎：5 段固定管线、冲突预检与执行器（零 GUI 依赖，兼容 Python 3.8.10）。"""
import os
import re
import secrets
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from toolsn.paths import DATA_DIR
from toolsn.core.rename_platform import (
    clean_illegal_chars, get_file_date, is_case_insensitive_fs, is_hidden_entry,
    is_reparse_or_symlink, norm_key, normalize_nfc, supports_creation_time, validate_filename,
)
from toolsn.core.rename_journal import (  # noqa: F401
    BatchSummary, LOG_MAX_BYTES, LOG_MAX_DAYS, MTIME_TOLERANCE_SEC, RenameResult,
    UndoResult, cleanup_old_logs, cleanup_stale_temps, is_tmp_name, list_batches,
    plan_dir_components, run_cycle_renames, safe_rename, undo_batch, write_jsonl,
)

_VALID_PLACEHOLDERS = frozenset({"name", "ext", "n", "date", "parent"})


class TemplateError(ValueError):
    """模板语法或校验错误（V-01 / V-09）。"""
    def __init__(self, message, code="V-01", pos=-1):
        super(TemplateError, self).__init__(message)
        self.code = code
        self.pos = pos


@dataclass
class RenameRule:
    template: str = "{name}"
    keep_ext: bool = True
    find: str = ""
    replace: str = ""
    use_regex: bool = False
    case_sensitive: bool = False
    replace_first_only: bool = False
    case_mode: str = "keep"
    illegal_policy: str = "block"
    illegal_replacement: str = "_"
    conflict_policy: str = "skip"
    seq_start: int = 1
    seq_step: int = 1
    seq_pad: int = 3
    date_source: str = "ctime"
    date_format: str = "%Y%m%d"
    trim_spaces: bool = False
    collapse_spaces: bool = False

    def to_dict(self):
        return asdict(self)


@dataclass
class ScannedFile:
    path: str
    parent: str
    name: str
    stem: str
    ext: str
    size: int
    mtime: float
    ctime: float
    is_link: bool = False
    checked: bool = True


@dataclass
class RenameItem:
    src: str
    dst: str
    parent: str
    src_name: str
    dst_name: str
    stem: str
    ext: str
    status: str
    code: str = ""
    note: str = ""
    size: int = 0
    mtime: float = 0.0
    staged: bool = False
    warning: str = ""


@dataclass
class RenamePlan:
    items: List[RenameItem]
    rule: RenameRule
    date_fallback_notice: str = ""
    template_error: str = ""
    ok_count: int = 0
    conflict_count: int = 0
    invalid_count: int = 0
    unchanged_count: int = 0
    skipped_count: int = 0
    dir_count: int = 0

    def summary(self):
        return {
            "total": len(self.items), "ok": self.ok_count, "conflict": self.conflict_count,
            "invalid": self.invalid_count, "unchanged": self.unchanged_count,
            "skipped": self.skipped_count, "dirs": self.dir_count,
        }


def _split_stem_ext(filename):
    if filename.startswith(".") and filename.count(".") == 1:
        return (filename, "")
    stem, dot_ext = os.path.splitext(filename)
    return (stem, dot_ext[1:] if dot_ext.startswith(".") else "")


def _make_scanned(path_str, entry=None, platform_name=None):
    is_link = is_reparse_or_symlink(path_str, entry=entry)
    try:
        st = os.lstat(path_str) if is_link else (
            entry.stat(follow_symlinks=False) if entry is not None else os.stat(path_str))
    except OSError:
        return None
    resolved = path_str if is_link else str(Path(path_str).resolve())
    name = os.path.basename(resolved)
    stem, ext = _split_stem_ext(name)
    ctime_ts, _ = get_file_date(st, use_ctime=True, platform_name=platform_name)
    return ScannedFile(resolved, os.path.dirname(resolved), name, stem, ext,
                       int(st.st_size), float(st.st_mtime), ctime_ts, is_link, True)


def scan_directory(root, recursive=True, include_hidden=False, on_progress=None, cancel_event=None):
    """使用 os.scandir 扫描目录（不跟随符号链接），返回 (文件列表, 统计字典)。"""
    files = []  # type: List[ScannedFile]
    stats = {"dirs": 0, "files": 0, "links": 0, "errors": 0}
    stack = [str(Path(root).resolve())]
    while stack:
        if cancel_event is not None and cancel_event.is_set():
            break
        cur = stack.pop()
        stats["dirs"] += 1
        try:
            it = os.scandir(cur)
        except OSError:
            stats["errors"] += 1
            continue
        subdirs = []
        with it:
            for entry in it:
                if cancel_event is not None and cancel_event.is_set():
                    break
                name = entry.name
                if is_tmp_name(name):
                    continue
                if not include_hidden and is_hidden_entry(name, entry.path):
                    continue
                if is_reparse_or_symlink(entry.path, entry=entry):
                    sf = _make_scanned(entry.path, entry=entry)
                    if sf is not None:
                        files.append(sf)
                        stats["links"] += 1
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    stats["errors"] += 1
                    continue
                if is_dir:
                    if recursive:
                        subdirs.append(entry.path)
                else:
                    sf = _make_scanned(entry.path, entry=entry)
                    if sf is not None:
                        files.append(sf)
                        stats["files"] += 1
        subdirs.sort(key=lambda p: p.lower(), reverse=True)
        stack.extend(subdirs)
        if on_progress is not None:
            on_progress(stats["dirs"], stats["files"])
    files.sort(key=lambda f: (f.parent.lower(), f.name.lower(), f.name))
    return (files, stats)


def scan_files(paths):
    """将手动选中的文件路径列表转为 ScannedFile 列表。"""
    return [sf for sf in (_make_scanned(str(p)) for p in paths) if sf is not None]


def parse_template(text, keep_ext=True):
    """解析模板为 [(kind, key_or_lit, arg), ...]，校验 V-01 与 V-09。"""
    tokens, buf, has_ext = [], [], False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "{":
            if i + 1 < n and text[i + 1] == "{":
                buf.append("{")
                i += 2
                continue
            if buf:
                tokens.append(("lit", "".join(buf), ""))
                buf = []
            end = text.find("}", i + 1)
            if end < 0:
                raise TemplateError(u"第 %d 字符：未闭合的花括号 {" % (i + 1), "V-01", i)
            raw = text[i + 1:end]
            key, arg = (raw.split(":", 1) + [""])[:2]
            if key not in _VALID_PLACEHOLDERS:
                raise TemplateError(u"第 %d 字符：未知占位符 {%s}" % (i + 1, key), "V-01", i)
            if key == "n" and arg and (not arg.isdigit() or int(arg) <= 0):
                raise TemplateError(u"第 %d 字符：序号位数必须为正整数 {%s}" % (i + 1, raw), "V-01", i)
            if key == "ext":
                has_ext = True
            tokens.append(("var", key, arg))
            i = end + 1
        elif ch == "}":
            if i + 1 < n and text[i + 1] == "}":
                buf.append("}")
                i += 2
                continue
            raise TemplateError(u"第 %d 字符：多余的右花括号 }" % (i + 1), "V-01", i)
        else:
            buf.append(ch)
            i += 1
    if buf:
        tokens.append(("lit", "".join(buf), ""))
    if not keep_ext and not has_ext:
        raise TemplateError(u"已启用包含扩展名，但模板未使用 {ext}，扩展名会丢失", "V-09", 0)
    return tokens


_CASE_OPS = {
    "lower": str.lower, "upper": str.upper,
    "capitalize": str.capitalize, "title": str.title,
}


def _apply_case(text, mode):
    op = _CASE_OPS.get(mode)
    return op(text) if op is not None else text


def _apply_find_replace(text, rule, compiled_re):
    if not rule.find:
        return text
    count = 1 if rule.replace_first_only else 0
    if rule.use_regex and compiled_re is not None:
        return compiled_re.sub(rule.replace, text, count=count)
    if rule.case_sensitive:
        return text.replace(rule.find, rule.replace, 1 if count == 1 else -1)
    return re.compile(re.escape(rule.find), re.IGNORECASE).sub(lambda _m: rule.replace, text, count=count)


def _fail_plan(plan, scanned, code, msg):
    plan.template_error = msg
    for sf in scanned:
        plan.items.append(RenameItem(sf.path, sf.path, sf.parent, sf.name, sf.name,
                                     sf.stem, sf.ext, "invalid", code, msg, sf.size, sf.mtime))
    _finalize_plan_counts(plan)
    return plan


def build_plan(files, rule, platform_name=None):
    """按固定 5 段管线生成重命名计划，执行 V-01..V-09 与 C-01..C-09 预检。"""
    scanned = []  # type: List[ScannedFile]
    for f in files:
        if isinstance(f, ScannedFile):
            if f.checked:
                scanned.append(f)
        else:
            sf = _make_scanned(str(f), platform_name=platform_name)
            if sf is not None:
                scanned.append(sf)

    plan = RenamePlan(items=[], rule=rule)
    if rule.date_source == "ctime" and not supports_creation_time(platform_name):
        plan.date_fallback_notice = u"当前系统不提供创建时间，已使用修改时间"

    tmpl_text = rule.template if rule.template else ("{name}" if rule.keep_ext else "{name}.{ext}")
    try:
        tokens = parse_template(tmpl_text, keep_ext=rule.keep_ext)
    except TemplateError as exc:
        return _fail_plan(plan, scanned, exc.code, str(exc))

    compiled_re = None
    if rule.find and rule.use_regex:
        try:
            compiled_re = re.compile(rule.find, 0 if rule.case_sensitive else re.IGNORECASE)
        except re.error as exc:
            return _fail_plan(plan, scanned, "V-01", u"正则表达式无效：%s" % exc)

    dir_ci, dir_keys, dir_writable = {}, {}, {}
    for sf in scanned:
        if sf.parent not in dir_ci:
            ci = is_case_insensitive_fs(sf.parent)
            dir_ci[sf.parent] = ci
            try:
                names = set(os.listdir(sf.parent))
            except OSError:
                names = set()
            dir_keys[sf.parent] = {norm_key(os.path.join(sf.parent, nm), ci) for nm in names}
            dir_writable[sf.parent] = os.access(sf.parent, os.W_OK)

    max_seq = rule.seq_start + max(0, len(scanned) - 1) * rule.seq_step
    max_seq_digits = len(str(abs(max_seq)))
    uses_seq = any(k == "var" and v == "n" for k, v, _ in tokens)

    seq_val = rule.seq_start
    for sf in scanned:
        if sf.is_link:
            plan.items.append(RenameItem(sf.path, sf.path, sf.parent, sf.name, sf.name, sf.stem,
                                         sf.ext, "skipped", "C-09", u"跳过符号链接/重解析点", sf.size, sf.mtime))
            continue

        parent_name = os.path.basename(sf.parent.rstrip("\\/"))
        date_ts = sf.ctime if rule.date_source == "ctime" else sf.mtime
        parts, pad_warn = [], ""
        for kind, val, arg in tokens:
            if kind == "lit":
                parts.append(val)
            elif val == "name":
                parts.append(sf.stem)
            elif val == "ext":
                parts.append(sf.ext)
            elif val == "parent":
                parts.append(parent_name)
            elif val == "n":
                pad = int(arg) if arg else max(1, int(rule.seq_pad))
                if pad < max_seq_digits and uses_seq:
                    pad_warn = u"序号位数(%d)小于总数位数(%d)" % (pad, max_seq_digits)
                parts.append(str(seq_val).zfill(pad))
            elif val == "date":
                fmt = arg or rule.date_format or "%Y%m%d"
                try:
                    parts.append(datetime.fromtimestamp(date_ts).strftime(fmt))
                except Exception:
                    parts.append(datetime.fromtimestamp(date_ts).strftime("%Y%m%d"))
        seq_val += rule.seq_step

        rendered = _apply_case(_apply_find_replace("".join(parts), rule, compiled_re), rule.case_mode)
        if rule.trim_spaces:
            rendered = rendered.strip()
        if rule.collapse_spaces:
            rendered = re.sub(r"\s+", " ", rendered)
        rendered, _ = clean_illegal_chars(rendered, rule.illegal_policy, rule.illegal_replacement, platform_name)

        empty_stem = rule.keep_ext and (not rendered or not rendered.strip())
        dst_name = normalize_nfc(((rendered + "." + sf.ext) if sf.ext else rendered) if rule.keep_ext else rendered)
        dst_path = os.path.join(sf.parent, dst_name)
        warnings = ([pad_warn] if pad_warn else []) + (
            [u"父目录可能无写权限(C-08)"] if not dir_writable.get(sf.parent, True) else [])

        if empty_stem:
            plan.items.append(RenameItem(sf.path, dst_path, sf.parent, sf.name, dst_name, sf.stem, sf.ext,
                                         "invalid", "C-05", u"结果文件名为空(V-02)", sf.size, sf.mtime, False, "; ".join(warnings)))
            continue

        issues = validate_filename(dst_name, sf.parent, platform_name=platform_name)
        errors = [it for it in issues if it[0] == "error"]
        warnings.extend(it[3] for it in issues if it[0] == "warn")
        warn_str = "; ".join(warnings)
        if errors:
            _, c_code, v_code, msg = errors[0]
            plan.items.append(RenameItem(sf.path, dst_path, sf.parent, sf.name, dst_name, sf.stem, sf.ext,
                                         "invalid", c_code or v_code, msg, sf.size, sf.mtime, False, warn_str))
            continue

        ci = dir_ci[sf.parent]
        if normalize_nfc(dst_name) == normalize_nfc(sf.name):
            plan.items.append(RenameItem(sf.path, dst_path, sf.parent, sf.name, dst_name, sf.stem, sf.ext,
                                         "unchanged", "C-04", u"未变化", sf.size, sf.mtime, False, warn_str))
            continue

        staged = norm_key(sf.path, ci) == norm_key(dst_path, ci) and dst_name != sf.name
        plan.items.append(RenameItem(
            sf.path, dst_path, sf.parent, sf.name, dst_name, sf.stem, sf.ext, "ok",
            "C-03" if staged else "", u"仅大小写变更（经临时名）" if staged else "",
            sf.size, sf.mtime, staged, warn_str))

    _resolve_conflicts(plan, dir_ci, dir_keys, platform_name)
    _finalize_plan_counts(plan)
    return plan


def _resolve_conflicts(plan, dir_ci, dir_keys, platform_name):
    policy = plan.rule.conflict_policy
    while True:
        moving = {norm_key(it.src, dir_ci[it.parent]) for it in plan.items if it.status == "ok"}
        claimed, changed = set(), False
        for it in plan.items:
            if it.status != "ok":
                continue
            ci = dir_ci[it.parent]
            s_key, d_key = norm_key(it.src, ci), norm_key(it.dst, ci)
            static_disk = dir_keys[it.parent] - moving
            is_dup = d_key in claimed
            is_disk = d_key != s_key and d_key in static_disk
            if not is_dup and not is_disk:
                claimed.add(d_key)
                continue
            if policy == "auto_number":
                occupied = static_disk | claimed
                stem, ext = _split_stem_ext(it.dst_name)
                resolved = False
                for idx in range(1, 10000):
                    cand_name = ("%s (%d).%s" % (stem, idx, ext)) if ext else ("%s (%d)" % (stem, idx))
                    cand_path = os.path.join(it.parent, cand_name)
                    cand_key = norm_key(cand_path, ci)
                    if cand_key not in occupied and not any(
                            x[0] == "error" for x in validate_filename(cand_name, it.parent, platform_name)):
                        it.dst_name, it.dst = cand_name, cand_path
                        it.staged = (cand_key == s_key and cand_name != it.src_name)
                        claimed.add(cand_key)
                        resolved = True
                        break
                if resolved:
                    continue
            it.status = "conflict"
            it.code = "C-01" if is_dup else "C-02"
            it.note = u"批内目标重名" if is_dup else u"目标文件已存在"
            changed = True
        if not changed:
            break


def _finalize_plan_counts(plan):
    counts = {"ok": 0, "conflict": 0, "invalid": 0, "unchanged": 0, "skipped": 0}
    dirs = set()
    for it in plan.items:
        dirs.add(it.parent)
        if it.status in counts:
            counts[it.status] += 1
    plan.ok_count, plan.conflict_count = counts["ok"], counts["conflict"]
    plan.invalid_count, plan.unchanged_count = counts["invalid"], counts["unchanged"]
    plan.skipped_count, plan.dir_count = counts["skipped"], len(dirs)


def _log_item(fh, event_type, idx, it, sync=False, exc=None):
    payload = {"t": event_type, "i": idx, "src": it.src, "dst": it.dst}
    if exc is not None:
        payload.update({"errno": exc.errno, "msg": str(exc)})
    else:
        payload.update({"size": it.size, "mtime": it.mtime})
    write_jsonl(fh, payload, sync=sync)


def execute_plan(plan, log_dir=None, store=None, on_progress=None, cancel_event=None):
    """执行重命名计划：begin 先 fsync 再 rename，支持环/大小写中转与 Store 同步。"""
    batch_id = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(3))
    target_dir = Path(log_dir) if log_dir is not None else (DATA_DIR / "rename")
    log_path = target_dir / ("%s.jsonl" % batch_id)

    if plan.rule.conflict_policy == "abort" and (plan.conflict_count > 0 or plan.invalid_count > 0):
        return RenameResult(batch_id, "", aborted=True,
                            error=u"计划存在 %d 个冲突和 %d 个非法项，已按策略整批中止"
                                  % (plan.conflict_count, plan.invalid_count))
    exec_items = [it for it in plan.items if it.status == "ok"]
    if not exec_items:
        return RenameResult(batch_id, "", skipped_count=len(plan.items))

    # 跨盘符（Windows 下 C:\ 与 D:\）时 commonpath 抛 ValueError 而不是 OSError。
    # 放在打开日志之前算：接不住的话异常会冒进后台线程，页面收不到 _exec_done，
    # 界面就永远停在「正在重命名…」；提前算则此时还没有句柄可泄漏。
    try:
        cwd = os.path.commonpath([it.parent for it in exec_items])
    except ValueError:
        cwd = exec_items[0].parent
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        fh = open(str(log_path), "a", encoding="utf-8")
        write_jsonl(fh, {"t": "batch", "v": 1, "id": batch_id, "started": time.time(),
                         "rule": plan.rule.to_dict(), "cwd": cwd, "count": len(exec_items)}, sync=True)
    except OSError as exc:
        return RenameResult(batch_id, "", aborted=True, error=u"无法写入撤销日志，已阻止执行：%s" % exc)

    cleanup_old_logs(target_dir)
    cleanup_stale_temps({it.parent for it in exec_items})
    result = RenameResult(batch_id, str(log_path), skipped_count=len(plan.items) - len(exec_items))
    by_parent = {}  # type: Dict[str, List[RenameItem]]
    for it in exec_items:
        by_parent.setdefault(it.parent, []).append(it)

    done_counter, total, store_pairs = 0, len(exec_items), []
    try:
        for parent, items in by_parent.items():
            if cancel_event is not None and cancel_event.is_set():
                result.cancelled = True
                break
            chains, cycles = plan_dir_components([(it.src, it.dst, it) for it in items], is_case_insensitive_fs(parent))
            for chain in chains:
                for _s, _d, it in chain:
                    if cancel_event is not None and cancel_event.is_set():
                        result.cancelled = True
                        break
                    done_counter += 1
                    _log_item(fh, "begin", done_counter, it, sync=True)
                    try:
                        safe_rename(it.src, it.dst)
                        _log_item(fh, "done", done_counter, it)
                        result.ok_count += 1
                        store_pairs.append((it.src, it.dst))
                    except OSError as exc:
                        _log_item(fh, "fail", done_counter, it, exc=exc)
                        result.fail_count += 1
                        result.failures.append({"src": it.src, "dst": it.dst, "errno": exc.errno, "msg": str(exc)})
                    if on_progress is not None:
                        on_progress(done_counter, total)
                if result.cancelled:
                    break
            for cyc in cycles:
                if cancel_event is not None and cancel_event.is_set():
                    result.cancelled = True
                    break
                for k, (_, _, it) in enumerate(cyc, 1):
                    _log_item(fh, "begin", done_counter + k, it, sync=True)
                try:
                    store_pairs.extend(run_cycle_renames(parent, cyc))
                    for k, (_, _, it) in enumerate(cyc, 1):
                        _log_item(fh, "done", done_counter + k, it)
                        result.ok_count += 1
                        if on_progress is not None:
                            on_progress(done_counter + k, total)
                except OSError as exc:
                    for k, (_, _, it) in enumerate(cyc, 1):
                        _log_item(fh, "fail", done_counter + k, it, exc=exc)
                        result.fail_count += 1
                        result.failures.append({"src": it.src, "dst": it.dst, "errno": exc.errno, "msg": str(exc)})
                        if on_progress is not None:
                            on_progress(done_counter + k, total)
                done_counter += len(cyc)
            if result.cancelled:
                break
        write_jsonl(fh, {"t": "end", "finished": time.time(), "ok": result.ok_count,
                         "fail": result.fail_count, "cancelled": result.cancelled}, sync=True)
    except OSError as exc:
        result.aborted = True
        result.error = u"日志写入失败，已立即停止：%s" % exc
    finally:
        try:
            fh.close()
        except OSError:
            pass

    if store is not None and store_pairs:
        updated = store.update_paths(store_pairs)
        result.index_error, result.index_updated = (updated < 0), max(0, updated)
    return result
