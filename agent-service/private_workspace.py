"""Bounded single-owner generated-text workspace.

Logical paths only; no host file access, shell, binary import, upload, or
billing database. Disabled unless the operator explicitly opts in. Volatile:
restart loses data in default mode. An opt-in dedicated encrypted PostgreSQL
backend is available. Do not use for credentials or confidential files.
The validation rules are adapted from public_workspace.py at 5b50330.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
import math
import os
from pathlib import PurePosixPath
import re
from threading import RLock
from uuid import uuid4

MAX_FILE = 16 * 1024
MAX_TOTAL = 512 * 1024
MAX_FILES = 32
TEXT = frozenset({".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".jsx",
                  ".tsx", ".html", ".css", ".xml", ".yaml", ".yml", ".sql",
                  ".toml", ".kt", ".java", ".rs", ".go"})
BINARY = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx", ".pptx"})
SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}\Z")
SENSITIVE = re.compile(r"(?i)secret|credential|password|private[-_]?key|keystore|(^|[._-])env($|[._-])")
SECRET_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:github_pat_|gh[pousr]_|sk-(?:proj-|live-|test-)?|sb_secret_|AKIA)[A-Za-z0-9_-]{16,}|"
    r"(?i:\b(?:password|api[_-]?key|client[_-]?secret|access[_-]?token|refresh[_-]?token)"
    r"\s*[:=]\s*['\"])[^'\"\n]{12,}['\"]"
)
def validate_path(path):
    if not isinstance(path, str) or not 1 <= len(path) <= 240:
        raise ValueError("Use a bounded relative workspace path.")
    parts = path.split("/")
    if len(parts) > 8 or any(not SEGMENT.fullmatch(p) or p.endswith(".")
                            or SENSITIVE.search(p) for p in parts):
        raise ValueError("Protected or invalid workspace path.")
    suffix = PurePosixPath(path).suffix.lower()
    if suffix not in TEXT | BINARY:
        raise ValueError("Unsupported file type.")
    return suffix


def text_content(data):
    text = data.decode("utf-8")
    if any(ord(c) < 32 and c not in "\t\n\r" for c in text) or "\x7f" in text or SECRET_TEXT.search(text):
        raise ValueError("Protected or unsupported text content.")
    return text


def validate_bytes(path, data):
    suffix = validate_path(path)
    if not isinstance(data, bytes) or len(data) > MAX_FILE:
        raise ValueError("File exceeds sandbox byte limit.")
    if suffix in TEXT:
        text_content(data)
    return suffix



TOOLS = {
    "file_list": set(),
    "file_info": {"path"},
    "file_read": {"path", "offset"},
    "file_create": {"path", "text"},
    "file_write": {"path", "revision", "text"},
    "file_copy": {"path", "revision", "destination"},
    "file_move": {"path", "revision", "destination"},
    "file_search": {"query"},
    "file_append": {"path", "revision", "text"},
    "file_replace": {"path", "revision", "old", "new"},
    "file_read_lines": {"path", "start_line", "count"},
    "file_text_stats": {"path"},
    "file_diff": {"path", "other_path"},
    "file_csv_profile": {"path", "delimiter"},
    "file_json_profile": {"path"},
}


def _path(path):
    if validate_path(path) not in TEXT:
        raise ValueError("Generated text/code files only.")
    return path


def _encode(path, text):
    _path(path)
    if not isinstance(text, str) or len(text) > MAX_FILE:
        raise ValueError("Invalid or oversized text.")
    data = text.encode("utf-8")
    if len(data) > MAX_FILE:
        raise ValueError("File exceeds byte limit.")
    text_content(data)
    return data


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member.")
        result[key] = value
    return result


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("Non-finite JSON number.")
    return parsed


def _reject_constant(_):
    raise ValueError("Non-standard JSON constant.")


def _json_profile(value):
    try:
        root = json.loads(value, object_pairs_hook=_unique_json_object,
                          parse_float=_finite_float, parse_constant=_reject_constant)
    except RecursionError:
        raise ValueError("JSON nesting limit reached.") from None
    counts = {name: 0 for name in ("object", "array", "string", "number", "boolean", "null")}
    stack = [(root, 0)]
    max_depth = 0
    while stack:
        item, depth = stack.pop()
        if depth > 64:
            raise ValueError("JSON nesting limit reached.")
        max_depth = max(max_depth, depth)
        if isinstance(item, dict):
            kind = "object"
            stack.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            kind = "array"
            stack.extend((v, depth + 1) for v in item)
        elif isinstance(item, str):
            kind = "string"
        elif isinstance(item, bool):
            kind = "boolean"
        elif item is None:
            kind = "null"
        else:
            kind = "number"
        counts[kind] += 1
        if depth == 0:
            root_type = kind
    return {"root_type": root_type, "max_depth": max_depth, "nodes": sum(counts.values()),
            "types": counts}


def _csv_profile(value, delimiter):
    if delimiter not in (",", ";", "\t"):
        raise ValueError("Use comma, semicolon or tab.")
    rows = cells = empty_cells = max_columns = 0
    min_columns = None
    try:
        for row in csv.reader(io.StringIO(value, newline=""), delimiter=delimiter, strict=True):
            rows += 1
            width = len(row)
            if rows > 512 or width > 128:
                raise ValueError("CSV analysis limit reached.")
            cells += width
            empty_cells += sum(cell == "" for cell in row)
            max_columns = max(max_columns, width)
            min_columns = width if min_columns is None else min(min_columns, width)
    except csv.Error:
        raise ValueError("Invalid CSV.") from None
    return {"rows": rows, "cells": cells, "empty_cells": empty_cells,
            "min_columns": min_columns or 0, "max_columns": max_columns,
            "rectangular": min_columns is None or min_columns == max_columns}



class PrivateWorkspace:
    def __init__(self):
        self._lock = RLock()
        self._files = {}

    @staticmethod
    def _record(data):
        return str(uuid4()), hashlib.sha256(data).hexdigest(), data

    @staticmethod
    def _meta(path, row):
        return {"path": path, "revision": row[0], "sha256": row[1],
                "size": len(row[2]), "text": True}

    def _file(self, path):
        _path(path)
        row = self._files.get(path)
        if row is None:
            raise ValueError("File unavailable.")
        return row

    def _destination(self, path, excluding=None):
        _path(path)
        if any(other != excluding and
               (other == path or other.startswith(path + "/") or path.startswith(other + "/"))
               for other in self._files):
            raise ValueError("Destination exists or conflicts with a logical directory.")

    def _capacity(self, delta, count):
        if (len(self._files) + count > MAX_FILES or
                sum(len(row[2]) for row in self._files.values()) + delta > MAX_TOTAL):
            raise ValueError("Workspace storage limit reached.")

    def _create(self, path, data):
        self._destination(path)
        self._capacity(len(data), 1)
        row = self._record(data)
        self._files[path] = row
        return self._meta(path, row)

    def _operate(self, name, args):
        if name == "file_list":
            return {"files": [self._meta(path, self._files[path])
                              for path in sorted(self._files)],
                    "storage": "volatile", "max_files": MAX_FILES,
                    "max_bytes": MAX_TOTAL}
        if name == "file_search":
            query = args["query"]
            if (not isinstance(query, str) or not 1 <= len(query) <= 200
                    or any(ord(c) < 32 or ord(c) == 127 for c in query)):
                raise ValueError("Use bounded literal search.")
            matches = []
            for path in sorted(self._files):
                for number, line in enumerate(text_content(self._files[path][2]).splitlines(), 1):
                    if query in line:
                        if len(matches) == 20:
                            return {"matches": matches, "truncated": True}
                        matches.append({"path": path, "line": number, "text": line[:300]})
            return {"matches": matches, "truncated": False}
        path = _path(args["path"])
        if name == "file_create":
            return self._create(path, _encode(path, args["text"]))
        row = self._file(path)
        if name == "file_info":
            return self._meta(path, row)
        if name == "file_text_stats":
            value = text_content(row[2])
            lines = value.splitlines()
            return {**self._meta(path, row), "characters": len(value), "words": len(value.split()),
                    "lines": len(lines), "blank_lines": sum(not line.strip() for line in lines)}
        if name == "file_csv_profile":
            if PurePosixPath(path).suffix.lower() != ".csv":
                raise ValueError("CSV file required.")
            return {**self._meta(path, row), **_csv_profile(text_content(row[2]), args["delimiter"])}
        if name == "file_json_profile":
            if PurePosixPath(path).suffix.lower() != ".json":
                raise ValueError("JSON file required.")
            return {**self._meta(path, row), **_json_profile(text_content(row[2]))}
        if name == "file_diff":
            other_path = _path(args["other_path"])
            other = self._file(other_path)
            left = text_content(row[2]).splitlines(keepends=True)
            right = text_content(other[2]).splitlines(keepends=True)
            if len(left) > 512 or len(right) > 512:
                raise ValueError("Diff exceeds bounded line count.")
            lines = []
            total = 0
            truncated = False
            for line in difflib.unified_diff(left, right, fromfile=path, tofile=other_path, n=2):
                if total + len(line) > 8000:
                    truncated = True
                    break
                lines.append(line)
                total += len(line)
            return {"left": self._meta(path, row), "right": self._meta(other_path, other),
                    "identical": row[2] == other[2], "diff_lines": lines, "truncated": truncated}
        if name == "file_read":
            value = text_content(row[2])
            offset = args["offset"]
            if type(offset) is not int or not 0 <= offset <= len(value):
                raise ValueError("Invalid character offset.")
            end = min(offset + 8000, len(value))
            return {**self._meta(path, row), "text": value[offset:end],
                    "next_offset": end if end < len(value) else None}
        if name == "file_read_lines":
            lines = text_content(row[2]).splitlines(keepends=True)
            start, count = args["start_line"], args["count"]
            if type(start) is not int or type(count) is not int or not 1 <= start <= len(lines)+1 or not 1 <= count <= 200:
                raise ValueError("Invalid line range.")
            selected = []
            size = 0
            for line in lines[start-1:start-1+count]:
                if size + len(line) > 8000:
                    if not selected:
                        raise ValueError("Line exceeds limit; use character-offset read.")
                    break
                selected.append(line)
                size += len(line)
            end = start + len(selected)
            return {**self._meta(path, row), "text": "".join(selected),
                    "line_count": len(lines), "next_line": end if end <= len(lines) else None}
        if not isinstance(args["revision"], str) or args["revision"] != row[0]:
            raise ValueError("File changed; reopen and review its revision.")
        if name in {"file_write", "file_append", "file_replace"}:
            if name == "file_write":
                value = args["text"]
            elif name == "file_append":
                addition = args["text"]
                _encode(path, addition)
                value = text_content(row[2]) + addition
            else:
                old, new = args["old"], args["new"]
                _encode(path, old)
                _encode(path, new)
                value = text_content(row[2])
                if not old or value.count(old) != 1:
                    raise ValueError("Exact unique match required.")
                value = value.replace(old, new, 1)
            data = _encode(path, value)
            self._capacity(len(data) - len(row[2]), 0)
            new = self._record(data)
            self._files[path] = new
            return self._meta(path, new)
        destination = _path(args["destination"])
        if name == "file_copy":
            return self._create(destination, row[2])
        if name == "file_move":
            if destination == path:
                raise ValueError("Choose a new destination.")
            self._destination(destination, excluding=path)
            new = self._record(row[2])
            del self._files[path]
            self._files[destination] = new
            return self._meta(destination, new)
        raise ValueError("Unknown workspace operation.")

    def invoke(self, name, arguments):
        if os.environ.get("NANOU_PRIVATE_WORKSPACE_ENABLED") != "true":
            return {"error": "Private generated-text workspace is disabled."}
        if name not in TOOLS or not isinstance(arguments, dict) or set(arguments) != TOOLS[name]:
            return {"error": "Invalid workspace operation or arguments."}
        try:
            with self._lock:
                mode = os.environ.get("NANOU_PRIVATE_WORKSPACE_STORAGE", "volatile")
                if mode == "postgres":
                    # Import lazily: the dedicated backend reuses the same
                    # bounded logical-path and revision rules.
                    from private_workspace_store import PostgresWorkspaceStore
                    return PostgresWorkspaceStore.from_environment().invoke(name, arguments)
                if mode != "volatile" or any(os.environ.get(k) for k in (
                    "NANOU_PRIVATE_WORKSPACE_DATABASE_URL", "NANOU_PRIVATE_WORKSPACE_ENCRYPTION_KEY"
                )):
                    return {"error": "Invalid private workspace storage configuration."}
                return self._operate(name, arguments)
        except (ValueError, TypeError, UnicodeError):
            return {"error": "Workspace rejected the operation. Check path, text, revision or limits."}
