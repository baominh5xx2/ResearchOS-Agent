"""WSL boundary — Plan05 Task2.

Defines CompletedCommand and WslExecutor with Windows->WSL path conversion,
UNC/relative rejection, and wsl.exe list invocation with temporary env.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class CompletedCommand:
    """Result of a WSL command."""

    returncode: int
    stdout: str
    stderr: str


class WslExecutor:
    """Executes commands via WSL with safe path handling.

    - Converts Windows absolute paths to /mnt/<drive>/... mounts
    - Rejects UNC and non-absolute paths
    - Invokes wsl.exe -- with argument list (no shell interpolation)
    - Passes credential env only via subprocess env (temporary)
    """

    @staticmethod
    def to_wsl_path(path: Path) -> str:
        """Convert Windows absolute path to WSL mount.

        Examples:
            C:/work/repo -> /mnt/c/work/repo
            D:/a/b -> /mnt/d/a/b
            C:\\Work\\Repo -> /mnt/c/Work/Repo

        Handles lower/upper drive letters, rejects UNC (\\\\server\\share)
        and relative/non-absolute paths with ValueError.
        """
        s = str(path)
        if not s or not s.strip():
            raise ValueError(f"path must be non-empty absolute Windows path: {s!r}")
        # Reject UNC: starts with \\ or // (Windows UNC)
        if s.startswith("\\\\") or s.startswith("//"):
            raise ValueError(f"UNC paths not allowed: {s!r}")
        # Also handle escaped UNC via Path that normalizes? Check raw string prefix
        # Some UNC may be represented as \\?\... etc.
        if s.startswith("\\\\?\\") or s.startswith("//?/"):
            raise ValueError(f"UNC paths not allowed: {s!r}")
        # Drive letter pattern: C:/... or C:\... or c:/...
        m = re.match(r"^([A-Za-z]):[/\\](.*)$", s)
        if m:
            drive = m.group(1).lower()
            rest = m.group(2)
            # Normalize backslashes to slashes
            rest = rest.replace("\\", "/")
            if rest:
                # Remove leading slash duplication if rest already starts with /
                # rest for "C:/work" is "work/repo", not "/work"
                # But if input was "C:/work//repo" keep as is after replace; avoid double //
                # Ensure no leading /
                rest = rest.lstrip("/")
                return f"/mnt/{drive}/{rest}" if rest else f"/mnt/{drive}"
            else:
                return f"/mnt/{drive}"
        # POSIX absolute: already WSL path, pass through (used for tmp_path in tests)
        # On Windows, "/tmp" is represented as "\tmp" (single backslash). Handle both.
        if s.startswith("/") or s.startswith("\\"):
            # Single slash/backslash is absolute (rooted). UNC already rejected (double).
            # Normalize backslashes to forward slashes for WSL
            if s.startswith("\\") and not s.startswith("\\\\"):
                # "\tmp" -> "/tmp"
                return s.replace("\\", "/")
            if s.startswith("/"):
                return s.replace("\\", "/")
            return s.replace("\\", "/")
        # Fallback: try Path.is_absolute() for other absolutes (e.g., Windows posix on Linux)
        try:
            if Path(s).is_absolute():
                # If it's absolute but not drive and not posix, treat as posix pass-through if starts with /
                # Otherwise it's something like "\\server" already rejected
                # For safety, if it starts with "/" return, else raise
                if s.startswith("/"):
                    return s
        except Exception:
            pass
        raise ValueError(f"path must be absolute Windows path (e.g., C:/...): {s!r}")

    def run(
        self, argv: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None
    ) -> CompletedCommand:
        """Run command via wsl.exe with cwd handling.

        Validates cwd is absolute and not UNC, converts cwd to WSL via to_wsl_path,
        builds wsl.exe command as list (no shell interpolation), and uses temporary
        env vars only (passed via subprocess env, not persisted).

        Args:
            argv: command and args, e.g., ["colab", "--help"]
            cwd: working directory (must be absolute, not UNC)
            env: optional env mapping for temporary credentials

        Returns:
            CompletedCommand with returncode, stdout, stderr

        Raises:
            ValueError: if cwd is UNC or non-absolute, or argv invalid
        """
        if not isinstance(argv, (list, tuple)):
            raise ValueError("argv must be sequence of str")
        argv_list = list(argv)
        if len(argv_list) == 0:
            raise ValueError("argv must be non-empty")
        for item in argv_list:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"argv entries must be non-empty str, got {item!r}")

        if cwd is None:
            raise ValueError("cwd must be Path")
        cwd_path = Path(cwd) if not isinstance(cwd, Path) else cwd
        s = str(cwd_path)
        if not s or not s.strip():
            raise ValueError(f"cwd must be non-empty absolute path: {s!r}")
        if s.startswith("\\\\") or s.startswith("//"):
            raise ValueError(f"UNC cwd not allowed: {s!r}")
        # Validate absolute: either drive letter or posix / or \ (single)
        is_abs = False
        if re.match(r"^[A-Za-z]:[/\\]", s):
            is_abs = True
        elif s.startswith("/") or s.startswith("\\"):
            is_abs = True
        else:
            try:
                if cwd_path.is_absolute():
                    is_abs = True
            except Exception:
                pass
        if not is_abs:
            raise ValueError(f"cwd must be absolute: {s!r}")

        # Convert cwd to WSL
        wsl_cwd = self.to_wsl_path(cwd_path)

        # Build wsl.exe command with list (no shell interpolation)
        # Use --cd for cwd handling; this is WSL 0.70+ supported. Fallback to simple -- if needed.
        # We use ["wsl.exe", "--cd", wsl_cwd, "--"] + argv_list for clean cwd
        cmd = ["wsl.exe", "--cd", wsl_cwd, "--"] + argv_list

        # Prepare env: copy current env and overlay provided env temporarily
        # Only pass via subprocess, never persist
        env_dict: dict[str, str] | None = None
        if env is not None:
            if not isinstance(env, Mapping):
                raise ValueError("env must be mapping")
            # Validate env entries are str
            tmp: dict[str, str] = {}
            for k, v in env.items():
                if not isinstance(k, str):
                    raise ValueError(f"env key must be str, got {type(k)}")
                if not isinstance(v, str):
                    raise ValueError(f"env value for {k!r} must be str, got {type(v)}")
                tmp[k] = v
            # Merge with os.environ for subprocess
            env_dict = os.environ.copy()
            env_dict.update(tmp)
        else:
            # No extra env, use current env
            env_dict = None  # let subprocess inherit

        # Invoke without shell
        try:
            # On Windows, hide console if possible
            creationflags = 0
            try:
                import sys

                if sys.platform == "win32":
                    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            except Exception:
                creationflags = 0

            result = subprocess.run(
                cmd,
                cwd=None,  # we handle cwd via --cd, not via subprocess cwd
                env=env_dict,
                capture_output=True,
                text=True,
                shell=False,
                creationflags=creationflags,
            )
            return CompletedCommand(
                returncode=int(result.returncode),
                stdout=str(result.stdout) if result.stdout is not None else "",
                stderr=str(result.stderr) if result.stderr is not None else "",
            )
        except FileNotFoundError as e:
            # wsl.exe not found (e.g., Linux CI) -> treat as failed command
            return CompletedCommand(returncode=127, stdout="", stderr=str(e))
        except Exception as e:
            return CompletedCommand(returncode=1, stdout="", stderr=str(e))
