#!/usr/bin/env python3
"""Validate t3.json against the T3 Code project-file schema.

Mirrors `packages/contracts/src/t3ProjectFile.ts` as shipped in the installed T3 Code build
(schema URL https://t3.codes/schema/t3.json). Stdlib only. Exit code 0 = valid.

Usage: python scripts/validate_t3_json.py [path/to/t3.json]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCHEMA_URL = "https://t3.codes/schema/t3.json"
TOP_KEYS = {
    "$schema", "iconPath", "defaultThreadEnvMode", "worktreeSubmodules",
    "ignoreRepositories", "worktreeLayout", "worktreeSparsePatternsPath", "scripts",
}
SCRIPT_KEYS = {
    "name", "command", "icon", "runOnWorktreeCreate", "runOnSettle", "stopOnSettle",
    "async", "previewUrl", "autoOpenPreview",
}
SCRIPT_BOOLS = {"runOnWorktreeCreate", "runOnSettle", "stopOnSettle", "async", "autoOpenPreview"}
ICONS = {"play", "test", "lint", "configure", "build", "debug"}
ENV_MODES = {"local", "worktree"}
SUBMODULE_MODES = {"recursive", "top-level", "none"}
MAX_PATH, MAX_COMMAND, MAX_SCRIPTS = 512, 4096, 50


def _nonempty(v, maxlen=None) -> bool:
    return isinstance(v, str) and v.strip() != "" and (maxlen is None or len(v) <= maxlen)


def validate(doc: object) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["root must be a JSON object"]
    for k in doc.keys() - TOP_KEYS:
        errs.append(f"unknown top-level key: {k!r}")
    if "$schema" in doc and doc["$schema"] != SCHEMA_URL:
        errs.append(f"$schema should be {SCHEMA_URL!r}")
    for k in ("iconPath", "worktreeSparsePatternsPath"):
        if k in doc and not _nonempty(doc[k], MAX_PATH):
            errs.append(f"{k} must be a non-empty string <= {MAX_PATH} chars")
    if "defaultThreadEnvMode" in doc and doc["defaultThreadEnvMode"] not in ENV_MODES:
        errs.append(f"defaultThreadEnvMode must be one of {sorted(ENV_MODES)}")
    if "worktreeSubmodules" in doc and doc["worktreeSubmodules"] not in SUBMODULE_MODES:
        errs.append(f"worktreeSubmodules must be one of {sorted(SUBMODULE_MODES)}")
    if "ignoreRepositories" in doc:
        v = doc["ignoreRepositories"]
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            errs.append("ignoreRepositories must be an array of strings")
    if "worktreeLayout" in doc:
        wl = doc["worktreeLayout"]
        if not isinstance(wl, dict) or not _nonempty(wl.get("create"), MAX_COMMAND):
            errs.append("worktreeLayout.create is required and must be a non-empty string")
        elif set(wl) - {"create", "remove"}:
            errs.append(f"unknown worktreeLayout keys: {sorted(set(wl) - {'create', 'remove'})}")
        elif "remove" in wl and not _nonempty(wl["remove"], MAX_COMMAND):
            errs.append("worktreeLayout.remove must be a non-empty string")
    if "scripts" in doc:
        scripts = doc["scripts"]
        if not isinstance(scripts, list):
            errs.append("scripts must be an array")
        else:
            if len(scripts) > MAX_SCRIPTS:
                errs.append(f"scripts: at most {MAX_SCRIPTS} entries")
            for i, s in enumerate(scripts):
                p = f"scripts[{i}]"
                if not isinstance(s, dict):
                    errs.append(f"{p} must be an object")
                    continue
                for k in s.keys() - SCRIPT_KEYS:
                    errs.append(f"{p}: unknown key {k!r}")
                if not _nonempty(s.get("name")):
                    errs.append(f"{p}.name is required (non-empty string)")
                if not _nonempty(s.get("command")):
                    errs.append(f"{p}.command is required (non-empty string)")
                if "icon" in s and s["icon"] not in ICONS:
                    errs.append(f"{p}.icon must be one of {sorted(ICONS)}")
                for b in SCRIPT_BOOLS & s.keys():
                    if not isinstance(s[b], bool):
                        errs.append(f"{p}.{b} must be a boolean")
                if "previewUrl" in s and not _nonempty(s["previewUrl"]):
                    errs.append(f"{p}.previewUrl must be a non-empty string")
                if "async" in s and not s.get("runOnWorktreeCreate"):
                    errs.append(f"{p}.async only applies to runOnWorktreeCreate scripts (warning)")
    return errs


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "t3.json")
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"FAIL {path}: {e}")
        return 1
    errs = validate(doc)
    for e in errs:
        print(f"FAIL {path}: {e}")
    if not errs:
        print(f"OK {path}: valid T3 project file")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
