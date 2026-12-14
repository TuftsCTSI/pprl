"""Gather the facts that the log's [INFO] lines report.

The facts cover how pprl was installed, a fingerprint of its code, the
versions of the packages that affect what it computes, the computer's
processors and memory, the run's peak memory, and where a crash happened.

Every function returns facts only. None returns text from a data file or a
path on the computer. The only names they return are the file names that
pprl publishes (its wheels), host names, and places in code. A place in code
is named relative to its package. Besides names, they return hashes of
pprl's code and wheels, and git commits.

This module imports only the standard library and pprl's _shared module,
which imports nothing from pprl_kit.
"""

import hashlib
import json
import os
import sys
import tomllib
import traceback
from importlib.metadata import PackageNotFoundError, distribution, version
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from ._shared import DISTRIBUTION, PACKAGE

# The packages whose versions affect what pprl computes or how it reads files.
PACKAGES = ("bitarray", "numpy", "pandas", "PyYAML")
# The address where each release's wheel is attached on GitHub.
RELEASES = "https://github.com/TuftsCTSI/pprl/releases/download/"
# The host of PyPI, the package index that pprl's releases are published to.
PYPI = "pypi.org"
# The sources (see install_method) that install a published release: from
# PyPI, or the wheel attached to the release on GitHub.
RELEASED = frozenset({"pypi", "release wheel"})


def packages() -> dict:
    """Return the version of each package in PACKAGES, or None if not installed.

    >>> sorted(packages()) == sorted(PACKAGES)
    True
    """
    found = {}
    for name in PACKAGES:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = None
    return found


class _Metadata(Protocol):
    """The part of a distribution that ``install_method`` reads: its metadata."""

    def read_text(self, filename: str, /) -> str | None: ...


def install_method(prefix: Path | None = None, dist: _Metadata | None = None) -> dict:
    """Find out how pprl was installed.

    Return a dict with these keys:

    - ``kind``: uv tool, uv, pip, other or unknown. For other, ``installer``
      names the installer.
    - ``source``: pypi, release wheel, remote wheel, local wheel, git,
      editable, source, other index or index. ``wheel``, ``host``, ``sha256``
      (the wheel's, if the installer recorded it) and ``commit`` (a git
      install's) are added where they apply. The sources in RELEASED install
      a published release.

    ``uv tool install`` leaves uv-receipt.toml in the tool's environment. Any
    installer records its own name in INSTALLER. It records where it
    installed from in direct_url.json (PEP 610): a URL, a local file, a git
    repository, or a source folder. An install from a package index has no
    direct_url.json. uv's receipt names the index only if the install named
    one; with none, uv uses PyPI. Without a receipt, the index is unknown.
    """
    prefix = Path(sys.prefix if prefix is None else prefix)
    dist = distribution(DISTRIBUTION) if dist is None else dist
    installer = (dist.read_text("INSTALLER") or "").strip()
    receipt = prefix / "uv-receipt.toml"
    if receipt.is_file():
        kind = "uv tool"
    elif installer in ("uv", "pip"):
        kind = installer
    else:
        kind = "other" if installer else "unknown"
    method = {"kind": kind, "installer": installer}
    try:
        direct = json.loads(dist.read_text("direct_url.json") or "null")
    except ValueError:
        direct = None
    if not isinstance(direct, dict):
        return method | _index(receipt if kind == "uv tool" else None)
    url = urlsplit(str(direct.get("url", "")))
    if isinstance(direct.get("vcs_info"), dict):
        commit = direct["vcs_info"].get("commit_id")
        return method | {"source": "git", "commit": str(commit or "")}
    if "dir_info" in direct:
        editable = bool(direct["dir_info"].get("editable"))
        return method | {"source": "editable" if editable else "source"}
    wheel = method | {"wheel": Path(url.path).name, "sha256": _wheel_hash(direct)}
    if url.scheme == "file":
        return wheel | {"source": "local wheel"}
    if str(direct["url"]).startswith(RELEASES):
        return wheel | {"source": "release wheel"}
    return wheel | {"source": "remote wheel", "host": url.hostname}


def _index(receipt: Path | None) -> dict:
    """Say which package index pprl was installed from, by uv's ``receipt``.

    Return the ``source``: pypi if the receipt names no index or only PyPI,
    other index (with the ``host`` of the first other one, or "" for an
    index in a folder) if it names another, and index if there is no receipt
    or it can't be read.
    """
    if receipt is None:
        return {"source": "index"}
    try:
        options = tomllib.loads(receipt.read_bytes().decode())["tool"].get("options")
        indexes = (options or {}).get("index") or []
        hosts = [urlsplit(str(index["url"])).hostname for index in indexes]
    except OSError, UnicodeError, ValueError, LookupError, TypeError, AttributeError:
        return {"source": "index"}
    others = [host for host in hosts if host != PYPI]
    if others:
        return {"source": "other index", "host": others[0] or ""}
    return {"source": "pypi"}


def _wheel_hash(direct: dict) -> str | None:
    """Return the wheel's SHA-256 that the installer recorded, or None.

    PEP 610 records it in archive_info's ``hashes``, or in its older ``hash``
    as "sha256=...".
    """
    archive = direct.get("archive_info")
    if not isinstance(archive, dict):
        return None
    hashes = archive.get("hashes")
    if isinstance(hashes, dict) and isinstance(hashes.get("sha256"), str):
        return hashes["sha256"]
    old = archive.get("hash")
    if isinstance(old, str) and old.startswith("sha256="):
        return old.removeprefix("sha256=")
    return None


def code_fingerprint(package: Path | None = None) -> str:
    """Return the SHA-256 of pprl's own files, as installed.

    It covers every file in pprl's package folder (``package``) but those in
    __pycache__ folders: each file's path in the folder and its contents, in
    the order of their paths. The same code gives the same fingerprint
    however it was installed, from a wheel or from source.
    """
    package = Path(__file__).parent if package is None else Path(package)
    files = sorted(
        (path.relative_to(package).as_posix(), path)
        for path in package.rglob("*")
        if path.is_file() and "__pycache__" not in path.relative_to(package).parts
    )
    digest = hashlib.sha256()
    for name, path in files:
        contents = path.read_bytes()
        digest.update(f"{name}\0{len(contents)}\0".encode())
        digest.update(contents)
    return digest.hexdigest()


def cpus() -> int:
    """Return the number of processors, which is the default number of workers."""
    return os.cpu_count() or 1


def total_memory() -> int | None:
    """Return the computer's total memory in bytes, or None if it is unknown."""
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 (Windows only)

        class Status(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("available", ctypes.c_ulonglong),
                ("total_page", ctypes.c_ulonglong),
                ("available_page", ctypes.c_ulonglong),
                ("total_virtual", ctypes.c_ulonglong),
                ("available_virtual", ctypes.c_ulonglong),
                ("available_extended", ctypes.c_ulonglong),
            ]

        status = Status(length=ctypes.sizeof(Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.total
        return None
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except AttributeError, OSError, ValueError:
        return None


def peak_memory() -> int | None:
    """Return the most memory this run has used at one time, in bytes.

    The figure covers pprl's own process and its largest worker process.
    Return None if it cannot be found.
    """
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 (Windows only)
        from ctypes import wintypes  # noqa: PLC0415 (Windows only)

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("page_faults", wintypes.DWORD),
                ("peak_working_set", ctypes.c_size_t),
                ("working_set", ctypes.c_size_t),
                ("quota_peak_paged", ctypes.c_size_t),
                ("quota_paged", ctypes.c_size_t),
                ("quota_peak_non_paged", ctypes.c_size_t),
                ("quota_non_paged", ctypes.c_size_t),
                ("pagefile", ctypes.c_size_t),
                ("peak_pagefile", ctypes.c_size_t),
            ]

        counters = Counters(cb=ctypes.sizeof(Counters))
        process = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            process, ctypes.byref(counters), counters.cb
        ):
            return counters.peak_working_set
        return None
    try:
        import resource  # noqa: PLC0415 (not on Windows)
    except ImportError:
        return None
    # ru_maxrss is in kilobytes on Linux but in bytes on macOS.
    unit = 1 if sys.platform == "darwin" else 1024
    own = _own_peak() or resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit
    workers = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * unit
    return max(own, workers)


def _own_peak() -> int | None:
    """Return this process's peak memory in bytes, read from /proc on Linux.

    This uses VmHWM, which starts from zero when pprl starts. getrusage's
    peak would include the process that started pprl. Return None on other
    systems.
    """
    try:
        with Path("/proc/self/status").open("rb") as status:
            for line in status:
                if line.startswith(b"VmHWM:"):
                    return int(line.split()[1]) * 1024  # The value is in kB.
    except OSError, ValueError, IndexError:
        pass
    return None


def _place(filename: str) -> str:
    """Name a code file relative to its package, leaving out install folders.

    For example, a pandas file is named from its pandas folder downward.
    """
    parts = Path(filename).parts
    for marker in ("site-packages", "dist-packages", "src"):
        if marker in parts:
            return "/".join(parts[len(parts) - parts[::-1].index(marker) :])
    if PACKAGE in parts:
        return "/".join(parts[len(parts) - 1 - parts[::-1].index(PACKAGE) :])
    return Path(filename).name


def crash_frames(error: BaseException) -> list:
    """Find where ``error`` happened, as a list of (file, line, function).

    The list runs from the outermost call to the innermost. It includes every
    place in pprl's code, and the innermost place outside it (in a library)
    where the error was raised. It never includes the error's text or a
    variable's value.

    >>> try:
    ...     {}["key"]
    ... except KeyError as e:
    ...     crash_frames(e)[-1][2]
    '<module>'
    """
    frames = traceback.extract_tb(error.__traceback__)
    places = [(_place(f.filename), f.lineno, f.name) for f in frames]
    ours = [p for p in places if p[0].startswith(f"{PACKAGE}/")]
    if places and places[-1] not in ours:
        ours.append(places[-1])
    return ours


def causes(error: BaseException) -> list:
    """List the types of the errors being handled when ``error`` was raised.

    The innermost comes first. Only the types are given.
    """
    kinds = []
    seen = {id(error)}
    current: BaseException | None = error
    while (current := current.__cause__ or current.__context__) and id(
        current
    ) not in seen:
        seen.add(id(current))
        kinds.append(type(current).__name__)
    return kinds
