#!/usr/bin/env python3

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PRIVATE_WORK_TOKEN = "/".join(("docs", "work"))
PRIVATE_MARKER_TOKEN = ".weft-" + "dev"

PROJECTION_ALLOWED_SERVICES = frozenset({"payee_identity", "transaction_allocations"})
PROJECTION_FORBIDDEN_CALLS = frozenset({
    "add", "add_all", "delete", "commit", "flush", "merge",
    "bulk_insert_mappings", "bulk_save_objects", "bulk_update_mappings",
})
SQLALCHEMY_WRITE_FUNCS = frozenset({"insert", "update", "delete"})
ROUTER_FORBIDDEN_DB_ATTRS = frozenset({
    "add", "add_all", "delete", "commit", "execute", "merge", "get", "scalar", "scalars", "query",
})

SHARED_AGENTS_SECTIONS = (
    "## Read and work within the boundary",
    "## Saved data",
    "## Code ownership",
    "## Writing style",
    "## Verification and automated tests",
    "## Comments and docstrings",
)
SHARED_AGENTS_MARKERS = (
    "backend/app/services/ledger_projection.py",
    "LIFECYCLE_RULE_VERSION",
    "Default: no new automated tests.",
    "Default: none.",
)

SKIP_WALK_DIRS = frozenset({
    ".git", ".venv", "node_modules", "data", "__pycache__", ".ruff_cache", ".mypy_cache",
})


def _parse_python(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _resolved_imports(tree: ast.AST, module_parts: tuple[str, ...]) -> list[tuple[int, str]]:
    results: list[tuple[int, str]] = []
    package_parts = module_parts[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                results.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                up = node.level - 1
                base = package_parts[: len(package_parts) - up] if up else package_parts
                prefix = ".".join((*base, node.module)) if node.module else ".".join(base)
            else:
                prefix = node.module or ""
            has_star = any(alias.name == "*" for alias in node.names)
            if has_star and prefix:
                results.append((node.lineno, prefix))
            for alias in node.names:
                if alias.name == "*":
                    continue
                target = f"{prefix}.{alias.name}" if prefix else alias.name
                results.append((node.lineno, target))
    return results


def _session_param_names(tree: ast.AST) -> set[str]:
    names = {"db", "session"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                if isinstance(arg.annotation, ast.Name) and arg.annotation.id == "Session":
                    names.add(arg.arg)
                elif isinstance(arg.annotation, ast.Attribute) and arg.annotation.attr == "Session":
                    names.add(arg.arg)
    return names


def check_ledger_projection_readonly(errors: list[str]) -> None:
    path = ROOT / "backend/app/services/ledger_projection.py"
    tree = _parse_python(path)
    rel = path.relative_to(ROOT)
    session_names = _session_param_names(tree)

    for lineno, target in _resolved_imports(tree, ("app", "services", "ledger_projection")):
        if target == "app.routers" or target.startswith("app.routers."):
            errors.append(f"{rel}:{lineno}: ledger_projection must not import routers ({target})")
        elif target == "app.services":
            errors.append(f"{rel}:{lineno}: ledger_projection must import allowed service modules explicitly")
        elif target.startswith("app.services."):
            sub = target.removeprefix("app.services.").split(".", 1)[0]
            if sub not in PROJECTION_ALLOWED_SERVICES:
                errors.append(
                    f"{rel}:{lineno}: ledger_projection must not import service '{sub}' "
                    f"(allowed: {sorted(PROJECTION_ALLOWED_SERVICES)})"
                )
        elif target == "sqlalchemy" or (
            target.startswith("sqlalchemy.") and target.rsplit(".", 1)[-1] in SQLALCHEMY_WRITE_FUNCS
        ):
            errors.append(f"{rel}:{lineno}: ledger_projection must not import write SQL ({target})")

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in PROJECTION_FORBIDDEN_CALLS:
                if isinstance(node.func.value, ast.Name) and node.func.value.id in session_names:
                    errors.append(
                        f"{rel}:{node.lineno}: ledger_projection must not call "
                        f"{node.func.value.id}.{node.func.attr}()"
                    )
                elif node.func.attr in {"commit", "flush", "add_all", "merge"}:
                    errors.append(f"{rel}:{node.lineno}: ledger_projection must not call .{node.func.attr}()")


def check_routers_no_direct_db_writes(errors: list[str]) -> None:
    routers_dir = ROOT / "backend/app/routers"
    for path in sorted(routers_dir.glob("*.py")):
        tree = _parse_python(path)
        rel = path.relative_to(ROOT)
        module_parts = ("app", "routers", path.stem)
        session_names = _session_param_names(tree)

        for lineno, target in _resolved_imports(tree, module_parts):
            if target.startswith("sqlalchemy.") and target.rsplit(".", 1)[-1] in SQLALCHEMY_WRITE_FUNCS:
                errors.append(f"{rel}:{lineno}: router must not import SQLAlchemy write helper ({target})")

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if (
                    isinstance(node.func.value, ast.Name)
                    and node.func.value.id in session_names
                    and node.func.attr in ROUTER_FORBIDDEN_DB_ATTRS
                ):
                    errors.append(
                        f"{rel}:{node.lineno}: router must not call {node.func.value.id}.{node.func.attr}() directly"
                    )


def check_rule_regex_isolation(errors: list[str]) -> None:
    path = ROOT / "backend/app/services/rule_regex.py"
    tree = _parse_python(path)
    rel = path.relative_to(ROOT)

    for lineno, target in _resolved_imports(tree, ("app", "services", "rule_regex")):
        top = target.split(".", 1)[0]
        if top not in sys.stdlib_module_names or top == "importlib":
            errors.append(f"{rel}:{lineno}: rule_regex must import stdlib only (found '{target}')")

    popen_found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            is_popen = (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "Popen")
                or (isinstance(node.func, ast.Name) and node.func.id == "Popen")
            )
            if is_popen:
                popen_found = True
                env_kw = next((kw for kw in node.keywords if kw.arg == "env"), None)
                if env_kw is None or not (isinstance(env_kw.value, ast.Dict) and len(env_kw.value.keys) == 0):
                    errors.append(f"{rel}:{node.lineno}: rule_regex Popen must pass env={{}}")
    if not popen_found:
        errors.append(f"{rel}: expected isolated subprocess.Popen call in rule_regex.py")


def check_single_process_runtime(errors: list[str]) -> None:
    launch_files = [
        ROOT / "weft",
        ROOT / "scripts/run-local.sh",
        ROOT / "scripts/dev-local.sh",
    ]
    worker_re = re.compile(r"(?:--workers\b|\bworkers\s*=)")
    for path in launch_files:
        rel = path.relative_to(ROOT)
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            if worker_re.search(line):
                errors.append(f"{rel}:{lineno}: single-process runtime forbids worker flags ({line.strip()})")


def _strip_ts_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), source, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", source)


def check_frontend_boundaries(errors: list[str]) -> None:
    src_dir = ROOT / "frontend/src"
    fetch_re = re.compile(r"(?:(?<![.\w$])|\b(?:window|globalThis|self)\.)fetch\s*\(")
    browser_dialog_re = re.compile(r"\bwindow\.(?:confirm|alert|prompt)\s*\(")
    native_dialog_re = re.compile(r"<dialog\b")
    overlay_class_re = re.compile(r"\bbp-overlay\b")

    for path in sorted(src_dir.rglob("*")):
        if path.suffix not in {".ts", ".tsx"} or not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        cleaned = _strip_ts_comments(path.read_text(encoding="utf-8"))
        for lineno, line in enumerate(cleaned.splitlines(), 1):
            if rel != "frontend/src/api/client.ts" and fetch_re.search(line):
                errors.append(f"{rel}:{lineno}: raw fetch() is restricted to frontend/src/api/client.ts")
            if browser_dialog_re.search(line):
                errors.append(f"{rel}:{lineno}: browser native confirm/alert/prompt is forbidden")
            if native_dialog_re.search(line):
                errors.append(f"{rel}:{lineno}: native <dialog> is forbidden; use Modal")
            if rel != "frontend/src/components/Modal.tsx" and overlay_class_re.search(line):
                errors.append(f"{rel}:{lineno}: modal overlay shells are restricted to frontend/src/components/Modal.tsx")


def _slugify_heading(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = text.replace("*", "").strip().lower()
    out: list[str] = []
    for ch in text:
        if ch.isalnum() or ch in {" ", "-", "_"}:
            out.append("-" if ch == " " else ch)
    return "".join(out)


def _heading_anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if not match:
            continue
        slug = _slugify_heading(match.group(1))
        count = counts.get(slug, 0)
        counts[slug] = count + 1
        anchors.add(slug if count == 0 else f"{slug}-{count}")
    return anchors


def _strip_code_from_markdown(text: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        lines.append((lineno, re.sub(r"`[^`]*`", "", line)))
    return lines


def check_docs_and_public_boundary(errors: list[str]) -> None:
    is_private = (ROOT / PRIVATE_MARKER_TOKEN).exists()
    private_paths = {
        PRIVATE_WORK_TOKEN,
        PRIVATE_MARKER_TOKEN,
        ".github/workflows/release.yml",
    }
    if is_private:
        private_paths.add("AGENTS.md")

    def is_private_rel(rel: str) -> bool:
        return any(rel == item or rel.startswith(f"{item}/") for item in private_paths)

    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_WALK_DIRS for part in path.parts):
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("frontend/dist/", "backend/app/static/")) or is_private_rel(rel):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if PRIVATE_WORK_TOKEN in content:
            errors.append(f"{rel}: public-facing file must not reference {PRIVATE_WORK_TOKEN}")
        if path.suffix == ".md" and PRIVATE_MARKER_TOKEN in content:
            errors.append(f"{rel}: public-facing doc must not reference {PRIVATE_MARKER_TOKEN}")

    public_docs: list[Path] = []
    for name in ("README.md", "CONTRIBUTING.md", "SECURITY.md", "THIRD_PARTY_NOTICES.md", "AGENTS.md"):
        candidate = ROOT / name
        if candidate.is_file():
            public_docs.append(candidate)
    public_agents = ROOT / ".github/public/AGENTS.md"
    if public_agents.is_file():
        public_docs.append(public_agents)
    docs_dir = ROOT / "docs"
    if docs_dir.is_dir():
        for md in sorted(docs_dir.rglob("*.md")):
            rel = md.relative_to(ROOT).as_posix()
            if not rel.startswith(f"{PRIVATE_WORK_TOKEN}/"):
                public_docs.append(md)

    anchor_cache: dict[Path, set[str]] = {}
    link_re = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")

    for doc in public_docs:
        rel_doc = doc.relative_to(ROOT).as_posix()
        # .github/public/AGENTS.md is copied to repo root during release assembly.
        link_base = ROOT if rel_doc == ".github/public/AGENTS.md" else doc.parent
        for lineno, line in _strip_code_from_markdown(doc.read_text(encoding="utf-8")):
            for match in link_re.finditer(line):
                raw_target = match.group(1)
                if raw_target.startswith(("http://", "https://", "mailto:")):
                    continue
                target_path_str, _, anchor = raw_target.partition("#")
                resolved_root = ROOT.resolve()
                target_path = doc.resolve() if not target_path_str else (link_base / target_path_str).resolve()
                if (
                    not target_path.is_relative_to(resolved_root)
                    or not target_path.exists()
                    or (
                        (rel_doc != "AGENTS.md" or not is_private)
                        and target_path.is_relative_to(resolved_root / PRIVATE_WORK_TOKEN)
                    )
                ):
                    errors.append(f"{rel_doc}:{lineno}: broken local link target '{raw_target}'")
                    continue
                if anchor:
                    if target_path.suffix != ".md":
                        continue
                    anchors = anchor_cache.setdefault(target_path, _heading_anchors(target_path))
                    if anchor not in anchors:
                        errors.append(
                            f"{rel_doc}:{lineno}: broken heading anchor '#{anchor}' "
                            f"in '{target_path.relative_to(resolved_root).as_posix()}'"
                        )

    if public_agents.is_file() and (ROOT / "AGENTS.md").is_file():
        private_text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        public_text = public_agents.read_text(encoding="utf-8")
        for heading in SHARED_AGENTS_SECTIONS:
            if heading not in private_text:
                errors.append(f"AGENTS.md: missing shared section heading '{heading}'")
            if heading not in public_text:
                errors.append(f".github/public/AGENTS.md: missing shared section heading '{heading}'")
        for marker in SHARED_AGENTS_MARKERS:
            if marker not in private_text:
                errors.append(f"AGENTS.md: missing shared invariant marker '{marker}'")
            if marker not in public_text:
                errors.append(f".github/public/AGENTS.md: missing shared invariant marker '{marker}'")


def main() -> int:
    errors: list[str] = []
    check_ledger_projection_readonly(errors)
    check_routers_no_direct_db_writes(errors)
    check_rule_regex_isolation(errors)
    check_single_process_runtime(errors)
    check_frontend_boundaries(errors)
    check_docs_and_public_boundary(errors)

    if errors:
        print(f"Invariant check failed with {len(errors)} error(s):", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print("All invariants passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
