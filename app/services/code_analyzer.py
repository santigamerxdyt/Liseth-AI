"""
Software Engineering & Code Analyzer Service for Liseth.
Implements structured software diagnostics and safe surgical editing:
1. Architecture scanning & internal dependency map (Python AST / JS imports)
2. Syntax & static error detection (Python, JSON, YAML, HTML/JS/CSS)
3. Traceback parsing & fault localization
4. Controlled surgical edits with automatic backup & syntax verification/rollback
5. Safe pytest execution inside workspace boundaries
"""
from __future__ import annotations

import ast
import json
import logging
import os
import importlib
import re
import shutil
import subprocess
import sys
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import BASE_DIR, settings
from app.core.workspaces import workspace_path

logger = logging.getLogger("jarvis.code_analyzer")

IGNORED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", "dist", "build", "scratch", "_backup_pre_upgrade", "_backup_pre_hardening",
}

LANGUAGE_EXTENSIONS = {
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".jsx": "JavaScript",
    ".html": "HTML",
    ".css": "CSS",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".sql": "SQL",
    ".md": "Markdown",
}


def _web_issues(content, ext):
    from tree_sitter import Language, Parser
    language = {".tsx": "typescript", ".ts": "typescript", ".css": "css",
                ".html": "html", ".htm": "html"}.get(ext, "javascript")
    grammar = importlib.import_module("tree_sitter_" + language)
    entry = {".ts": "language_typescript", ".tsx": "language_tsx"}.get(ext, "language")
    root = Parser(Language(getattr(grammar, entry)())).parse(content.encode("utf-8")).root_node
    stack = [root]
    while stack:
        node = stack.pop()
        if language == "html" and node.type == "erroneous_end_tag":
            yield {"severity": "error", "line": node.start_point.row + 1, "column": node.start_point.column + 1,
                   "message": "Etiqueta de cierre HTML inesperada o mal emparejada."}
            continue
        if language != "html" and not node.has_error:
            continue
        if node.is_error or node.is_missing:
            yield {"severity": "error", "line": node.start_point.row + 1, "column": node.start_point.column + 1,
                   "message": f"Falta {node.type}" if node.is_missing else f"Error de sintaxis de {language}."}
        else:
            stack.extend(reversed(node.children))


class CodeAnalyzerService:
    """Provides structured software inspection, debugging, surgical patching, and testing."""

    def __init__(self, backup_dir: Optional[Path] = None):
        self._backup_dir = backup_dir or (settings.DATA_DIR / "backups" / "code")

    def inspect_architecture(self, target_dir: Optional[str] = None, max_files: int = 800) -> Dict[str, Any]:
        """Scans project structure, language distribution, and internal Python dependencies."""
        root = workspace_path(Path(target_dir) if target_dir else BASE_DIR, write=False)
        if not root.exists() or not root.is_dir():
            raise ValueError(f"Directorio no válido: {root}")

        lang_counts: Counter = Counter()
        python_files: List[Path] = []
        total_files = 0
        total_lines = 0

        for dirpath, dirnames, filenames in os.walk(root):
            allowed = []
            for d in dirnames:
                if d in IGNORED_DIRS or d.startswith("."):
                    continue
                try:
                    if workspace_path(Path(dirpath) / d).is_relative_to(root):
                        allowed.append(d)
                except PermissionError:
                    continue
            dirnames[:] = allowed
            for fname in filenames:
                fpath = Path(dirpath) / fname
                ext = fpath.suffix.lower()
                lang = LANGUAGE_EXTENSIONS.get(ext)
                if not lang:
                    continue
                try:
                    if fpath.is_symlink() or not workspace_path(fpath).is_relative_to(root):
                        continue
                except PermissionError:
                    continue
                total_files += 1
                lang_counts[lang] += 1
                if ext == ".py":
                    python_files.append(fpath)
                if total_files <= 300:
                    try:
                        with fpath.open("r", encoding="utf-8", errors="ignore") as stream:
                            total_lines += sum(1 for _ in stream)
                    except OSError:
                        pass
                if total_files >= max_files:
                    break
            if total_files >= max_files:
                break

        deps: Dict[str, List[str]] = defaultdict(list)
        parse_errors: List[Dict[str, Any]] = []
        for pyf in python_files[:250]:
            rel = str(pyf.relative_to(root)).replace("\\", "/")
            try:
                src = pyf.read_text(encoding="utf-8", errors="ignore")
                tree = ast.parse(src, filename=rel)
                imported = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if alias.name.startswith("app."):
                                imported.add(alias.name)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        if node.module.startswith("app."):
                            imported.add(node.module)
                if imported:
                    deps[rel] = sorted(imported)
            except SyntaxError as exc:
                parse_errors.append({"file": rel, "line": exc.lineno, "message": exc.msg})

        return {
            "ok": True,
            "root": str(root),
            "total_source_files": total_files,
            "sampled_lines": total_lines,
            "languages": dict(lang_counts),
            "internal_dependencies_count": len(deps),
            "internal_dependencies": dict(list(deps.items())[:80]),
            "syntax_errors": parse_errors,
        }

    def check_syntax(self, file_path: str) -> Dict[str, Any]:
        """Performs real syntax and structural validation across Python, JSON, YAML, HTML, JS/CSS."""
        path = workspace_path(Path(file_path), write=False)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Archivo no encontrado: {file_path}")

        return self._analyze(path, path.read_text(encoding="utf-8-sig", errors="replace"))

    def _analyze(self, path, content):
        ext = path.suffix.lower()
        issues: List[Dict[str, Any]] = []

        if ext == ".py":
            try:
                from pyflakes.checker import Checker
                tree = ast.parse(content, filename=str(path))
                compile(tree, str(path), "exec")
                for message in Checker(tree, filename=str(path)).messages[:50]:
                    issues.append({"severity": "warning", "line": message.lineno, "column": message.col + 1,
                                   "message": message.message % message.message_args})
            except SyntaxError as exc:
                issues.append({
                    "severity": "error",
                    "line": exc.lineno or 1,
                    "column": exc.offset or 1,
                    "message": str(exc.msg),
                })
        elif ext == ".json":
            try:
                json.loads(content)
            except json.JSONDecodeError as exc:
                issues.append({
                    "severity": "error",
                    "line": exc.lineno,
                    "column": exc.colno,
                    "message": exc.msg,
                })
        elif ext in (".yaml", ".yml"):
            try:
                import yaml
                yaml.safe_load(content)
            except Exception as exc:
                line = getattr(getattr(exc, "problem_mark", None), "line", 0) + 1
                issues.append({"severity": "error", "line": line, "message": str(exc)})
        elif ext in (".js", ".jsx", ".cjs", ".mjs", ".ts", ".tsx", ".css", ".html", ".htm"):
            from itertools import islice
            issues.extend(islice(_web_issues(content, ext), 50))
        else:
            issues.append({"severity": "error", "line": 1, "message": f"Sin analizador para {ext}."})

        return {
            "ok": len([i for i in issues if i["severity"] == "error"]) == 0,
            "file": str(path),
            "extension": ext,
            "lines": len(content.splitlines()),
            "issues": issues,
        }

    def analyze_traceback(self, traceback_text: str) -> Dict[str, Any]:
        """Parses a Python traceback to locate root-cause frames inside this project."""
        text = (traceback_text or "").strip()
        if not text:
            return {"ok": False, "error": "El traceback está vacío."}

        frame_pattern = re.compile(r'File\s+"([^"]+)",\s+line\s+(\d+)(?:,\s+in\s+(\S+))?')
        frames: List[Dict[str, Any]] = []
        base_str = str(BASE_DIR).lower()

        for match in frame_pattern.finditer(text):
            fpath_raw, line_str, func = match.groups()
            line_num = int(line_str)
            is_project = base_str in fpath_raw.lower() or (not Path(fpath_raw).is_absolute() and (BASE_DIR / fpath_raw).exists())
            snippet = ""
            resolved = Path(fpath_raw) if Path(fpath_raw).is_absolute() else (BASE_DIR / fpath_raw)
            if is_project and resolved.exists() and resolved.is_file():
                try:
                    lines = resolved.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if 1 <= line_num <= len(lines):
                        snippet = lines[line_num - 1].strip()
                except OSError:
                    pass
            frames.append({
                "file": fpath_raw,
                "line": line_num,
                "function": func or "<module>",
                "in_project": bool(is_project),
                "source_line": snippet,
            })

        non_empty = [ln.strip() for ln in text.splitlines() if ln.strip()]
        exc_line = non_empty[-1] if non_empty else ""
        exc_type = exc_line.split(":", 1)[0].strip() if ":" in exc_line else exc_line
        project_frames = [f for f in frames if f["in_project"]]
        likely_root = project_frames[-1] if project_frames else (frames[-1] if frames else None)

        return {
            "ok": True,
            "exception_type": exc_type,
            "exception_summary": exc_line,
            "total_frames": len(frames),
            "project_frames": project_frames,
            "likely_root_cause": likely_root,
        }

    def apply_controlled_edit(
        self,
        file_path: str,
        target: str,
        replacement: str,
        create_backup: bool = True,
    ) -> Dict[str, Any]:
        """
        Applies a surgical single-segment edit inside workspace bounds:
        - Requires exact target match
        - Creates a timestamped backup before writing
        - Validates syntax after editing and rolls back automatically if broken
        """
        path = workspace_path(Path(file_path), write=True)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Archivo no encontrado: {file_path}")
        if not target:
            raise ValueError("El texto objetivo 'target' no puede estar vacío.")

        original_bytes = path.read_bytes()
        original = original_bytes.decode("utf-8-sig")
        if "\r\n" in original:
            target = target.replace("\r\n", "\n").replace("\n", "\r\n")
            replacement = replacement.replace("\r\n", "\n").replace("\n", "\r\n")
        count = original.count(target)
        if count == 0:
            return {"ok": False, "applied": False, "error": "El bloque 'target' no coincide con el archivo actual."}
        if count > 1:
            return {
                "ok": False,
                "applied": False,
                "error": f"El bloque 'target' aparece {count} veces; amplía el contexto para evitar reemplazos ambiguos.",
            }

        backup_path: Optional[Path] = None
        if create_backup:
            self._backup_dir.mkdir(parents=True, exist_ok=True)
            ts = uuid.uuid4().hex
            backup_path = self._backup_dir / f"{path.name}.{ts}.bak"
            shutil.copy2(path, backup_path)

        updated = original.replace(target, replacement, 1)
        syntax = self._analyze(path, updated)
        if not syntax["ok"]:
            return {
                "ok": False,
                "applied": False,
                "rolled_back": True,
                "backup_path": str(backup_path) if backup_path else None,
                "error": "Edición revertida automáticamente porque introdujo errores de sintaxis.",
                "syntax_issues": syntax["issues"],
            }

        if path.read_bytes() != original_bytes:
            raise ValueError("El archivo cambió mientras se comprobaba la edición.")
        from app.services.document_tools import write_verified
        encoding = "utf-8-sig" if original_bytes.startswith(b"\xef\xbb\xbf") else "utf-8"
        write_verified(path, updated.encode(encoding), overwrite=True)
        return {
            "ok": True,
            "applied": True,
            "rolled_back": False,
            "file": str(path),
            "backup_path": str(backup_path) if backup_path else None,
            "syntax": syntax,
        }

    def run_tests(self, target_path: Optional[str] = None, timeout: int = 45) -> Dict[str, Any]:
        """Executes pytest safely without shell=True inside authorized project boundaries."""
        cmd = [sys.executable, "-m", "pytest", "-q"]
        if target_path:
            resolved = workspace_path(Path(target_path), write=False)
            if not resolved.exists():
                raise FileNotFoundError(f"Ruta de pruebas no encontrada: {target_path}")
            cmd.append(str(resolved))
        else:
            cmd.append(str(BASE_DIR / "test" / "test_runtime_local.py"))

        proc = subprocess.run(
            cmd,
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=max(5, min(120, int(timeout))),
            shell=False,
        )
        stdout = (proc.stdout or "")[-4000:]
        stderr = (proc.stderr or "")[-2000:]
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "command": " ".join(cmd),
            "stdout": stdout,
            "stderr": stderr,
        }


code_analyzer = CodeAnalyzerService()
