"""Build a reproducible text-only release from an explicit list of files."""

import io
import hashlib
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    ".github/workflows/checks.yml",
    ".github/workflows/release.yml",
    ".gitignore",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "licenses/LGPL-3.0-only.txt",
    "licenses/GPL-3.0-only.txt",
    "licenses/pyinstaller.txt",
    "licenses/tomlkit.txt",
    "licenses/Python-3.12.10.txt",
    "README.md",
    "SECURITY.md",
    "Start.cmd",
    "app.py",
    "requirements.txt",
    "requirements-dev.txt",
    "switcher/__init__.py",
    "switcher/core.py",
    "switcher/routing.py",
    "switcher/storage.py",
    "switcher/ui.py",
    "tests/test_core.py",
    "tests/test_routing.py",
    "tests/test_switching.py",
    "tests/test_privacy.py",
    "tools/build.ps1",
    "tools/preview.py",
    "tools/source_archive.py",
    "tools/verify_login.py",
    "tools/verify_package.py",
    "tools/verify_runtime.py",
    "tools/verify_ui.py",
)

PATTERNS = {
    "email": r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
    "home directory": r"(?:[a-z]:[\\/]+users[\\/]+|/(?:home|users)/)[^\\/\s]+",
    "API key": r"\b(?:sk-[a-z0-9_-]{25,}|gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{25,})",
    "private key": r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----",
    "credential": r"(?:dpapi:|bearer\s+)[a-z0-9_+=./-]{30,}",
    "JWT": r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}",
    "URL credentials": r"https?://[^/\s]+@",
}


def check_content(name: str, data: bytes) -> None:
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{name}: expected UTF-8 text") from None
    if "\x00" in content:
        raise ValueError(f"{name}: binary file")
    # The unmodified CPython distribution includes an upstream attribution email.
    # Only accept that exact license content, including on Windows CRLF checkouts.
    if name == "licenses/Python-3.12.10.txt":
        digest = hashlib.sha256(content.replace("\r\n", "\n").encode()).hexdigest()
        if digest != "a4771d2216653fca4e3472566a762ba8ce5358f6f6599455fe7cfaceb60d14b3":
            raise ValueError(f"{name}: review changed upstream license")
        return
    for label, pattern in PATTERNS.items():
        if re.search(pattern, content, re.IGNORECASE):
            raise ValueError(f"{name}: review possible {label}")


def collect(root: Path, names=FILES) -> dict[str, bytes]:
    files = {}
    root = root.resolve()
    for name in names:
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Unexpected archive path")
        path = root / name
        if not path.is_file() or path.resolve() != path or not path.is_relative_to(root):
            raise ValueError(f"{name}: missing file or unexpected path")
        data = path.read_bytes()
        check_content(name, data)
        files[name] = data
    return files


def main():
    files = collect(ROOT)
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            entry = ZipInfo("CodexSwitcher/" + name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    output = ROOT / "dist" / "CodexSwitcher-source.zip"
    output.parent.mkdir(exist_ok=True)
    output.write_bytes(buffer.getvalue())
    print(f"Checked and packaged {len(files)} text files in {output.name}")


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        sys.exit(str(exc))
