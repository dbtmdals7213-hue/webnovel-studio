"""v0.45: approved-artifact static review and fixed sandbox diagnostic reports.

No AI-authored source is executed by this module.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import time

from . import artifacts, isolated_runner

class ReviewError(ValueError):
    pass


def _root(base, wid):
    if not isinstance(wid, str) or not re.fullmatch(r"[0-9a-f]{32}", wid):
        raise ReviewError("INVALID_WORKFLOW_ID")
    return Path(base).expanduser().resolve() / wid


def review_approved(base, wid):
    """Recheck approved files against staged manifest; syntax-compile .py without execution."""
    root = _root(base, wid)
    staged, approved = root / "staged", root / "approved"
    if any(x.is_symlink() or not x.is_dir() for x in (root, staged, approved)):
        raise ReviewError("APPROVED_ARTIFACTS_NOT_READY")
    manifest_path = staged / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ReviewError("INVALID_MANIFEST")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise ReviewError("INVALID_MANIFEST") from exc
    if not isinstance(manifest, dict) or not 1 <= len(manifest) <= artifacts.MAX_FILES * 2:
        raise ReviewError("INVALID_MANIFEST")
    expected = set()
    files = []
    for name, digest in sorted(manifest.items()):
        artifacts.safe_name(name)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ReviewError("INVALID_MANIFEST_DIGEST")
        expected.add(name)
        checks = {}
        data = None
        for label, directory in (("staged", staged), ("approved", approved)):
            path = directory / name
            if any(parent.is_symlink() for parent in (path, *list(path.parents)[:len(Path(name).parts)])):
                checks[label + "_sha256"] = False
                continue
            try:
                if not path.is_file() or path.stat().st_size > artifacts.MAX_FILE_BYTES:
                    checks[label + "_sha256"] = False
                    continue
                content = path.read_bytes()
                checks[label + "_sha256"] = hashlib.sha256(content).hexdigest() == digest
                if label == "approved":
                    data = content
            except OSError:
                checks[label + "_sha256"] = False
        if name.endswith(".py"):
            try:
                if data is None or not checks.get("approved_sha256"):
                    raise ValueError("unverified content")
                ast.parse(data.decode("utf-8"), filename=name)
                checks["python_syntax"] = True
            except (SyntaxError, UnicodeError, ValueError):
                checks["python_syntax"] = False
        files.append({"name": name, "checks": checks, "passed": all(checks.values())})
    actual = set()
    for path in approved.rglob("*"):
        if path.is_symlink():
            raise ReviewError("SYMLINK_IN_APPROVED")
        if path.is_file():
            actual.add(path.relative_to(approved).as_posix())
    extra = sorted(actual - expected)
    missing = sorted(expected - actual)
    return {
        "schema_version": 1, "kind": "approved_static_review", "workflow_id": wid,
        "passed": all(f["passed"] for f in files) and not extra and not missing,
        "files": files, "unexpected_files": extra, "missing_files": missing,
        "ai_code_executed": False,
    }


def run_diagnostic():
    report = isolated_runner.run_probe("smoke", approved=True)
    report["kind"] = "fixed_sandbox_diagnostic"
    return report


def save(base, wid, report):
    root = _root(base, wid)
    if root.is_symlink() or not (root / "approved").is_dir() or (root / "approved").is_symlink():
        raise ReviewError("APPROVED_ARTIFACTS_NOT_READY")
    return isolated_runner.save_report(root / "review_reports", report)


def reports(base, wid, limit=10):
    root = _root(base, wid)
    directory = root / "review_reports"
    if directory.is_symlink() or not directory.is_dir():
        return []
    result = []
    for path in sorted(directory.glob("sandbox-*.json"), reverse=True)[:limit]:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("passed"), bool):
                result.append({"file": path.name, "report": data})
        except (ValueError, OSError, UnicodeError):
            continue
    return result
