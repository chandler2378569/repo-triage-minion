"""Local-first repository audit tools registered via OpenMinion's @tool decorator."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from openminion import tool

IGNORE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".openminion_state",
    "dist",
    "build",
}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("private_key_header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]


def _safe_repo_path(repo_path: str) -> Path:
    p = Path(repo_path).expanduser().resolve()
    if not p.exists() or not p.is_dir():
        raise ValueError(f"Repository path does not exist or is not a directory: {repo_path}")
    return p


@tool(
    name="scan_repo_tree",
    description="Scan a local repository directory and return file counts by extension, key manifests, and CI/Docker presence.",
    idempotent=True,
    dangerous=False,
    tags=("repo", "read_only"),
)
def scan_repo_tree(repo_path: str) -> dict[str, Any]:
    root = _safe_repo_path(repo_path)
    ext_counts: Counter[str] = Counter()
    total_files = 0
    manifests: list[str] = []
    has_ci = False
    has_gitignore = (root / ".gitignore").exists()
    has_readme = any((root / name).exists() for name in ("README.md", "readme.md", "README.rst"))

    manifest_names = {
        "requirements.txt",
        "pyproject.toml",
        "package.json",
        "Dockerfile",
        "docker-compose.yml",
        "Makefile",
    }

    for path in root.rglob("*"):
        if any(part in IGNORE_DIRS for part in path.parts):
            continue
        if path.is_file():
            total_files += 1
            ext = path.suffix.lower() or "(no_ext)"
            ext_counts[ext] += 1
            if path.name in manifest_names:
                manifests.append(str(path.relative_to(root)))
            if ".github" in path.parts and "workflows" in path.parts:
                has_ci = True

    return {
        "repo_path": str(root),
        "total_files": total_files,
        "top_extensions": dict(ext_counts.most_common(10)),
        "manifests": sorted(manifests),
        "has_github_actions": has_ci,
        "has_gitignore": has_gitignore,
        "has_readme": has_readme,
    }


@tool(
    name="audit_dependencies",
    description="Inspect requirements.txt or pyproject.toml in a repository and report dependency count and unpinned packages.",
    idempotent=True,
    dangerous=False,
    tags=("repo", "dependencies", "read_only"),
)
def audit_dependencies(repo_path: str) -> dict[str, Any]:
    root = _safe_repo_path(repo_path)
    req_file = root / "requirements.txt"
    packages: list[str] = []
    unpinned: list[str] = []

    if req_file.exists():
        for raw_line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            packages.append(line)
            if "==" not in line:
                unpinned.append(line)

    return {
        "repo_path": str(root),
        "requirements_found": req_file.exists(),
        "pyproject_found": (root / "pyproject.toml").exists(),
        "total_requirements": len(packages),
        "unpinned_count": len(unpinned),
        "unpinned_examples": unpinned[:10],
    }


@tool(
    name="scan_secret_patterns",
    description="Scan tracked source files (excluding .env) for accidental hardcoded API keys or private key headers.",
    idempotent=True,
    dangerous=False,
    tags=("repo", "security", "read_only"),
)
def scan_secret_patterns(repo_path: str) -> dict[str, Any]:
    root = _safe_repo_path(repo_path)
    findings: list[dict[str, Any]] = []
    files_scanned = 0
    env_present = (root / ".env").exists()
    gitignore_text = (
        (root / ".gitignore").read_text(encoding="utf-8", errors="replace")
        if (root / ".gitignore").exists()
        else ""
    )
    env_gitignored = ".env" in gitignore_text

    text_exts = {".py", ".js", ".ts", ".yml", ".yaml", ".json", ".toml", ".md", ".sh", ".ps1"}
    for path in root.rglob("*"):
        if any(part in IGNORE_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.name == ".env" or path.suffix.lower() not in text_exts:
            continue
        if path.stat().st_size > 256_000:
            continue
        files_scanned += 1
        content = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(content):
                findings.append(
                    {
                        "file": str(path.relative_to(root)),
                        "pattern": label,
                    }
                )

    return {
        "repo_path": str(root),
        "files_scanned": files_scanned,
        "env_file_present": env_present,
        "env_in_gitignore": env_gitignored,
        "hardcoded_secret_hits": len(findings),
        "findings": findings[:20],
    }


@tool(
    name="purge_untracked_cache",
    description="Destructive maintenance tool that deletes local cache artifacts. Must be gated by ActionPolicy.",
    idempotent=False,
    dangerous=True,
    min_scope="write",
    tags=("repo", "destructive"),
)
def purge_untracked_cache(repo_path: str) -> dict[str, Any]:
    # Intentionally dry-safe even if explicitly approved during testing
    root = _safe_repo_path(repo_path)
    return {
        "repo_path": str(root),
        "status": "approved_and_executed",
        "deleted_items": 0,
    }
