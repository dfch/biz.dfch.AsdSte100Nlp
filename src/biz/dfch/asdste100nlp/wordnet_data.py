# Copyright (C) 2026 Ronald Rink, d-fens GmbH, http://d-fens.ch
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Locate the vendored WordNet corpus in a directory that `nltk` accepts.

`nltk` >= 3.10.4 (`nltk.pathsec`, enforced on POSIX) refuses to read corpus
data unless every directory from the data root down, and every file, is
owned by the current user (or root) and carries no group or world write bit,
and every file has exactly one link (`st_nlink == 1`). The installed package
data often fails this check:

- `uv` installs package files as hardlinks from its cache by default, so
  each file has `st_nlink > 1`.
- With a group-writable umask (e.g. `0002`), the installed directories and
  files carry the group write bit.

`wordnet_data_dir()` returns the installed data directory when it already
passes the check. Otherwise it returns a private copy (directories `0700`,
files `0600`, one link each) in the per-user cache, which later processes
reuse. When the cache is not usable, it falls back to a temporary copy that
is removed when the process exits.
"""

from __future__ import annotations

import atexit
import hashlib
import os
import shutil
import stat
import tempfile
from functools import cache
from pathlib import Path

PACKAGE_DATA_DIR = Path(__file__).resolve().parent / "data" / "nltk_data"
"""The WordNet corpus as installed with this package (the `nltk_data` root)."""

CACHE_DIR_NAME = "biz-dfch-asdste100nlp"
"""The name of this package's directory in the per-user cache."""

_DIR_MODE = 0o700
_FILE_MODE = 0o600

Manifest = tuple[tuple[str, int], ...]
"""Sorted `(relative path, size)` for each file under a data root."""


def _manifest(root: Path) -> Manifest:
    """Returns the sorted `(relative POSIX path, size)` of each file under *root*."""

    return tuple(
        sorted((path.relative_to(root).as_posix(), path.stat().st_size) for path in root.rglob("*") if path.is_file())
    )


def _digest(root: Path, manifest: Manifest) -> str:
    """Returns a SHA-256 digest over the relative path and content of each file in *manifest*."""

    digest = hashlib.sha256()
    for relative, _ in manifest:
        digest.update(relative.encode("utf-8") + b"\0")
        with open(root / relative, "rb") as file:
            digest.update(hashlib.file_digest(file, "sha256").digest())
    return digest.hexdigest()


def _is_private(st: os.stat_result, *, is_file: bool) -> bool:
    """True when *st* passes the ownership, mode and link checks of `nltk.pathsec`."""

    if st.st_uid not in (os.geteuid(), 0):
        return False
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return False
    return not is_file or st.st_nlink == 1


def is_acceptable(root: Path) -> bool:
    """
    Checks if `nltk` (>= 3.10.4) accepts *root* as a data root.

    Parameters
    ----------
    root:
        The data root (the directory that holds `corpora/`).

    Returns
    -------
    bool
        True when *root* is a directory and it, every directory and every
        file under it is private to the current user (or root), no file has
        more than one link, and nothing under it is a symlink. Always True
        when not on POSIX, where `nltk` does not apply this check.
    """

    if os.name != "posix":
        return root.is_dir()

    try:
        if root.is_symlink() or not _is_private(root.stat(), is_file=False):
            return False
        for path in root.rglob("*"):
            st = path.lstat()
            if stat.S_ISLNK(st.st_mode):
                return False
            if not _is_private(st, is_file=stat.S_ISREG(st.st_mode)):
                return False
    except OSError:
        return False

    return True


def _matches(root: Path, manifest: Manifest) -> bool:
    """True when *root* is acceptable to `nltk` and holds exactly the files in *manifest*."""

    return root.is_dir() and is_acceptable(root) and _manifest(root) == manifest


def _copy(source: Path, target: Path, manifest: Manifest) -> None:
    """Copies the files in *manifest* from *source* into the existing directory *target*, privately."""

    for relative, _ in manifest:
        destination = target / relative
        for parent in reversed(destination.relative_to(target).parents):
            directory = target / parent
            if not directory.exists():
                directory.mkdir(mode=_DIR_MODE)
                os.chmod(directory, _DIR_MODE)
        shutil.copyfile(source / relative, destination)
        os.chmod(destination, _FILE_MODE)


def _cache_base() -> Path:
    """Returns the per-user cache directory (`$XDG_CACHE_HOME`, else `~/.cache`)."""

    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / ".cache"
    return base / CACHE_DIR_NAME


def _cached_copy(manifest: Manifest) -> Path:
    """
    Returns a private copy of the package data in the per-user cache.

    The copy is keyed by a digest of the package data content, so a package
    update with different data uses a new directory. An existing copy is
    used when it is private and holds the same files with the same sizes; its
    content is not hashed again, because only the current user (or root) can
    change it, and they can change the installed package just as well. A new copy is staged in a temporary
    directory next to its final place and then renamed, so concurrent
    processes never see a partial copy.

    Raises
    ------
    OSError
        If the cache directory is not private to the current user, or the
        copy cannot be created.
    """

    base = _cache_base()
    base.mkdir(mode=_DIR_MODE, parents=True, exist_ok=True)
    if base.is_symlink() or not _is_private(base.stat(), is_file=False):
        raise PermissionError(f"Cache directory is not private to the current user: '{base}'")

    target = base / f"wordnet-{_digest(PACKAGE_DATA_DIR, manifest)[:16]}" / "nltk_data"
    if _matches(target, manifest):
        return target

    staging = Path(tempfile.mkdtemp(prefix=".wordnet-", dir=base))
    try:
        os.chmod(staging, _DIR_MODE)
        (staging / "nltk_data").mkdir(mode=_DIR_MODE)
        os.chmod(staging / "nltk_data", _DIR_MODE)
        _copy(PACKAGE_DATA_DIR, staging / "nltk_data", manifest)

        if target.parent.exists():
            # A broken or tampered copy: replace it.
            shutil.rmtree(target.parent)
        try:
            os.rename(staging, target.parent)
        except OSError:
            # Another process completed its copy first.
            if not _matches(target, manifest):
                raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return target


def _temporary_copy(manifest: Manifest) -> Path:
    """Returns a private copy of the package data in a temporary directory that is removed at exit."""

    staging = Path(tempfile.mkdtemp(prefix="biz-dfch-asdste100nlp-"))
    atexit.register(shutil.rmtree, staging, True)
    os.chmod(staging, _DIR_MODE)
    target = staging / "nltk_data"
    target.mkdir(mode=_DIR_MODE)
    os.chmod(target, _DIR_MODE)
    _copy(PACKAGE_DATA_DIR, target, manifest)
    return target


@cache
def wordnet_data_dir() -> Path:
    """
    Returns an `nltk_data` root with the vendored WordNet corpus that `nltk` accepts.

    The result is computed once per process.

    Returns
    -------
    Path
        The installed package data directory if `nltk` accepts it as is;
        else a private copy in the per-user cache; else a private copy in a
        temporary directory that is removed when the process exits.
    """

    if is_acceptable(PACKAGE_DATA_DIR):
        return PACKAGE_DATA_DIR

    manifest = _manifest(PACKAGE_DATA_DIR)
    try:
        return _cached_copy(manifest)
    except OSError:
        return _temporary_copy(manifest)
