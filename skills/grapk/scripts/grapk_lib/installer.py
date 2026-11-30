"""Cross-platform, version-locked auto-installer for goopdl, apkeep, and APKEditor."""

from __future__ import annotations

import importlib
import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import __version__
from .models import (
    GrapkDependencyError,
    GrapkExecutionError,
    GrapkIntegrityError,
    GrapkSecurityError,
    GrapkTransientError,
    GrapkValidationError,
)
from .process import SKILL_DIR, SubprocessRunner, _is_within, redact_secrets, run_subprocess
from .verifier import compute_sha256

LOCKED_GOOPDL_VERSION = "2.0.4"
LOCKED_APKEEP_VERSION = "1.0.0"
LOCKED_APKEDITOR_VERSION = "1.4.9"
LOCKED_IPATOOL_VERSION = "0.1.8"
LOCKED_PYMOBILEDEVICE3_VERSION = "11.67.1"
LOCKED_PYFIGLET_VERSION = "1.0.4"

PYFIGLET_WHEEL_FILENAME = f"pyfiglet-{LOCKED_PYFIGLET_VERSION}-py3-none-any.whl"
PYFIGLET_WHEEL_URL = (
    "https://files.pythonhosted.org/packages/9f/5c/"
    "fe9f95abd5eaedfa69f31e450f7e2768bef121dbdf25bcddee2cd3087a16/"
    f"{PYFIGLET_WHEEL_FILENAME}"
)
PYFIGLET_WHEEL_SHA256 = "65b57b7a8e1dff8a67dc8e940a117238661d5e14c3e49121032bd404d9b2b39f"

LOCKED_TOOL_VERSIONS: Dict[str, str] = {
    "goopdl": LOCKED_GOOPDL_VERSION,
    "apkeep": LOCKED_APKEEP_VERSION,
    "apkeditor": LOCKED_APKEDITOR_VERSION,
    "ipatool": LOCKED_IPATOOL_VERSION,
    "pymobiledevice3": LOCKED_PYMOBILEDEVICE3_VERSION,
}

INSTALLABLE_TOOLS: Tuple[str, ...] = ("goopdl", "apkeep", "apkeditor", "ipatool", "pymobiledevice3")

TOOL_ALIASES: Dict[str, str] = {
    "goopdl": "goopdl",
    "apkeep": "apkeep",
    "apkeditor": "apkeditor",
    "apk-editor": "apkeditor",
    "apk_editor": "apkeditor",
    "ipatool": "ipatool",
    "ipatool-rs": "ipatool",
    "ipatool_rs": "ipatool",
    "pymobiledevice3": "pymobiledevice3",
    "pm3": "pymobiledevice3",
    "ios-device": "pymobiledevice3",
    "ios_device": "pymobiledevice3",
}


@dataclass(frozen=True)
class LockedArtifactSpec:
    """Pinned upstream release artifact and expected SHA-256 digest."""

    tool: str
    version: str
    asset_name: str
    url: str
    sha256: str
    executable: bool = True


_GOOPDL_ARTIFACTS: Dict[Tuple[str, str], LockedArtifactSpec] = {
    ("darwin", "arm64"): LockedArtifactSpec(
        tool="goopdl",
        version=LOCKED_GOOPDL_VERSION,
        asset_name="goopdl-macos-arm64",
        url=f"https://github.com/Villoh/goopdl/releases/download/v{LOCKED_GOOPDL_VERSION}/goopdl-macos-arm64",
        sha256="01c656fa9b50325cc47d22e6bb30ed22d4e0c9313931f75786287436dee27e5c",
    ),
    ("darwin", "x86_64"): LockedArtifactSpec(
        tool="goopdl",
        version=LOCKED_GOOPDL_VERSION,
        asset_name="goopdl-macos-x86_64",
        url=f"https://github.com/Villoh/goopdl/releases/download/v{LOCKED_GOOPDL_VERSION}/goopdl-macos-x86_64",
        sha256="06d40c404dd7c4c7908b95ed280cd264ae4aa62eacc17eb7dfd83a519b813dd5",
    ),
    ("linux", "arm64"): LockedArtifactSpec(
        tool="goopdl",
        version=LOCKED_GOOPDL_VERSION,
        asset_name="goopdl-linux-arm64",
        url=f"https://github.com/Villoh/goopdl/releases/download/v{LOCKED_GOOPDL_VERSION}/goopdl-linux-arm64",
        sha256="b212a95ec78307dcdbe306b7c74ebb6b26903201d3c2b8a4788324ff5750e9db",
    ),
    ("linux", "x86_64"): LockedArtifactSpec(
        tool="goopdl",
        version=LOCKED_GOOPDL_VERSION,
        asset_name="goopdl-linux-x86_64",
        url=f"https://github.com/Villoh/goopdl/releases/download/v{LOCKED_GOOPDL_VERSION}/goopdl-linux-x86_64",
        sha256="99d6fab47f03a9e1e368d4f16f18e429081f565f162e4b2c945a0a0c0ebbe136",
    ),
    ("windows", "arm64"): LockedArtifactSpec(
        tool="goopdl",
        version=LOCKED_GOOPDL_VERSION,
        asset_name="goopdl-windows-arm64.exe",
        url=f"https://github.com/Villoh/goopdl/releases/download/v{LOCKED_GOOPDL_VERSION}/goopdl-windows-arm64.exe",
        sha256="cae225d604721b111381433bad67373479c4ec95e3a4d0d9734e233722f1105b",
    ),
    ("windows", "x86_64"): LockedArtifactSpec(
        tool="goopdl",
        version=LOCKED_GOOPDL_VERSION,
        asset_name="goopdl-windows-x86_64.exe",
        url=f"https://github.com/Villoh/goopdl/releases/download/v{LOCKED_GOOPDL_VERSION}/goopdl-windows-x86_64.exe",
        sha256="5c65a260b69c767caaace640ba8546ff1a59e363a981e41761ddf218fe514396",
    ),
}

_APKEEP_ARTIFACTS: Dict[Tuple[str, str], LockedArtifactSpec] = {
    ("linux", "x86_64"): LockedArtifactSpec(
        tool="apkeep",
        version=LOCKED_APKEEP_VERSION,
        asset_name="apkeep-x86_64-unknown-linux-gnu",
        url=f"https://github.com/EFForg/apkeep/releases/download/{LOCKED_APKEEP_VERSION}/apkeep-x86_64-unknown-linux-gnu",
        sha256="a23579a3ba366d25a6d69848189b983d65662f4ecf4b9e11e16510811659de4e",
    ),
    ("linux", "arm64"): LockedArtifactSpec(
        tool="apkeep",
        version=LOCKED_APKEEP_VERSION,
        asset_name="apkeep-aarch64-unknown-linux-gnu",
        url=f"https://github.com/EFForg/apkeep/releases/download/{LOCKED_APKEEP_VERSION}/apkeep-aarch64-unknown-linux-gnu",
        sha256="5410acebd1b69427adcf98ccfdda6fa4dd3201e0540e5e2c01037b68e0a84049",
    ),
    ("linux", "armv7l"): LockedArtifactSpec(
        tool="apkeep",
        version=LOCKED_APKEEP_VERSION,
        asset_name="apkeep-armv7-unknown-linux-gnueabihf",
        url=f"https://github.com/EFForg/apkeep/releases/download/{LOCKED_APKEEP_VERSION}/apkeep-armv7-unknown-linux-gnueabihf",
        sha256="c561060b6e0bdf0b080c8d0c58253281dd2a080001e6564e70ee45e8be5da8eb",
    ),
    ("windows", "x86_64"): LockedArtifactSpec(
        tool="apkeep",
        version=LOCKED_APKEEP_VERSION,
        asset_name="apkeep-x86_64-pc-windows-msvc.exe",
        url=f"https://github.com/EFForg/apkeep/releases/download/{LOCKED_APKEEP_VERSION}/apkeep-x86_64-pc-windows-msvc.exe",
        sha256="9e321bab9fcc6bab6f6a779ae21d3611dfe6bf3bbecc13ffc9e57aa2db044e7f",
    ),
    ("windows", "arm64"): LockedArtifactSpec(
        tool="apkeep",
        version=LOCKED_APKEEP_VERSION,
        asset_name="apkeep-x86_64-pc-windows-msvc.exe",
        url=f"https://github.com/EFForg/apkeep/releases/download/{LOCKED_APKEEP_VERSION}/apkeep-x86_64-pc-windows-msvc.exe",
        sha256="9e321bab9fcc6bab6f6a779ae21d3611dfe6bf3bbecc13ffc9e57aa2db044e7f",
    ),
}

_APKEDITOR_ARTIFACT = LockedArtifactSpec(
    tool="apkeditor",
    version=LOCKED_APKEDITOR_VERSION,
    asset_name=f"APKEditor-{LOCKED_APKEDITOR_VERSION}.jar",
    url=f"https://github.com/REAndroid/APKEditor/releases/download/V{LOCKED_APKEDITOR_VERSION}/APKEditor-{LOCKED_APKEDITOR_VERSION}.jar",
    sha256="a9cd40df818845456be6d696de6110c89edf4b0a0580cb83438ed6b25a366e67",
    executable=False,
)

_IPATOOL_ARTIFACTS: Dict[Tuple[str, str], LockedArtifactSpec] = {
    ("darwin", "arm64"): LockedArtifactSpec(
        tool="ipatool",
        version=LOCKED_IPATOOL_VERSION,
        asset_name="ipatool-rs-aarch64-apple-darwin.tar.xz",
        url=f"https://github.com/Kosthi/ipatool-rs/releases/download/v{LOCKED_IPATOOL_VERSION}/ipatool-rs-aarch64-apple-darwin.tar.xz",
        sha256="646daed8d589314f5b0270202d7a8c8e03551ff03b3c4d01309016e9ab275ef0",
    ),
    ("darwin", "x86_64"): LockedArtifactSpec(
        tool="ipatool",
        version=LOCKED_IPATOOL_VERSION,
        asset_name="ipatool-rs-x86_64-apple-darwin.tar.xz",
        url=f"https://github.com/Kosthi/ipatool-rs/releases/download/v{LOCKED_IPATOOL_VERSION}/ipatool-rs-x86_64-apple-darwin.tar.xz",
        sha256="9c2dd2a8b6936dc1f3c30231716c1e4aa3bef7cc0e16408fb1be72f79766539d",
    ),
    ("linux", "arm64"): LockedArtifactSpec(
        tool="ipatool",
        version=LOCKED_IPATOOL_VERSION,
        asset_name="ipatool-rs-aarch64-unknown-linux-gnu.tar.xz",
        url=f"https://github.com/Kosthi/ipatool-rs/releases/download/v{LOCKED_IPATOOL_VERSION}/ipatool-rs-aarch64-unknown-linux-gnu.tar.xz",
        sha256="d7da518d2d3cb7f734c1aae7e885688fdc32fe578837e50a4b0854be6fadba0d",
    ),
    ("linux", "x86_64"): LockedArtifactSpec(
        tool="ipatool",
        version=LOCKED_IPATOOL_VERSION,
        asset_name="ipatool-rs-x86_64-unknown-linux-gnu.tar.xz",
        url=f"https://github.com/Kosthi/ipatool-rs/releases/download/v{LOCKED_IPATOOL_VERSION}/ipatool-rs-x86_64-unknown-linux-gnu.tar.xz",
        sha256="c07f5569d494df9da263fcef1ab60fc05173493bd2c95f1f8850edf0b89b6b62",
    ),
    ("windows", "x86_64"): LockedArtifactSpec(
        tool="ipatool",
        version=LOCKED_IPATOOL_VERSION,
        asset_name="ipatool-rs-x86_64-pc-windows-msvc.zip",
        url=f"https://github.com/Kosthi/ipatool-rs/releases/download/v{LOCKED_IPATOOL_VERSION}/ipatool-rs-x86_64-pc-windows-msvc.zip",
        sha256="b670cb139f7d3badfe66dffba0953b5c74e9d2ef73869cd3c0234cb1ed98f87c",
    ),
    ("windows", "arm64"): LockedArtifactSpec(
        tool="ipatool",
        version=LOCKED_IPATOOL_VERSION,
        asset_name="ipatool-rs-x86_64-pc-windows-msvc.zip",
        url=f"https://github.com/Kosthi/ipatool-rs/releases/download/v{LOCKED_IPATOOL_VERSION}/ipatool-rs-x86_64-pc-windows-msvc.zip",
        sha256="b670cb139f7d3badfe66dffba0953b5c74e9d2ef73869cd3c0234cb1ed98f87c",
    ),
}

FileDownloader = Callable[[str, Path], Path]


def normalize_tool_name(raw_tool: str) -> str:
    """Normalize a requested tool identifier."""
    key = (raw_tool or "").strip().lower()
    if key in TOOL_ALIASES:
        return TOOL_ALIASES[key]
    raise GrapkValidationError(
        f"Unsupported tool {raw_tool!r}. Choose from: {', '.join(INSTALLABLE_TOOLS)} or 'all'."
    )


def auto_install_enabled(explicit: Optional[bool] = None) -> bool:
    """Determine whether automatic tool installation is enabled."""
    if explicit is not None:
        return bool(explicit)
    raw = (os.environ.get("GRAPK_AUTO_INSTALL") or "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return True


def prefer_managed_tools(explicit: Optional[bool] = None) -> bool:
    """Determine whether managed locked tools take precedence over PATH."""
    if explicit is not None:
        return bool(explicit)
    raw = (os.environ.get("GRAPK_PREFER_MANAGED") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def detect_host_platform(
    *,
    system: Optional[str] = None,
    machine: Optional[str] = None,
) -> Tuple[str, str]:
    """Detect and normalize the host PC OS and CPU architecture."""
    raw_sys = (system or platform.system() or "").strip().lower()
    if raw_sys in ("darwin", "macos"):
        norm_sys = "darwin"
    elif raw_sys.startswith("linux"):
        norm_sys = "linux"
    elif raw_sys.startswith("win"):
        norm_sys = "windows"
    else:
        raise GrapkValidationError(
            f"Unsupported host operating system: {system or platform.system()!r}."
        )

    raw_arch = (machine or platform.machine() or "").strip().lower()
    if raw_arch in ("arm64", "aarch64", "armv8l"):
        norm_arch = "arm64"
    elif raw_arch in ("x86_64", "amd64", "x64"):
        norm_arch = "x86_64"
    elif raw_arch in ("armv7l", "armv7", "armhf"):
        norm_arch = "armv7l"
    else:
        raise GrapkValidationError(
            f"Unsupported host CPU architecture: {machine or platform.machine()!r}."
        )

    return norm_sys, norm_arch


def get_tools_root(tools_root: Optional[Path] = None, *, skill_dir: Path = SKILL_DIR) -> Path:
    """Return the managed tools directory outside the installed skill folder."""
    if tools_root is not None:
        resolved = Path(tools_root).expanduser().resolve()
    elif os.environ.get("GRAPK_TOOLS_DIR"):
        resolved = Path(os.environ["GRAPK_TOOLS_DIR"]).expanduser().resolve()
    else:
        resolved = (Path.home() / ".grapk" / "tools").resolve()

    if _is_within(resolved, skill_dir):
        raise GrapkSecurityError(
            f"Refusing to store managed binaries inside the installed skill directory ({skill_dir}).",
            hint="Use the default ~/.grapk/tools directory or set GRAPK_TOOLS_DIR elsewhere.",
        )
    if len(resolved.parts) <= 1:
        raise GrapkSecurityError(f"Refusing to use filesystem root {resolved} as tools directory.")
    return resolved


def _binary_suffix(system_name: str) -> str:
    return ".exe" if system_name == "windows" else ""


def managed_tool_candidates(
    tool: str,
    *,
    tools_root: Optional[Path] = None,
    system: Optional[str] = None,
) -> List[Path]:
    """Return candidate paths for a version-locked tool inside the managed directory."""
    norm_tool = normalize_tool_name(tool)
    root = get_tools_root(tools_root)
    version = LOCKED_TOOL_VERSIONS[norm_tool]
    sys_name = (system or platform.system() or "").strip().lower()
    if sys_name.startswith("win"):
        suffix = ".exe"
    else:
        suffix = ""

    tool_dir = root / norm_tool / version
    if norm_tool == "apkeditor":
        return [tool_dir / f"APKEditor-{version}.jar"]
    if norm_tool == "pymobiledevice3":
        if sys_name.startswith("win"):
            return [tool_dir / "venv" / "Scripts" / "pymobiledevice3.exe"]
        return [tool_dir / "venv" / "bin" / "pymobiledevice3"]
    return [
        tool_dir / f"{norm_tool}{suffix}",
        tool_dir / "bin" / f"{norm_tool}{suffix}",
    ]


def find_managed_tool(
    tool: str,
    *,
    tools_root: Optional[Path] = None,
    system: Optional[str] = None,
) -> Optional[str]:
    """Return the path of a managed version-locked tool if already installed."""
    norm_tool = normalize_tool_name(tool)
    try:
        candidates = managed_tool_candidates(norm_tool, tools_root=tools_root, system=system)
    except GrapkSecurityError:
        return None

    for candidate in candidates:
        if not candidate.is_file():
            continue
        if norm_tool != "apkeditor" and os.name != "nt" and not os.access(candidate, os.X_OK):
            continue
        return str(candidate)
    return None


def resolve_locked_artifact(
    tool: str,
    *,
    system: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[LockedArtifactSpec]:
    """Return the pinned release artifact spec for the host platform, or None if build-from-source is required."""
    norm_tool = normalize_tool_name(tool)
    host_os, host_arch = detect_host_platform(system=system, machine=machine)

    if norm_tool == "apkeditor":
        return _APKEDITOR_ARTIFACT
    if norm_tool == "goopdl":
        return _GOOPDL_ARTIFACTS.get((host_os, host_arch))
    if norm_tool == "apkeep":
        return _APKEEP_ARTIFACTS.get((host_os, host_arch))
    if norm_tool == "ipatool":
        return _IPATOOL_ARTIFACTS.get((host_os, host_arch))
    return None


def download_release_file(url: str, dest: Path, *, timeout: int = 120) -> Path:
    """Download a release asset over HTTPS into a temporary path before verification."""
    if not url.startswith("https://"):
        raise GrapkSecurityError(f"Refusing non-HTTPS tool download URL: {url}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"Grapk/{__version__} (+https://github.com/yusriltakeuchi/grapk)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            with open(dest, "wb") as handle:
                shutil.copyfileobj(resp, handle, length=1024 * 64)
        return dest
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        dest.unlink(missing_ok=True)
        raise GrapkTransientError(
            f"Failed to download {url}: {exc}",
            hint="Check your internet connection and retry, or install the tool manually.",
        ) from exc


def _make_executable(path: Path) -> None:
    if os.name == "nt":
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _smoke_test_tool(
    tool: str,
    target_path: Path,
    *,
    runner: SubprocessRunner = run_subprocess,
) -> Tuple[Optional[str], List[str]]:
    """Verify the installed tool executes cleanly and return detected version & warnings."""
    warnings: List[str] = []
    if tool == "apkeditor":
        java_bin = shutil.which("java")
        if not java_bin:
            warnings.append(
                "APKEditor JAR was installed and verified, but 'java' (JDK/JRE 11+) was not found on PATH. "
                "Install Java before using `--packaging merge`."
            )
            return LOCKED_APKEDITOR_VERSION, warnings
        res = runner([java_bin, "-jar", str(target_path), "-version"], timeout=20)
        combined = (res.stdout + "\n" + res.stderr).strip()
        # APKEditor exits with code 2 after printing `-version` banner.
        if res.returncode not in (0, 2) or "apkeditor" not in combined.lower():
            detail = redact_secrets(combined)
            raise GrapkExecutionError(
                f"Installed APKEditor JAR failed smoke test: {detail or f'exit code {res.returncode}'}"
            )
        return (combined.splitlines()[0][:64] if combined else LOCKED_APKEDITOR_VERSION), warnings

    ver_flag = "version" if tool == "pymobiledevice3" else "--version"
    res = runner([str(target_path), ver_flag], timeout=20)
    if res.returncode != 0:
        detail = redact_secrets((res.stderr or res.stdout).strip())
        raise GrapkExecutionError(
            f"Installed {tool} binary at {target_path} failed smoke test: {detail or f'exit code {res.returncode}'}"
        )
    text = (res.stdout + "\n" + res.stderr).strip()
    return (text.splitlines()[0][:64] if text else LOCKED_TOOL_VERSIONS[tool]), warnings


def _install_locked_artifact(
    spec: LockedArtifactSpec,
    dest_path: Path,
    *,
    downloader: Optional[FileDownloader] = None,
    runner: SubprocessRunner = run_subprocess,
) -> Dict[str, Any]:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{spec.tool}_", suffix=".tmp", dir=str(dest_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    dl_fn = downloader or download_release_file
    try:
        dl_fn(spec.url, tmp_path)
        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise GrapkIntegrityError(f"Downloaded {spec.tool} artifact is empty: {spec.url}")

        actual_sha = compute_sha256(tmp_path)
        if actual_sha.lower() != spec.sha256.lower():
            raise GrapkIntegrityError(
                f"SHA-256 verification failed for {spec.tool} {spec.version} ({spec.asset_name}): "
                f"expected {spec.sha256}, got {actual_sha}.",
                hint="Do not trust corrupted or tampered downloads; verify upstream release checksums.",
            )

        extracted_path: Path = tmp_path
        target_bin_names = {dest_path.name.lower(), "ipatool", "ipatool.exe"}
        if spec.asset_name.endswith((".tar.xz", ".tar.gz", ".tgz")):
            fd_ex, ex_name = tempfile.mkstemp(prefix=f".{spec.tool}_bin_", suffix=".tmp", dir=str(dest_path.parent))
            os.close(fd_ex)
            ex_tmp = Path(ex_name)
            try:
                mode = "r:xz" if spec.asset_name.endswith(".tar.xz") else "r:gz"
                with tarfile.open(tmp_path, mode) as tf:
                    member = next(
                        (
                            m
                            for m in tf.getmembers()
                            if m.isfile() and Path(m.name).name.lower() in target_bin_names
                        ),
                        None,
                    )
                    if member is None:
                        raise GrapkIntegrityError(
                            f"Archive {spec.asset_name} does not contain expected binary {dest_path.name}."
                        )
                    src_f = tf.extractfile(member)
                    if src_f is None:
                        raise GrapkIntegrityError(f"Failed to read {member.name} from {spec.asset_name}.")
                    with src_f, open(ex_tmp, "wb") as out_f:
                        shutil.copyfileobj(src_f, out_f)
                tmp_path.unlink(missing_ok=True)
                extracted_path = ex_tmp
            except Exception:
                ex_tmp.unlink(missing_ok=True)
                raise
        elif spec.asset_name.endswith(".zip"):
            fd_ex, ex_name = tempfile.mkstemp(prefix=f".{spec.tool}_bin_", suffix=".tmp", dir=str(dest_path.parent))
            os.close(fd_ex)
            ex_tmp = Path(ex_name)
            try:
                with zipfile.ZipFile(tmp_path, "r") as zf:
                    member_name = next(
                        (
                            name
                            for name in zf.namelist()
                            if not name.endswith("/") and Path(name).name.lower() in target_bin_names
                        ),
                        None,
                    )
                    if member_name is None:
                        raise GrapkIntegrityError(
                            f"Zip archive {spec.asset_name} does not contain expected binary {dest_path.name}."
                        )
                    with zf.open(member_name, "r") as src_f, open(ex_tmp, "wb") as out_f:
                        shutil.copyfileobj(src_f, out_f)
                tmp_path.unlink(missing_ok=True)
                extracted_path = ex_tmp
            except Exception:
                ex_tmp.unlink(missing_ok=True)
                raise

        if spec.executable:
            _make_executable(extracted_path)

        os.replace(extracted_path, dest_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    detected_ver, warnings = _smoke_test_tool(spec.tool, dest_path, runner=runner)
    return {
        "tool": spec.tool,
        "version": spec.version,
        "detected_version": detected_ver,
        "version_locked": True,
        "method": "github-release-sha256",
        "asset": spec.asset_name,
        "path": str(dest_path),
        "sha256": spec.sha256,
        "already_installed": False,
        "warnings": warnings,
    }


def _install_apkeep_macos(
    *,
    tools_root: Path,
    allow_brew_fallback: bool = False,
    runner: SubprocessRunner = run_subprocess,
) -> Dict[str, Any]:
    """Install version-locked apkeep 1.0.0 on macOS via cargo (or optional brew fallback)."""
    cargo_bin = shutil.which("cargo")
    install_root = tools_root / "apkeep" / LOCKED_APKEEP_VERSION
    if cargo_bin:
        install_root.mkdir(parents=True, exist_ok=True)
        argv = [
            cargo_bin,
            "install",
            "apkeep",
            "--version",
            LOCKED_APKEEP_VERSION,
            "--locked",
            "--force",
            "--root",
            str(install_root),
        ]
        res = runner(argv, timeout=900)
        exe_path = install_root / "bin" / "apkeep"
        if res.returncode != 0 or not exe_path.is_file():
            detail = redact_secrets((res.stderr or res.stdout).strip())
            raise GrapkExecutionError(
                f"cargo failed to build apkeep {LOCKED_APKEEP_VERSION}: {detail or f'exit code {res.returncode}'}"
            )
        detected_ver, warnings = _smoke_test_tool("apkeep", exe_path, runner=runner)
        return {
            "tool": "apkeep",
            "version": LOCKED_APKEEP_VERSION,
            "detected_version": detected_ver,
            "version_locked": True,
            "method": "cargo-locked",
            "asset": f"crates.io:apkeep@{LOCKED_APKEEP_VERSION}",
            "path": str(exe_path),
            "sha256": None,
            "already_installed": False,
            "warnings": warnings,
        }

    brew_bin = shutil.which("brew")
    if allow_brew_fallback and brew_bin:
        res = runner([brew_bin, "install", "apkeep"], timeout=600)
        installed_bin = shutil.which("apkeep")
        if res.returncode != 0 or not installed_bin:
            detail = redact_secrets((res.stderr or res.stdout).strip())
            raise GrapkExecutionError(
                f"Homebrew failed to install apkeep: {detail or f'exit code {res.returncode}'}"
            )
        detected_ver, warnings = _smoke_test_tool("apkeep", Path(installed_bin), runner=runner)
        if LOCKED_APKEEP_VERSION not in (detected_ver or ""):
            warnings.append(
                f"Homebrew installed '{detected_ver or 'unknown'}' instead of locked version {LOCKED_APKEEP_VERSION}; "
                "apkeep >= 1.1.0 removed Huawei AppGallery support."
            )
        return {
            "tool": "apkeep",
            "version": LOCKED_APKEEP_VERSION,
            "detected_version": detected_ver,
            "version_locked": LOCKED_APKEEP_VERSION in (detected_ver or ""),
            "method": "homebrew-fallback",
            "asset": "homebrew-core/apkeep",
            "path": installed_bin,
            "sha256": None,
            "already_installed": False,
            "warnings": warnings,
        }

    raise GrapkDependencyError(
        f"Cannot auto-install locked apkeep {LOCKED_APKEEP_VERSION} on macOS without 'cargo' (Rust).",
        hint=(
            "EFForg/apkeep does not publish macOS prebuilt binaries on GitHub Releases, and Homebrew currently installs "
            "apkeep 1.1.0 (which removed Huawei AppGallery). Install Rust/Cargo (`brew install rust` or rustup) to build "
            f"exact apkeep {LOCKED_APKEEP_VERSION}, or pass `--allow-brew-fallback` to install Homebrew's latest apkeep."
        ),
    )


def _install_pymobiledevice3_venv(
    *,
    tools_root: Path,
    host_os: str,
    force: bool = False,
    runner: SubprocessRunner = run_subprocess,
) -> Dict[str, Any]:
    """Install version-locked pymobiledevice3 into an isolated virtualenv outside the skill directory."""
    tool_dir = tools_root / "pymobiledevice3" / LOCKED_PYMOBILEDEVICE3_VERSION
    venv_dir = tool_dir / "venv"
    dest_exe = managed_tool_candidates("pymobiledevice3", tools_root=tools_root, system=host_os)[0]
    venv_python = (
        venv_dir / "Scripts" / "python.exe"
        if host_os == "windows"
        else venv_dir / "bin" / "python"
    )

    if force and venv_dir.exists():
        shutil.rmtree(venv_dir, ignore_errors=True)
    tool_dir.mkdir(parents=True, exist_ok=True)

    uv_bin = shutil.which("uv")
    method = "uv-venv" if uv_bin else "python-venv"
    if uv_bin:
        if not venv_python.exists():
            res_venv = runner([uv_bin, "venv", str(venv_dir)], timeout=120)
            if res_venv.returncode != 0:
                detail = redact_secrets((res_venv.stderr or res_venv.stdout).strip())
                raise GrapkExecutionError(
                    f"uv failed to create virtualenv for pymobiledevice3: {detail or f'exit code {res_venv.returncode}'}"
                )
        res_pip = runner(
            [uv_bin, "pip", "install", "--python", str(venv_python), f"pymobiledevice3=={LOCKED_PYMOBILEDEVICE3_VERSION}"],
            timeout=600,
        )
    else:
        if not venv_python.exists():
            res_venv = runner([sys.executable, "-m", "venv", str(venv_dir)], timeout=180)
            if res_venv.returncode != 0:
                detail = redact_secrets((res_venv.stderr or res_venv.stdout).strip())
                raise GrapkExecutionError(
                    f"python -m venv failed for pymobiledevice3: {detail or f'exit code {res_venv.returncode}'}"
                )
        res_pip = runner(
            [str(venv_python), "-m", "pip", "install", "--no-input", f"pymobiledevice3=={LOCKED_PYMOBILEDEVICE3_VERSION}"],
            timeout=600,
        )

    if res_pip.returncode != 0 or not dest_exe.is_file():
        detail = redact_secrets((res_pip.stderr or res_pip.stdout).strip())
        raise GrapkExecutionError(
            f"Failed to install pymobiledevice3=={LOCKED_PYMOBILEDEVICE3_VERSION}: {detail or f'exit code {res_pip.returncode}'}"
        )

    detected_ver, warnings = _smoke_test_tool("pymobiledevice3", dest_exe, runner=runner)
    return {
        "tool": "pymobiledevice3",
        "version": LOCKED_PYMOBILEDEVICE3_VERSION,
        "detected_version": detected_ver,
        "version_locked": True,
        "method": method,
        "asset": f"pypi:pymobiledevice3=={LOCKED_PYMOBILEDEVICE3_VERSION}",
        "path": str(dest_exe),
        "sha256": compute_sha256(dest_exe),
        "already_installed": False,
        "warnings": warnings,
    }


def install_tool(
    tool: str,
    *,
    force: bool = False,
    allow_brew_fallback: bool = False,
    tools_root: Optional[Path] = None,
    runner: SubprocessRunner = run_subprocess,
    downloader: Optional[FileDownloader] = None,
    system: Optional[str] = None,
    machine: Optional[str] = None,
) -> Dict[str, Any]:
    """Install a single pinned tool version appropriate for the current PC OS and architecture."""
    norm_tool = normalize_tool_name(tool)
    root = get_tools_root(tools_root)
    host_os, host_arch = detect_host_platform(system=system, machine=machine)

    if not force:
        existing_managed = find_managed_tool(norm_tool, tools_root=root, system=host_os)
        if existing_managed:
            detected_ver, warnings = _smoke_test_tool(norm_tool, Path(existing_managed), runner=runner)
            return {
                "tool": norm_tool,
                "version": LOCKED_TOOL_VERSIONS[norm_tool],
                "detected_version": detected_ver,
                "version_locked": True,
                "method": "managed-cache",
                "asset": Path(existing_managed).name,
                "path": existing_managed,
                "sha256": compute_sha256(Path(existing_managed)),
                "already_installed": True,
                "warnings": warnings,
            }

    spec = resolve_locked_artifact(norm_tool, system=host_os, machine=host_arch)
    if spec is None:
        if norm_tool == "pymobiledevice3":
            return _install_pymobiledevice3_venv(
                tools_root=root,
                host_os=host_os,
                force=force,
                runner=runner,
            )
        if norm_tool == "apkeep" and host_os == "darwin":
            return _install_apkeep_macos(
                tools_root=root,
                allow_brew_fallback=allow_brew_fallback,
                runner=runner,
            )
        raise GrapkDependencyError(
            f"No locked prebuilt {norm_tool} {LOCKED_TOOL_VERSIONS[norm_tool]} artifact is available for {host_os}/{host_arch}.",
            hint=f"Install {norm_tool} {LOCKED_TOOL_VERSIONS[norm_tool]} manually for your platform.",
        )

    dest = managed_tool_candidates(norm_tool, tools_root=root, system=host_os)[0]
    return _install_locked_artifact(spec, dest, downloader=downloader, runner=runner)


def ensure_tool_installed(
    tool: str,
    *,
    prefer_managed: bool = False,
    allow_brew_fallback: bool = False,
    tools_root: Optional[Path] = None,
    runner: SubprocessRunner = run_subprocess,
    downloader: Optional[FileDownloader] = None,
) -> str:
    """Return an existing binary/JAR path or install the locked version automatically."""
    norm_tool = normalize_tool_name(tool)
    managed = find_managed_tool(norm_tool, tools_root=tools_root)
    if prefer_managed and managed:
        return managed

    if norm_tool == "apkeditor":
        for exe_name in ("apkeditor", "APKEditor"):
            exe = shutil.which(exe_name)
            if exe:
                return exe
    else:
        exe = shutil.which(norm_tool)
        if exe:
            return exe

    if managed:
        return managed

    result = install_tool(
        norm_tool,
        force=False,
        allow_brew_fallback=allow_brew_fallback,
        tools_root=tools_root,
        runner=runner,
        downloader=downloader,
    )
    return str(result["path"])


def install_tools(
    targets: Optional[Sequence[str]] = None,
    *,
    force: bool = False,
    allow_brew_fallback: bool = False,
    tools_root: Optional[Path] = None,
    runner: SubprocessRunner = run_subprocess,
    downloader: Optional[FileDownloader] = None,
    system: Optional[str] = None,
    machine: Optional[str] = None,
) -> Dict[str, Any]:
    """Install one or more pinned tools and return a structured per-tool report."""
    raw_items = [item.strip().lower() for item in (targets or []) if item and item.strip()]
    if not raw_items or "all" in raw_items:
        ordered = list(INSTALLABLE_TOOLS)
    else:
        ordered = []
        seen = set()
        for item in raw_items:
            norm = normalize_tool_name(item)
            if norm not in seen:
                ordered.append(norm)
                seen.add(norm)

    host_os, host_arch = detect_host_platform(system=system, machine=machine)
    root = get_tools_root(tools_root)
    items: List[Dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for tool_name in ordered:
        try:
            res = install_tool(
                tool_name,
                force=force,
                allow_brew_fallback=allow_brew_fallback,
                tools_root=root,
                runner=runner,
                downloader=downloader,
                system=host_os,
                machine=host_arch,
            )
            items.append({"status": "succeeded", **res})
            succeeded += 1
        except Exception as exc:
            hint = getattr(exc, "hint", None)
            items.append(
                {
                    "tool": tool_name,
                    "version": LOCKED_TOOL_VERSIONS[tool_name],
                    "status": "failed",
                    "error": redact_secrets(str(exc)),
                    "hint": redact_secrets(hint) if hint else None,
                }
            )
            failed += 1

    return {
        "host_os": host_os,
        "host_arch": host_arch,
        "tools_directory": str(root),
        "locked_versions": dict(LOCKED_TOOL_VERSIONS),
        "total": len(ordered),
        "succeeded_count": succeeded,
        "failed_count": failed,
        "items": items,
    }


def _safe_extract_wheel(wheel_path: Path, target_dir: Path) -> None:
    """Safely extract a pure-Python wheel into target_dir without Zip Slip traversal."""
    resolved_target = target_dir.resolve()
    with zipfile.ZipFile(wheel_path, "r") as zf:
        for member in zf.infolist():
            member_path = (resolved_target / member.filename).resolve()
            if member_path != resolved_target and not _is_within(member_path, resolved_target):
                raise GrapkSecurityError(
                    f"Blocked unsafe archive path inside wheel: {member.filename!r}."
                )
        zf.extractall(resolved_target)


def find_managed_pyfiglet_dir(*, tools_root: Optional[Path] = None) -> Optional[Path]:
    """Return cached pyfiglet directory inside ~/.grapk/tools if already extracted."""
    try:
        root = get_tools_root(tools_root)
    except GrapkSecurityError:
        return None
    pkg_dir = root / "pyfiglet" / LOCKED_PYFIGLET_VERSION
    if (pkg_dir / "pyfiglet" / "__init__.py").is_file():
        return pkg_dir
    return None


def ensure_pyfiglet_module(
    *,
    auto_install: bool = True,
    tools_root: Optional[Path] = None,
    downloader: Optional[FileDownloader] = None,
) -> Any:
    """Import pyfiglet, auto-installing pinned pyfiglet 1.0.4 wheel if absent and enabled."""
    try:
        return importlib.import_module("pyfiglet")
    except ImportError:
        pass

    cached_dir = find_managed_pyfiglet_dir(tools_root=tools_root)
    if cached_dir is not None:
        if str(cached_dir) not in sys.path:
            sys.path.insert(0, str(cached_dir))
        return importlib.import_module("pyfiglet")

    if not auto_install:
        raise GrapkDependencyError(
            f"Python module 'pyfiglet' ({LOCKED_PYFIGLET_VERSION}) is not installed.",
            hint=f"Install pyfiglet=={LOCKED_PYFIGLET_VERSION} or allow auto-install.",
        )

    root = get_tools_root(tools_root)
    dest_dir = root / "pyfiglet" / LOCKED_PYFIGLET_VERSION
    dest_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".pyfiglet_", suffix=".whl", dir=str(dest_dir))
    os.close(fd)
    tmp_wheel = Path(tmp_name)
    stage_dir = Path(tempfile.mkdtemp(prefix=".pyfiglet_stage_", dir=str(dest_dir)))

    dl_fn = downloader or download_release_file
    try:
        dl_fn(PYFIGLET_WHEEL_URL, tmp_wheel)
        actual_sha = compute_sha256(tmp_wheel)
        if actual_sha.lower() != PYFIGLET_WHEEL_SHA256.lower():
            raise GrapkIntegrityError(
                f"SHA-256 verification failed for {PYFIGLET_WHEEL_FILENAME}: "
                f"expected {PYFIGLET_WHEEL_SHA256}, got {actual_sha}."
            )
        _safe_extract_wheel(tmp_wheel, stage_dir)
        extracted_pkg = stage_dir / "pyfiglet"
        if not (extracted_pkg / "__init__.py").is_file():
            raise GrapkIntegrityError(
                f"Extracted wheel {PYFIGLET_WHEEL_FILENAME} does not contain 'pyfiglet' package."
            )
        final_pkg = dest_dir / "pyfiglet"
        if final_pkg.exists():
            shutil.rmtree(final_pkg)
        shutil.move(str(extracted_pkg), str(final_pkg))
    finally:
        tmp_wheel.unlink(missing_ok=True)
        shutil.rmtree(stage_dir, ignore_errors=True)

    if str(dest_dir) not in sys.path:
        sys.path.insert(0, str(dest_dir))
    return importlib.import_module("pyfiglet")
