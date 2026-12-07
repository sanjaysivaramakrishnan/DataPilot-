"""Sandboxed execution for LLM-generated data scripts.

Layered defense:
1. AST allowlist pre-check (fail-closed) rejects unapproved imports, dynamic
   code execution, URL literals, dunder tricks, and writes outside output/.
   NOTE: The AST check is a weak extra layer and is NOT a security boundary on
   its own; the Docker container is the real isolation layer.
2. Docker execution (--network none, read-only rootfs, :ro input, resource caps)
   when the Docker engine is reachable.
3. Hardened subprocess fallback when Docker is unavailable, with isolated mode
   (-I -B), minimal env, 30s timeout with tree kill, bounded stdout/stderr,
   and pre/post SHA-256 input integrity checks. Memory limits are only enforced
   in Docker mode (Windows has no POSIX resource module).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from typing import Any

# Fail-closed import allowlist for generated scripts.
ALLOWED_IMPORTS = frozenset({
    "pandas",
    "numpy",
    "openpyxl",
    "json",
    "re",
    "datetime",
    "math",
    "csv",
    "collections",
    "itertools",
    "decimal",
    "statistics",
    "string",
    "pathlib",
    "typing",
    "html.parser",
})

FORBIDDEN_CALLS = frozenset({
    "eval",
    "exec",
    "compile",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "breakpoint",
})

FORBIDDEN_NAMES = frozenset({
    "__builtins__",
    "__import__",
    "__loader__",
    "__spec__",
})

FORBIDDEN_PATH_METHODS = frozenset({
    "unlink",
    "rmdir",
    "chmod",
    "symlink_to",
    "hardlink_to",
    "touch",
})

# Path.rename / Path.replace collide in name with pandas DataFrame.rename and str.replace,
# so we handle them contextually in _AstSafetyVisitor.
AMBIGUOUS_MUTATION_METHODS = frozenset({"rename", "replace"})

WRITE_PATH_METHODS = frozenset({"write_text", "write_bytes"})
DATAFRAME_WRITE_METHODS = frozenset({"to_csv", "to_excel", "to_json", "save"})
URL_PREFIXES = ("http://", "https://", "ftp://")

DEFAULT_TIMEOUT_SECONDS = 30
MAX_CAPTURE_BYTES = 20 * 1024
DOCKER_IMAGE = "datapilot-sandbox:latest"
FALLBACK_WARNING = "REDUCED ISOLATION: subprocess fallback, synthetic data only."


@dataclass
class SandboxResult:
    success: bool
    mode: str
    stdout: str = ""
    stderr: str = ""
    output_files: list[str] = field(default_factory=list)
    error_type: str | None = None
    error: str | None = None
    ast_reasons: list[str] = field(default_factory=list)
    warning: str | None = None


def _extract_path_parts(node: ast.AST) -> list[str] | None:
    """Resolve literal strings or Path(...) / 'sub' expressions into path parts."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path":
        if not node.args and not node.keywords:
            return ["."]
        if node.keywords:
            return None
        parts: list[str] = []
        for arg in node.args:
            sub = _extract_path_parts(arg)
            if sub is None:
                return None
            parts.extend(sub)
        return parts
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _extract_path_parts(node.left)
        right = _extract_path_parts(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _is_safe_output_path(node: ast.AST, allow_dir_itself: bool = False) -> bool:
    """Verify an AST path expression resolves strictly inside output/."""
    parts = _extract_path_parts(node)
    if not parts:
        return False

    joined = "/".join(p.replace("\\", "/") for p in parts)
    if not joined or joined.startswith("/") or (len(joined) >= 2 and joined[1] == ":"):
        return False

    raw_segments = [seg for seg in joined.split("/") if seg not in ("", ".")]
    if not raw_segments or ".." in raw_segments:
        return False

    normalized = PurePosixPath(*raw_segments)
    if normalized.parts[0] != "output":
        return False
    if not allow_dir_itself and len(normalized.parts) < 2:
        return False
    return True


def _get_call_arg(node: ast.Call, pos: int, kw_name: str) -> ast.AST | None:
    if len(node.args) > pos:
        return node.args[pos]
    for kw in node.keywords:
        if kw.arg == kw_name:
            return kw.value
    return None


def _is_write_mode(mode_node: ast.AST | None) -> tuple[bool, str | None]:
    """Return (is_write_or_unknown, reason_if_invalid_mode)."""
    if mode_node is None:
        return False, None
    if not (isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str)):
        return True, "open() mode must be a literal string"
    mode = mode_node.value
    return any(ch in mode for ch in ("w", "a", "x", "+")), None


class _AstSafetyVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.reasons: list[str] = []
        self.path_vars: set[str] = set()

    def _reject(self, reason: str) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)

    def _is_path_expr(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and (node.id == "Path" or node.id in self.path_vars):
            return True
        if _extract_path_parts(node) is not None and not isinstance(node, ast.Constant):
            return True
        return False

    def visit_Assign(self, node: ast.Assign) -> None:
        if self._is_path_expr(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.path_vars.add(target.id)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top_level = alias.name.split(".")[0]
            if alias.name not in ALLOWED_IMPORTS and top_level not in ALLOWED_IMPORTS:
                self._reject(f"Disallowed import: '{alias.name}'")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level != 0 or not node.module:
            self._reject("Relative imports are disallowed")
        else:
            top_level = node.module.split(".")[0]
            if node.module not in ALLOWED_IMPORTS and top_level not in ALLOWED_IMPORTS:
                self._reject(f"Disallowed import: '{node.module}'")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in FORBIDDEN_NAMES:
            self._reject(f"Disallowed identifier: '{node.id}'")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("__") and node.attr.endswith("__"):
            is_super_init = (
                node.attr == "__init__"
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "super"
            )
            if not is_super_init:
                self._reject(f"Dunder attribute access is disallowed: '{node.attr}'")
        if isinstance(node.value, ast.Name) and node.value.id in ("os", "shutil"):
            self._reject(f"Disallowed module attribute: '{node.value.id}.{node.attr}'")
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            lowered = node.value.lstrip().lower()
            if lowered.startswith(URL_PREFIXES):
                self._reject(f"Network URL literal is disallowed: '{node.value[:40]}'")
        self.generic_visit(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        if node.values and isinstance(node.values[0], ast.Constant) and isinstance(node.values[0].value, str):
            lowered = node.values[0].value.lstrip().lower()
            if lowered.startswith(URL_PREFIXES):
                self._reject("Network URL f-string is disallowed")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in FORBIDDEN_CALLS:
                self._reject(f"Disallowed builtin call: '{func.id}()'")
            elif func.id == "open":
                mode_node = _get_call_arg(node, 1, "mode")
                is_write, mode_err = _is_write_mode(mode_node)
                if mode_err:
                    self._reject(mode_err)
                elif is_write:
                    target_node = _get_call_arg(node, 0, "file")
                    if target_node is None or not _is_safe_output_path(target_node):
                        self._reject("Write-mode open() is only allowed for literal paths inside output/")

        elif isinstance(func, ast.Attribute):
            attr = func.attr
            if attr in FORBIDDEN_PATH_METHODS:
                self._reject(f"Disallowed filesystem mutation method: '.{attr}()'")
            elif attr in AMBIGUOUS_MUTATION_METHODS:
                is_single_arg_call = (
                    len(node.args) == 1
                    and not node.keywords
                    and not isinstance(node.args[0], ast.Dict)
                )
                is_str_accessor = isinstance(func.value, ast.Attribute) and func.value.attr == "str"
                if self._is_path_expr(func.value) or (is_single_arg_call and not is_str_accessor):
                    self._reject(f"Disallowed filesystem mutation method: '.{attr}()'")
            elif attr in WRITE_PATH_METHODS:
                if not _is_safe_output_path(func.value):
                    self._reject(f"Path.{attr}() is only allowed inside output/")
            elif attr == "mkdir":
                if not _is_safe_output_path(func.value, allow_dir_itself=True):
                    self._reject("Path.mkdir() is only allowed inside output/")
            elif attr == "open":
                mode_node = _get_call_arg(node, 0, "mode")
                is_write, mode_err = _is_write_mode(mode_node)
                if mode_err:
                    self._reject(mode_err)
                elif is_write and not _is_safe_output_path(func.value):
                    self._reject("Write-mode Path.open() is only allowed inside output/")
            elif attr in DATAFRAME_WRITE_METHODS:
                target = (
                    _get_call_arg(node, 0, "path_or_buf")
                    or _get_call_arg(node, 0, "excel_writer")
                    or _get_call_arg(node, 0, "filename")
                )
                if target is not None and not (isinstance(target, ast.Constant) and target.value is None):
                    if _extract_path_parts(target) is not None and not _is_safe_output_path(target):
                        self._reject(f".{attr}() output path must be inside output/")

        self.generic_visit(node)


def check_code_safety(code: str) -> dict[str, Any]:
    """Run the fail-closed AST pre-check on generated Python code."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return {
            "allowed": False,
            "reasons": [f"SyntaxError at line {exc.lineno}: {exc.msg}"],
        }

    visitor = _AstSafetyVisitor()
    visitor.visit(tree)
    return {
        "allowed": len(visitor.reasons) == 0,
        "reasons": visitor.reasons,
    }


def check_docker_available() -> tuple[bool, str]:
    """Check whether the Docker engine is reachable without throwing or starting it."""
    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except FileNotFoundError:
        return False, "docker CLI not found"
    except subprocess.TimeoutExpired:
        return False, "docker info timed out"
    except OSError as exc:
        return False, f"docker check failed: {exc}"

    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "Docker engine unavailable").strip().splitlines()[-1]
        return False, msg
    return True, proc.stdout.strip()


def _docker_image_exists(image: str = DOCKER_IMAGE) -> bool:
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _hash_directory(directory: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for item in sorted(directory.rglob("*")):
        if item.is_file():
            rel = item.relative_to(directory).as_posix()
            hashes[rel] = hashlib.sha256(item.read_bytes()).hexdigest()
    return hashes


def _set_readonly_tree(directory: Path, readonly: bool) -> None:
    mode = stat.S_IREAD if readonly else (stat.S_IREAD | stat.S_IWRITE)
    for item in directory.rglob("*"):
        if item.is_file():
            os.chmod(item, mode)


def _read_bounded(stream: Any, limit: int, chunks: list[bytes]) -> None:
    """Read stream to EOF while storing at most `limit` bytes to avoid pipe deadlocks or OOM."""
    total = 0
    while True:
        data = stream.read(4096)
        if not data:
            break
        if total < limit:
            remaining = limit - total
            chunks.append(data[:remaining])
            total += len(data[:remaining])


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    # Always call TerminateProcess/SIGKILL directly in case taskkill is unavailable or blocked.
    try:
        proc.kill()
    except OSError:
        pass


def _run_subprocess_with_cap(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str] | None,
    timeout: int,
) -> tuple[int, str, str, bool]:
    """Execute a command with bounded stdout/stderr capture and tree kill on timeout."""
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )

    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    t_out = threading.Thread(target=_read_bounded, args=(proc.stdout, MAX_CAPTURE_BYTES, out_chunks))
    t_err = threading.Thread(target=_read_bounded, args=(proc.stderr, MAX_CAPTURE_BYTES, err_chunks))
    t_out.start()
    t_err.start()

    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(proc)
        proc.wait(timeout=5)
    finally:
        t_out.join(timeout=2)
        t_err.join(timeout=2)

    stdout = b"".join(out_chunks).decode("utf-8", errors="replace")
    stderr = b"".join(err_chunks).decode("utf-8", errors="replace")
    return proc.returncode if proc.returncode is not None else -1, stdout, stderr, timed_out


def _build_minimal_windows_env(temp_home: Path) -> dict[str, str]:
    # Windows Python requires SYSTEMROOT and PATH to initialize sockets/CRT cleanly.
    return {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(temp_home),
        "USERPROFILE": str(temp_home),
        "TEMP": str(temp_home),
        "TMP": str(temp_home),
    }


def _prepare_inputs(input_files: list[Path], dest_input_dir: Path) -> None:
    dest_input_dir.mkdir(parents=True, exist_ok=True)
    for src in input_files:
        shutil.copy2(src, dest_input_dir / src.name)


def _collect_outputs(src_output_dir: Path, final_output_dir: Path | None) -> list[str]:
    files: list[str] = []
    if not src_output_dir.exists():
        return files
    if final_output_dir is not None:
        final_output_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_output_dir.rglob("*")):
        if item.is_file():
            rel = item.relative_to(src_output_dir).as_posix()
            if final_output_dir is not None:
                target = final_output_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
            files.append(f"output/{rel}")
    return files


def _run_docker(
    code: str,
    input_files: list[Path],
    output_dir: Path | None,
    timeout: int,
) -> SandboxResult:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        in_dir = tmp_path / "input"
        out_dir = tmp_path / "output"
        script_path = tmp_path / "run_task.py"
        _prepare_inputs(input_files, in_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        script_path.write_text(code, encoding="utf-8")

        cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--memory",
            "512m",
            "--cpus",
            "1.0",
            "--pids-limit",
            "64",
            "--user",
            "10001:10001",
            "-v",
            f"{in_dir.resolve()}:/workspace/input:ro",
            "-v",
            f"{out_dir.resolve()}:/workspace/output:rw",
            "-v",
            f"{script_path.resolve()}:/workspace/run_task.py:ro",
            "-w",
            "/workspace",
            DOCKER_IMAGE,
            "python",
            "-I",
            "-B",
            "/workspace/run_task.py",
        ]

        rc, stdout, stderr, timed_out = _run_subprocess_with_cap(cmd, tmp_path, env=None, timeout=timeout)
        if timed_out:
            return SandboxResult(
                success=False,
                mode="docker",
                stdout=stdout,
                stderr=stderr,
                error_type="timeout",
                error=f"Execution timed out after {timeout}s",
            )
        if rc != 0:
            return SandboxResult(
                success=False,
                mode="docker",
                stdout=stdout,
                stderr=stderr,
                error_type="runtime_error",
                error=stderr.strip() or f"Exited with code {rc}",
            )

        outputs = _collect_outputs(out_dir, output_dir)
        return SandboxResult(
            success=True,
            mode="docker",
            stdout=stdout,
            stderr=stderr,
            output_files=outputs,
        )


def _run_subprocess_fallback(
    code: str,
    input_files: list[Path],
    output_dir: Path | None,
    timeout: int,
    warning_reason: str,
) -> SandboxResult:
    full_warning = f"{FALLBACK_WARNING} ({warning_reason})"
    print(f"WARNING: {full_warning}", file=sys.stderr)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        in_dir = tmp_path / "input"
        out_dir = tmp_path / "output"
        home_dir = tmp_path / "home"
        script_path = tmp_path / "run_task.py"

        _prepare_inputs(input_files, in_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        home_dir.mkdir(parents=True, exist_ok=True)
        script_path.write_text(code, encoding="utf-8")

        pre_hashes = _hash_directory(in_dir)
        _set_readonly_tree(in_dir, readonly=True)

        try:
            env = _build_minimal_windows_env(home_dir)
            cmd = [sys.executable, "-I", "-B", str(script_path)]
            rc, stdout, stderr, timed_out = _run_subprocess_with_cap(
                cmd, cwd=tmp_path, env=env, timeout=timeout
            )
            post_hashes = _hash_directory(in_dir)
        finally:
            # Restore write permissions so TemporaryDirectory cleanup works on Windows.
            _set_readonly_tree(in_dir, readonly=False)

        if pre_hashes != post_hashes:
            return SandboxResult(
                success=False,
                mode="subprocess",
                stdout=stdout,
                stderr=stderr,
                error_type="input_modified",
                error="input modified",
                warning=full_warning,
            )
        if timed_out:
            return SandboxResult(
                success=False,
                mode="subprocess",
                stdout=stdout,
                stderr=stderr,
                error_type="timeout",
                error=f"Execution timed out after {timeout}s",
                warning=full_warning,
            )
        if rc != 0:
            return SandboxResult(
                success=False,
                mode="subprocess",
                stdout=stdout,
                stderr=stderr,
                error_type="runtime_error",
                error=stderr.strip() or f"Exited with code {rc}",
                warning=full_warning,
            )

        outputs = _collect_outputs(out_dir, output_dir)
        return SandboxResult(
            success=True,
            mode="subprocess",
            stdout=stdout,
            stderr=stderr,
            output_files=outputs,
            warning=full_warning,
        )


def run_in_sandbox(
    code: str,
    input_files: list[str | Path],
    output_dir: str | Path | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    mode: str = "auto",
) -> SandboxResult:
    """Validate and execute generated Python code in Docker or hardened subprocess fallback."""
    safety = check_code_safety(code)
    if not safety["allowed"]:
        return SandboxResult(
            success=False,
            mode="ast_blocked",
            error_type="security_rejected",
            error="; ".join(safety["reasons"]),
            ast_reasons=safety["reasons"],
        )

    resolved_inputs = [Path(p) for p in input_files]
    resolved_output = Path(output_dir) if output_dir is not None else None

    if mode == "subprocess":
        return _run_subprocess_fallback(
            code, resolved_inputs, resolved_output, timeout, "forced subprocess mode"
        )

    docker_ok, docker_msg = check_docker_available()
    if docker_ok and _docker_image_exists(DOCKER_IMAGE):
        return _run_docker(code, resolved_inputs, resolved_output, timeout)

    if mode == "docker":
        reason = docker_msg if not docker_ok else f"Docker image '{DOCKER_IMAGE}' not built"
        return SandboxResult(
            success=False,
            mode="docker",
            error_type="docker_unavailable",
            error=reason,
        )

    reason = docker_msg if not docker_ok else f"image '{DOCKER_IMAGE}' not built"
    return _run_subprocess_fallback(code, resolved_inputs, resolved_output, timeout, reason)
