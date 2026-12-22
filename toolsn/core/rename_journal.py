# -*- coding: utf-8 -*-
"""批量重命名执行拓扑排序、环/大小写两阶段中转与 JSONL 撤销日志（零 GUI 依赖）。"""
import errno as errno_mod
import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from toolsn.paths import DATA_DIR
from toolsn.core.rename_platform import is_case_insensitive_fs, norm_key

MTIME_TOLERANCE_SEC = 2.0
LOG_MAX_DAYS = 30
LOG_MAX_BYTES = 200 * 1024 * 1024
STALE_TMP_AGE_SEC = 86400.0

# 两阶段中转用的临时名前缀。新前缀是 .toolsn.；旧的 .yaokit. 只用于
# 「跳过与清理」——0.2.0 及更早版本崩溃时可能留下 .yaokit.*.tmp 孤儿，
# 改名后若不再认它，这些文件会被当成用户文件收进索引与改名预览。
TMP_PREFIX = ".toolsn."
LEGACY_TMP_PREFIXES = (".yaokit.",)


def is_tmp_name(name):
    """判断文件名是否是本程序的两阶段中转临时文件（含改名前的旧前缀）。"""
    if not name.endswith(".tmp"):
        return False
    return name.startswith(TMP_PREFIX) or name.startswith(LEGACY_TMP_PREFIXES)


@dataclass
class RenameResult:
    batch_id: str
    log_path: str
    ok_count: int = 0
    fail_count: int = 0
    skipped_count: int = 0
    cancelled: bool = False
    aborted: bool = False
    error: str = ""
    failures: List[Dict[str, Any]] = field(default_factory=list)
    index_updated: int = 0
    index_error: bool = False


@dataclass
class BatchSummary:
    batch_id: str
    log_path: str
    started: float
    finished: float
    cwd: str
    total: int
    ok_count: int
    fail_count: int
    undone: bool = False
    incomplete: bool = False
    unknown_count: int = 0
    rule: Dict[str, Any] = field(default_factory=dict)


@dataclass
class UndoResult:
    batch_id: str
    restored_count: int = 0
    missing_count: int = 0
    modified_count: int = 0
    conflict_count: int = 0
    fail_count: int = 0
    error: str = ""
    details: List[Dict[str, Any]] = field(default_factory=list)
    index_updated: int = 0


def plan_dir_components(entries, ci):
    """将同目录 (src, dst, meta) 拆分为独立路径链（逆拓扑序）与环/仅大小写项。"""
    src_keys = [norm_key(s, ci) for s, _, _ in entries]
    dst_keys = [norm_key(d, ci) for _, d, _ in entries]
    by_src = {sk: i for i, sk in enumerate(src_keys)}
    has_in = {by_src[dk] for i, dk in enumerate(dst_keys) if dk in by_src and by_src[dk] != i}
    visited, chains, cycles = set(), [], []

    for i in range(len(entries)):
        if i in visited:
            continue
        if src_keys[i] == dst_keys[i]:
            visited.add(i)
            cycles.append([entries[i]])
        elif i not in has_in:
            chain, cur = [], i
            while cur is not None and cur not in visited:
                visited.add(cur)
                chain.append(entries[cur])
                nxt = by_src.get(dst_keys[cur])
                cur = nxt if (nxt is not None and nxt != cur) else None
            chain.reverse()
            chains.append(chain)

    for i in range(len(entries)):
        if i in visited:
            continue
        cyc, cur = [], i
        while cur is not None and cur not in visited:
            visited.add(cur)
            cyc.append(entries[cur])
            cur = by_src.get(dst_keys[cur])
        cycles.append(cyc)
    return (chains, cycles)


def unique_tmp_path(parent):
    for _ in range(32):
        cand = os.path.join(parent, "%s%s.tmp" % (TMP_PREFIX, secrets.token_hex(6)))
        if not os.path.lexists(cand):
            return cand
    raise OSError(errno_mod.EEXIST, u"无法生成唯一临时文件名", parent)


def safe_rename(src, dst):
    if os.path.lexists(dst):
        raise FileExistsError(errno_mod.EEXIST, u"目标文件已存在，拒绝覆盖", dst)
    os.rename(src, dst)


def run_cycle_renames(parent, cyc):
    """通过同目录 .toolsn.<rand>.tmp 两阶段中转执行环或仅大小写改名，失败时自动回滚。"""
    first_src, first_dst, _ = cyc[0]
    tmp = unique_tmp_path(parent)
    moved = []  # type: List[Tuple[str, str]]
    try:
        safe_rename(first_src, tmp)
        moved.append((first_src, tmp))
        for src, dst, _ in reversed(cyc[1:]):
            safe_rename(src, dst)
            moved.append((src, dst))
        safe_rename(tmp, first_dst)
        moved.append((tmp, first_dst))
        return moved
    except OSError:
        for a, b in reversed(moved):
            try:
                if os.path.lexists(b) and not os.path.lexists(a):
                    os.rename(b, a)
            except OSError:
                pass
        raise


def write_jsonl(fh, obj, sync=False):
    fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
    fh.flush()
    if sync:
        os.fsync(fh.fileno())


def cleanup_old_logs(log_dir=None, max_days=LOG_MAX_DAYS, max_bytes=LOG_MAX_BYTES):
    """清理超过 30 天或总大小超 200 MB 的旧批次日志，返回删除数量。"""
    target = Path(log_dir) if log_dir is not None else (DATA_DIR / "rename")
    if not target.is_dir():
        return 0
    cutoff = time.time() - max_days * 86400.0
    entries = []
    for p in target.glob("*.jsonl"):
        try:
            st = p.stat()
            entries.append((st.st_mtime, st.st_size, p))
        except OSError:
            pass
    entries.sort(key=lambda x: x[0])
    removed, kept = 0, []
    for mtime, size, p in entries:
        if mtime < cutoff:
            try:
                p.unlink()
                removed += 1
            except OSError:
                kept.append((mtime, size, p))
        else:
            kept.append((mtime, size, p))
    total = sum(x[1] for x in kept)
    for _mtime, size, p in kept:
        if total <= max_bytes:
            break
        try:
            p.unlink()
            total -= size
            removed += 1
        except OSError:
            pass
    return removed


def cleanup_stale_temps(parent_dirs):
    cutoff = time.time() - STALE_TMP_AGE_SEC
    for d in parent_dirs:
        try:
            with os.scandir(d) as it:
                for entry in it:
                    if is_tmp_name(entry.name):
                        try:
                            if entry.stat(follow_symlinks=False).st_mtime < cutoff:
                                os.unlink(entry.path)
                        except OSError:
                            pass
        except OSError:
            pass


def list_batches(log_dir=None, limit=50):
    """读取 DATA_DIR/rename/*.jsonl 历史批次摘要，按最新优先排序。"""
    target = Path(log_dir) if log_dir is not None else (DATA_DIR / "rename")
    if not target.is_dir():
        return []
    summaries = []  # type: List[BatchSummary]
    for p in sorted(target.glob("*.jsonl"), reverse=True):
        header, end_ev, begun, resolved, ok_cnt, fail_cnt, undone = None, None, set(), set(), 0, 0, False
        try:
            with open(str(p), "r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    t = ev.get("t")
                    if t == "batch":
                        header = ev
                    elif t == "begin":
                        begun.add(ev.get("i"))
                    elif t == "done":
                        resolved.add(ev.get("i"))
                        ok_cnt += 1
                    elif t == "fail":
                        resolved.add(ev.get("i"))
                        fail_cnt += 1
                    elif t == "end":
                        end_ev = ev
                    elif t == "undo":
                        undone = True
        except OSError:
            continue
        if header:
            summaries.append(BatchSummary(
                str(header.get("id", p.stem)), str(p), float(header.get("started", 0.0)),
                float(end_ev.get("finished", 0.0)) if end_ev else 0.0, str(header.get("cwd", "")),
                int(header.get("count", ok_cnt + fail_cnt)), ok_cnt, fail_cnt, undone,
                end_ev is None, len(begun - resolved), header.get("rule") or {}))
        if len(summaries) >= limit:
            break
    summaries.sort(key=lambda b: b.started, reverse=True)
    return summaries


def undo_batch(batch_id, log_dir=None, store=None, on_progress=None, cancel_event=None):
    """按批次日志反向撤销（含 FAT32 2s mtime 容差校验、环中转与 Store 同步）。"""
    target = Path(log_dir) if log_dir is not None else (DATA_DIR / "rename")
    log_path = target / ("%s.jsonl" % batch_id)
    res = UndoResult(batch_id=batch_id)
    if not log_path.is_file():
        res.error = u"找不到批次日志：%s" % batch_id
        return res

    done_items = []
    try:
        with open(str(log_path), "r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    try:
                        ev = json.loads(line)
                        if ev.get("t") == "done":
                            done_items.append(ev)
                    except ValueError:
                        pass
    except OSError as exc:
        res.error = u"读取批次日志失败：%s" % exc
        return res

    valid_by_parent = {}  # type: Dict[str, List[Tuple[str, str, Dict[str, Any]]]]
    for ev in reversed(done_items):
        cur_p, orig_p = ev["dst"], ev["src"]
        if not os.path.lexists(cur_p):
            res.missing_count += 1
            res.details.append({"src": cur_p, "dst": orig_p, "status": "missing"})
            continue
        try:
            st = os.lstat(cur_p)
        except OSError as exc:
            res.fail_count += 1
            res.details.append({"src": cur_p, "dst": orig_p, "status": "fail", "msg": str(exc)})
            continue
        if int(st.st_size) != int(ev.get("size", -1)) or abs(
                float(st.st_mtime) - float(ev.get("mtime", 0.0))) > MTIME_TOLERANCE_SEC:
            res.modified_count += 1
            res.details.append({"src": cur_p, "dst": orig_p, "status": "modified"})
            continue
        valid_by_parent.setdefault(os.path.dirname(cur_p), []).append((cur_p, orig_p, ev))

    store_pairs, done_idx = [], 0
    total = sum(len(v) for v in valid_by_parent.values())
    for parent, entries in valid_by_parent.items():
        if cancel_event is not None and cancel_event.is_set():
            break
        ci = is_case_insensitive_fs(parent)
        moving = {norm_key(s, ci) for s, _, _ in entries}
        safe = []
        for cur_p, orig_p, ev in entries:
            if norm_key(orig_p, ci) != norm_key(cur_p, ci) and norm_key(orig_p, ci) not in moving and os.path.lexists(orig_p):
                res.conflict_count += 1
                res.details.append({"src": cur_p, "dst": orig_p, "status": "conflict"})
            else:
                safe.append((cur_p, orig_p, ev))
        chains, cycles = plan_dir_components(safe, ci)
        for chain in chains:
            for cur_p, orig_p, _ in chain:
                if cancel_event is not None and cancel_event.is_set():
                    break
                done_idx += 1
                try:
                    safe_rename(cur_p, orig_p)
                    res.restored_count += 1
                    store_pairs.append((cur_p, orig_p))
                except OSError as exc:
                    res.fail_count += 1
                    res.details.append({"src": cur_p, "dst": orig_p, "status": "fail", "msg": str(exc)})
                if on_progress is not None:
                    on_progress(done_idx, total)
        for cyc in cycles:
            if cancel_event is not None and cancel_event.is_set():
                break
            try:
                store_pairs.extend(run_cycle_renames(parent, cyc))
                res.restored_count += len(cyc)
            except OSError as exc:
                res.fail_count += len(cyc)
                res.details.append({"src": cyc[0][0], "dst": cyc[0][1], "status": "fail", "msg": str(exc)})
            done_idx += len(cyc)
            if on_progress is not None:
                on_progress(done_idx, total)

    if store is not None and store_pairs:
        res.index_updated = max(0, store.update_paths(store_pairs))
    try:
        with open(str(log_path), "a", encoding="utf-8") as fh:
            write_jsonl(fh, {"t": "undo", "finished": time.time(), "restored": res.restored_count,
                             "missing": res.missing_count, "modified": res.modified_count,
                             "conflict": res.conflict_count, "fail": res.fail_count}, sync=True)
    except OSError:
        pass
    return res
