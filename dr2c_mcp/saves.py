"""Save snapshot / restore helpers (Python port of the workspace tools)."""

from __future__ import annotations

import hashlib
import os
import shutil
import time

from . import config


def _game_running():
    from . import win32
    return win32.find_game_window() is not None


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _default_backup_root():
    return os.environ.get("DR2C_BACKUP_DIR") or os.path.join(config.ARTIFACTS, "backups")


def _clean_tag(tag):
    if not tag:
        return "manual-" + time.strftime("%Y%m%d-%H%M%S")
    return "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in tag)


def _save_files():
    if not os.path.isdir(config.SAVE_DIR):
        return []
    files = []
    for root, _dirs, names in os.walk(config.SAVE_DIR):
        for name in names:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, config.SAVE_DIR)
            # Do not snapshot the probe module / probe output we create.
            if rel == "mcp_probe.df" or os.path.basename(rel).startswith("mcp_"):
                continue
            files.append((path, rel))
    files.sort(key=lambda item: item[1])
    return files


def backup(tag=None, dest_dir=None, force=False):
    """Snapshot the save folder and write SHA256 sidecars. Returns a summary."""
    root = dest_dir or _default_backup_root()
    tag = _clean_tag(tag)
    dest = os.path.join(root, tag)
    if os.path.isdir(dest) and not force and os.listdir(dest):
        raise RuntimeError("snapshot already exists: %s (use force=true)" % dest)
    if not os.path.isdir(config.SAVE_DIR):
        raise RuntimeError("save folder not found: %s" % config.SAVE_DIR)

    os.makedirs(dest, exist_ok=True)
    files = _save_files()
    lines = []
    total = 0
    for source, rel in files:
        target = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)
        digest = _sha256(target)
        total += os.path.getsize(target)
        lines.append("%s  %s" % (digest, rel.replace("\\", "/")))

    hash_file = os.path.join(root, "hashes-%s.txt" % tag)
    with open(hash_file, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + ("\n" if lines else ""))

    meta_file = os.path.join(root, "meta-%s.txt" % tag)
    meta = [
        "tag=" + tag,
        "time=" + time.strftime("%Y-%m-%d %H:%M:%S"),
        "source=" + config.SAVE_DIR,
        "files=%d" % len(files),
        "bytes=%d" % total,
    ]
    with open(meta_file, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(meta) + "\n")

    return {
        "ok": True,
        "tag": tag,
        "snapshot": dest,
        "hashes": hash_file,
        "meta": meta_file,
        "files": len(files),
        "bytes": total,
        "game_running": _game_running(),
    }


def list_backups(dest_dir=None):
    root = dest_dir or _default_backup_root()
    if not os.path.isdir(root):
        return {"ok": True, "root": root, "snapshots": []}
    snapshots = []
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if not os.path.isdir(path) or name.startswith("."):
            continue
        meta = {}
        meta_path = os.path.join(root, "meta-%s.txt" % name)
        if os.path.isfile(meta_path):
            with open(meta_path, "r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if "=" in line:
                        key, value = line.strip().split("=", 1)
                        meta[key] = value
        snapshots.append({"tag": name, "path": path, "meta": meta})
    return {"ok": True, "root": root, "snapshots": snapshots}


def _verify(snapshot, hash_file):
    problems = []
    if not os.path.isfile(hash_file):
        return problems
    with open(hash_file, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or "  " not in line:
                continue
            digest, rel = line.split("  ", 1)
            path = os.path.join(snapshot, rel.replace("/", os.sep))
            if not os.path.isfile(path):
                problems.append("missing: " + rel)
                continue
            if _sha256(path) != digest:
                problems.append("hash mismatch: " + rel)
    return problems


def resolve_snapshot(name, dest_dir=None):
    """Accept a snapshot directory or a backup tag as printed by list_backups()."""
    if os.path.isdir(name):
        return os.path.abspath(name)
    root = dest_dir or _default_backup_root()
    candidate = os.path.join(root, _clean_tag(name))
    if os.path.isdir(candidate):
        return candidate
    raise RuntimeError("snapshot not found: %s (tried %s)" % (name, candidate))


def restore(snapshot, force=False, mirror=False):
    """Restore a snapshot (path or tag). Refuses while the game is running."""
    snapshot = resolve_snapshot(snapshot)
    if not os.path.isdir(snapshot):
        raise RuntimeError("snapshot not found: %s" % snapshot)
    if _game_running():
        raise RuntimeError("DR2C is running; close the game before restoring saves")

    snapshot = os.path.abspath(snapshot)
    parent = os.path.dirname(snapshot)
    tag = os.path.basename(snapshot)
    hash_file = os.path.join(parent, "hashes-%s.txt" % tag)
    problems = _verify(snapshot, hash_file)
    if problems and not force:
        raise RuntimeError("snapshot verification failed: " + "; ".join(problems[:5]))

    backup_names = []
    for root, _dirs, names in os.walk(snapshot):
        for name in names:
            rel = os.path.relpath(os.path.join(root, name), snapshot)
            backup_names.append(rel)
    current_names = []
    if os.path.isdir(config.SAVE_DIR):
        for root, _dirs, names in os.walk(config.SAVE_DIR):
            for name in names:
                rel = os.path.relpath(os.path.join(root, name), config.SAVE_DIR)
                if os.path.basename(rel).startswith("mcp_"):
                    continue
                current_names.append(rel)
    extras = [rel for rel in current_names if rel not in backup_names]

    os.makedirs(config.SAVE_DIR, exist_ok=True)
    for rel in backup_names:
        source = os.path.join(snapshot, rel)
        target = os.path.join(config.SAVE_DIR, rel)
        os.makedirs(os.path.dirname(target) or config.SAVE_DIR, exist_ok=True)
        shutil.copy2(source, target)

    removed = []
    if mirror:
        for rel in extras:
            target = os.path.join(config.SAVE_DIR, rel)
            if os.path.isfile(target):
                os.remove(target)
                removed.append(rel)

    log_path = os.path.join(parent, "restore-" + time.strftime("%Y%m%d-%H%M%S") + ".log")
    with open(log_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join([
            "time=" + time.strftime("%Y-%m-%d %H:%M:%S"),
            "snapshot=" + snapshot,
            "target=" + config.SAVE_DIR,
            "files=%d" % len(backup_names),
            "mirror=%s" % bool(mirror),
            "removed=" + ";".join(removed),
        ]) + "\n")

    return {
        "ok": True,
        "snapshot": snapshot,
        "files": len(backup_names),
        "verified": not problems,
        "problems": problems,
        "extras": extras,
        "removed": removed,
        "log": log_path,
    }
