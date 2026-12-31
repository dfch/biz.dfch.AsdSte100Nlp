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

# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import src.biz.dfch.asdste100nlp.wordnet_data as sut


@unittest.skipUnless(os.name == "posix", "nltk only checks data roots on POSIX")
class TestWordnetData(unittest.TestCase):
    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self._tmp, True)

        # A small data root shaped like the vendored one, private and with
        # one link per file.
        self._package = self._tmp / "package" / "nltk_data"
        wordnet = self._package / "corpora" / "wordnet"
        wordnet.mkdir(parents=True)
        (wordnet / "lexnames").write_text("00\tadj.all\t3\n", encoding="utf-8")
        (wordnet / "index.noun").write_text("dog n 1 0 1 0 02084071\n", encoding="utf-8")
        self._make_private(self._package)

        self._cache = self._tmp / "cache"
        self._cache.mkdir(mode=0o700)
        os.chmod(self._cache, 0o700)

        patches = [
            mock.patch.object(sut, "PACKAGE_DATA_DIR", self._package),
            mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self._cache)}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

        sut.wordnet_data_dir.cache_clear()
        self.addCleanup(sut.wordnet_data_dir.cache_clear)

    @staticmethod
    def _make_private(root: Path) -> None:
        os.chmod(root, 0o700)
        for path in root.rglob("*"):
            os.chmod(path, 0o700 if path.is_dir() else 0o600)

    def _hardlink_package_files(self) -> None:
        links = self._tmp / "links"
        links.mkdir()
        for path in self._package.rglob("*"):
            if path.is_file():
                os.link(path, links / f"{path.name}.link")

    def _assert_private_copy(self, result: Path) -> None:
        self.assertNotEqual(self._package, result)
        self.assertTrue(sut.is_acceptable(result))
        self.assertEqual(sut._manifest(self._package), sut._manifest(result))  # pylint: disable=protected-access
        self.assertEqual(
            "00\tadj.all\t3\n",
            (result / "corpora" / "wordnet" / "lexnames").read_text(encoding="utf-8"),
        )

    # ------------------------------------------------------------------
    # is_acceptable
    # ------------------------------------------------------------------

    def test_is_acceptable_private_tree_returns_true(self):
        self.assertTrue(sut.is_acceptable(self._package))

    def test_is_acceptable_hardlinked_file_returns_false(self):
        self._hardlink_package_files()

        self.assertFalse(sut.is_acceptable(self._package))

    def test_is_acceptable_group_writable_directory_returns_false(self):
        os.chmod(self._package / "corpora", 0o770)

        self.assertFalse(sut.is_acceptable(self._package))

    def test_is_acceptable_group_writable_root_returns_false(self):
        os.chmod(self._package, 0o770)

        self.assertFalse(sut.is_acceptable(self._package))

    def test_is_acceptable_world_writable_file_returns_false(self):
        os.chmod(self._package / "corpora" / "wordnet" / "lexnames", 0o602)

        self.assertFalse(sut.is_acceptable(self._package))

    def test_is_acceptable_symlink_returns_false(self):
        (self._package / "corpora" / "wordnet" / "link").symlink_to(self._package / "corpora" / "wordnet" / "lexnames")

        self.assertFalse(sut.is_acceptable(self._package))

    def test_is_acceptable_missing_root_returns_false(self):
        self.assertFalse(sut.is_acceptable(self._tmp / "missing"))

    # ------------------------------------------------------------------
    # wordnet_data_dir
    # ------------------------------------------------------------------

    def test_wordnet_data_dir_acceptable_package_data_is_used_in_place(self):
        result = sut.wordnet_data_dir()

        self.assertEqual(self._package, result)
        self.assertFalse((self._cache / sut.CACHE_DIR_NAME).exists())

    def test_wordnet_data_dir_hardlinked_package_data_returns_cached_copy(self):
        self._hardlink_package_files()

        result = sut.wordnet_data_dir()

        self._assert_private_copy(result)
        self.assertEqual(self._cache / sut.CACHE_DIR_NAME, result.parent.parent)

    def test_wordnet_data_dir_group_writable_package_data_returns_cached_copy(self):
        os.chmod(self._package / "corpora", 0o775)

        result = sut.wordnet_data_dir()

        self._assert_private_copy(result)

    def test_wordnet_data_dir_cached_copy_is_reused(self):
        self._hardlink_package_files()
        first = sut.wordnet_data_dir()
        inode = (first / "corpora" / "wordnet" / "lexnames").stat().st_ino
        sut.wordnet_data_dir.cache_clear()

        second = sut.wordnet_data_dir()

        self.assertEqual(first, second)
        self.assertEqual(inode, (second / "corpora" / "wordnet" / "lexnames").stat().st_ino)

    def test_wordnet_data_dir_leaves_no_staging_directory(self):
        self._hardlink_package_files()

        result = sut.wordnet_data_dir()

        self.assertEqual([result.parent.name], [p.name for p in (self._cache / sut.CACHE_DIR_NAME).iterdir()])

    def test_wordnet_data_dir_tampered_cached_copy_is_replaced(self):
        self._hardlink_package_files()
        first = sut.wordnet_data_dir()
        sut.wordnet_data_dir.cache_clear()
        lexnames = first / "corpora" / "wordnet" / "lexnames"
        os.chmod(lexnames, 0o666)
        lexnames.write_text("tampered, and longer than the original\n", encoding="utf-8")

        second = sut.wordnet_data_dir()

        self.assertEqual(first, second)
        self._assert_private_copy(second)

    def test_wordnet_data_dir_changed_package_data_uses_new_cache_entry(self):
        self._hardlink_package_files()
        first = sut.wordnet_data_dir()
        sut.wordnet_data_dir.cache_clear()
        (self._package / "corpora" / "wordnet" / "index.noun").write_text("cat n 1 0 1 0 02121620\n", encoding="utf-8")

        second = sut.wordnet_data_dir()

        self.assertNotEqual(first, second)
        self._assert_private_copy(second)

    def test_wordnet_data_dir_concurrent_copy_wins_race(self):
        self._hardlink_package_files()
        rename = os.rename

        def rename_after_other_process(_source, target):
            # Another process completes the same copy first.
            other = Path(tempfile.mkdtemp(dir=Path(target).parent))
            os.chmod(other, 0o700)
            (other / "nltk_data").mkdir(mode=0o700)
            os.chmod(other / "nltk_data", 0o700)
            sut._copy(self._package, other / "nltk_data", sut._manifest(self._package))  # pylint: disable=protected-access
            rename(other, target)
            raise OSError(39, "Directory not empty")

        with mock.patch.object(sut.os, "rename", side_effect=rename_after_other_process):
            result = sut.wordnet_data_dir()

        self._assert_private_copy(result)
        self.assertEqual([result.parent.name], [p.name for p in (self._cache / sut.CACHE_DIR_NAME).iterdir()])

    def test_wordnet_data_dir_non_private_cache_falls_back_to_temporary_copy(self):
        self._hardlink_package_files()
        base = self._cache / sut.CACHE_DIR_NAME
        base.mkdir()
        os.chmod(base, 0o777)

        with mock.patch.object(sut.atexit, "register") as register:
            result = sut.wordnet_data_dir()
        self.addCleanup(shutil.rmtree, result.parent, True)

        self._assert_private_copy(result)
        self.assertFalse(result.is_relative_to(self._cache))
        register.assert_called_once_with(shutil.rmtree, result.parent, True)

    def test_wordnet_data_dir_unwritable_cache_falls_back_to_temporary_copy(self):
        self._hardlink_package_files()

        with (
            mock.patch.object(sut, "_cached_copy", side_effect=PermissionError("read-only")),
            mock.patch.object(sut.atexit, "register"),
        ):
            result = sut.wordnet_data_dir()
        self.addCleanup(shutil.rmtree, result.parent, True)

        self._assert_private_copy(result)


if __name__ == "__main__":
    unittest.main()
