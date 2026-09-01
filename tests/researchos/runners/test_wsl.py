"""TDD RED phase for Plan05 Task2 — WSL boundary.

Covers brief verbatim plus additional edges:
- Windows drive letter mapping to WSL mount
- Backslash handling, lower/upper drive, reject UNC, reject relative, reject non-absolute
- WSL invocation uses list not shell
- Credential env only temporary
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from researchos.runners.wsl import CompletedCommand, WslExecutor


# --- Verbatim snippet from brief ---
def test_windows_path_maps_to_wsl_mount() -> None:
    assert WslExecutor.to_wsl_path(Path("C:/work/repo")) == "/mnt/c/work/repo"


# --- Additional edges ---
def test_wsl_path_maps_various_drive_forms() -> None:
    # D:/a/b
    assert WslExecutor.to_wsl_path(Path("D:/a/b")) == "/mnt/d/a/b"
    # C:\Work\Repo (backslash) -> /mnt/c/Work/Repo preserve case except drive lower
    assert WslExecutor.to_wsl_path(Path("C:\\Work\\Repo")) == "/mnt/c/Work/Repo"
    # lower case drive
    assert WslExecutor.to_wsl_path(Path("c:/work/repo")) == "/mnt/c/work/repo"
    # upper case drive
    assert WslExecutor.to_wsl_path(Path("C:/work/repo")) == "/mnt/c/work/repo"
    # D lower
    assert WslExecutor.to_wsl_path(Path("d:/a/b")) == "/mnt/d/a/b"
    # Mix slashes
    assert WslExecutor.to_wsl_path(Path("E:/x\\y/z")) == "/mnt/e/x/y/z"


def test_wsl_path_rejects_unc() -> None:
    # UNC \\server\share
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("\\\\server\\share"))
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("\\\\server\\share\\folder"))
    # Also forward-slash UNC variant
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("//server/share"))


def test_wsl_path_rejects_relative_and_non_absolute() -> None:
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("work/repo"))
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("relative\\path"))
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("a/b"))
    # Drive without slash is not absolute
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("C:work\\repo"))
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("C:work/repo"))
    # Empty
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path(""))
    # Just "C:"
    with pytest.raises(ValueError):
        WslExecutor.to_wsl_path(Path("C:"))


def test_wsl_executor_run_rejects_unc_and_non_absolute_cwd() -> None:
    wsl = WslExecutor()
    with pytest.raises(ValueError):
        wsl.run(["echo", "hi"], cwd=Path("\\\\server\\share"), env={})
    with pytest.raises(ValueError):
        wsl.run(["echo", "hi"], cwd=Path("relative/path"), env={})
    with pytest.raises(ValueError):
        wsl.run(["echo", "hi"], cwd=Path(""), env={})


def test_wsl_executor_run_invokes_wsl_exe_with_list_not_shell() -> None:
    wsl = WslExecutor()
    # Use a temporary absolute Windows path that will be mapped; on Linux we can use /tmp as cwd which should be accepted
    # But we want to test Windows path conversion; use patch for subprocess
    with patch("researchos.runners.wsl.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
        # Use Windows style cwd
        wsl.run(["colab", "--help"], cwd=Path("C:/work/repo"), env={"TOKEN": "secret"})
        # Ensure subprocess.run was called
        assert mock_run.called
        args, kwargs = mock_run.call_args
        cmd = args[0] if args else kwargs.get("args")
        # Must be list, first element wsl.exe, must contain -- separator, must not be shell string
        assert isinstance(cmd, list), f"wsl invocation must be list, got {type(cmd)}: {cmd}"
        assert cmd[0] == "wsl.exe"
        assert "--" in cmd
        # Ensure shell=False or not present (shell must not be True)
        assert kwargs.get("shell") is not True
        # Ensure argv elements are separate list items, not shell-interpolated single string
        # The original argv ["colab","--help"] should appear as distinct items after "--"
        # Find index of "--"
        idx = cmd.index("--")
        after = cmd[idx + 1 :]
        # If using --cd form, after may include cd handling; but at least colab and --help must be present as separate items
        # For simple form ["wsl.exe","--","colab","--help"] — check
        # For --cd form ["wsl.exe","--cd","/mnt/c/work/repo","--","colab","--help"] — check
        assert "colab" in after
        assert "--help" in after
        # Ensure no single string with shell interpolation like "colab --help"
        for item in cmd:
            assert "colab --help" not in item  # not interpolated


def test_wsl_executor_run_credential_env_only_temporary(monkeypatch) -> None:
    wsl = WslExecutor()
    with patch("researchos.runners.wsl.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
        wsl.run(["echo", "hi"], cwd=Path("C:/work/repo"), env={"SECRET_TOKEN": "s3cr3t"})
        args, kwargs = mock_run.call_args
        # env should be passed to subprocess.run via kwargs["env"]
        passed_env = kwargs.get("env")
        assert passed_env is not None
        assert passed_env.get("SECRET_TOKEN") == "s3cr3t"
        # Ensure the secret is not persisted to any file: check that no file was created with secret?
        # At least ensure os.environ not polluted
        import os

        assert os.environ.get("SECRET_TOKEN") != "s3cr3t"


def test_wsl_executor_handles_posix_absolute_cwd_via_list() -> None:
    # POSIX absolute like /tmp should be handled (not rejected) for test tmp_path usage
    wsl = WslExecutor()
    with patch("researchos.runners.wsl.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
        # Should not raise
        result = wsl.run(["echo", "hello"], cwd=Path("/tmp"), env={})
        assert isinstance(result, CompletedCommand)
        assert result.returncode == 0
        assert result.stdout == "ok"


def test_completed_command_dataclass() -> None:
    cc = CompletedCommand(returncode=0, stdout="out", stderr="err")
    assert cc.returncode == 0
    assert cc.stdout == "out"
    assert cc.stderr == "err"
