"""Test security guarantees.

These tests check what pprl promises:

- NO IDENTIFIERS IN HASHES: No identifier appears in a hash as text, and every
  hash has the same length and about as many bits set. This doesn't show that
  a hash can't be reversed. Published attacks on Bloom filters can recover
  some identifiers, and anyone who has the secret can test guesses.

- SECRET SENSITIVITY: Records can be linked only if both sets of
  identifiers were hashed with the very same secret.

- SECRET CHECK: Link refuses hash files whose bit patterns show they were
  hashed with different secrets, using nothing but the hashes.

- PRIVATE FILES: Other users of the computer have no access to any file or
  folder that pprl makes.

- MESSAGES: No message shows a patient's details, site data, or the secret.

- SET ASIDE: The rows that clean sets aside are listed for the site by row
  number and id only, never with a patient's details.
"""

import base64
import contextlib
import io
import os
import shutil
import uuid
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING, Any, Never, cast

import pytest
from bitarray import bitarray

from pprl_kit import _clean, _hash, _io, _link, _pprl_file
from pprl_kit import _messages as msg
from pprl_kit._encoding import hash_from_text
from pprl_kit._io import read_strings_csv, read_text, validated_name, write_text
from pprl_kit._ui import held
from tests.commands import DESTROY_YES
from tests.helpers import (
    HASHING,
    PROJECT_SETTINGS,
    SITES,
    SYNTH_FIELDS,
    SYNTH_ID,
    SYNTH_SECRET,
    call_kwargs,
    files_in,
    linked_records,
    log_of,
    make_workspace,
    members,
    open_to_others,
    provenance,
    run_in,
    save_public_keys,
    shows,
    synthesize_patients,
    with_sites,
    write_locked_hashes,
    write_locked_tables,
    write_yaml,
)
from tools.synth import synthesize

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from pprl_kit._wording import Message


pytestmark = pytest.mark.security


def _linkage_of_one_run(site: str) -> dict:
    """Describe ``site``'s linkage file, from one run of link, as a tables input."""
    return {
        "kind": "linkage",
        "id": str(uuid.UUID(int=0)),
        "site": site,
        "inputs": [
            {"kind": "hashes", "id": str(uuid.UUID(int=n)), "site": other, "inputs": []}
            for n, other in enumerate(SITES, start=1)
        ],
    }


def _entered(block: contextlib.AbstractContextManager) -> None:
    """Enter and leave ``block``, doing nothing in it."""
    with block:
        pass


def _written_together(path: Path) -> None:
    """Write a file at ``path`` as one of several written together."""
    with _io.for_writing_together(path):
        write_text(path, "new\n")


def _written_in_folder(path: Path) -> None:
    """Write a folder at ``path`` all at once, with a file and a folder in it."""
    with _io.for_writing_folder(path) as staged:
        _io.make_folder(staged)
        write_text(staged / "inner" / "table.csv", "new\n")


def _appended(path: Path) -> None:
    """Make the file at ``path`` by appending to it, in a new folder."""
    _io.make_folder(path.parent)
    _io.for_appending(path).close()


@pytest.fixture
def no_umask() -> Iterator[None]:
    """Let new files and folders be open to everyone, unless their maker says not."""
    old = os.umask(0)
    yield
    os.umask(old)


class TestSecurity:
    """What pprl promises about security."""

    # =========================================================================
    # GUARANTEE: No identifiers in the hashes
    # =========================================================================

    def test_no_identifiers_in_hashes(self, tmp_path: Path) -> None:
        """No identifier appears in a hash as text, and all hashes look alike."""
        # --- Hashes do not contain raw identifiers ---
        patients_file = self._generate_patients(
            tmp_path, n=20, seed="irreversibility", prefix="SEARCHABLE"
        )

        secret = tmp_path / "secret.txt"
        write_text(secret, "1" * 64 + "\n")

        hashes_file = self._hash_patients(
            tmp_path, patients_file, secret, "irrev_hashes.hashes.pprl"
        )

        patients_df = members(patients_file, "patients")
        hashes_df = members(hashes_file, "hashes")

        identifier_cols = [c for c in patients_df.columns if c != "study_id"]
        all_identifiers = set()
        for col in identifier_cols:
            for val in patients_df[col].dropna():
                val_str = str(val).strip()
                if len(val_str) >= 3:
                    all_identifiers.add(val_str.lower())

        for clk in hashes_df["hash"]:
            clk_lower = clk.lower()
            for identifier in all_identifiers:
                assert identifier not in clk_lower, (
                    f"Found identifier '{identifier}' in hash output! "
                    f"Hashes must not contain identifiers."
                )
            decoded = base64.b64decode(clk).decode("utf-8", errors="ignore").lower()
            for identifier in all_identifiers:
                assert identifier not in decoded, (
                    f"Found identifier '{identifier}' in decoded hash! "
                    f"Hashes must not contain identifiers."
                )

        # --- All hashes are fixed-length Bloom filters ---
        bit_lengths = set()
        for clk in hashes_df["hash"]:
            ba = hash_from_text(clk)
            bit_lengths.add(len(ba))

        assert len(bit_lengths) == 1, (
            f"Found variable hash lengths: {bit_lengths}. "
            f"All hashes must be fixed-length Bloom filters."
        )

        expected_length = HASHING["hash_length"]
        actual_length = bit_lengths.pop()
        assert actual_length == expected_length, (
            f"Hash length {actual_length} != expected {expected_length} bits."
        )

        # --- Bit density is consistent (proper saturation) ---
        bit_densities = []
        for clk in hashes_df["hash"]:
            ba = hash_from_text(clk)
            density = ba.count() / len(ba)
            bit_densities.append(density)

        avg_density = sum(bit_densities) / len(bit_densities)
        min_density = min(bit_densities)
        max_density = max(bit_densities)

        expected_density = HASHING["fill"]
        assert abs(avg_density - expected_density) < 0.1, (
            f"Average bit density {avg_density:.3f}, but with fill "
            f"{expected_density:.3f} it should be about the same."
        )

        density_range = max_density - min_density
        assert density_range < 0.25, (
            f"Bit density varies too widely ({min_density:.3f} to {max_density:.3f}). "
            f"All records should have similar structure."
        )

    # =========================================================================
    # GUARANTEE: Secret Sensitivity
    # =========================================================================

    def test_secret_sensitivity(self, tmp_path: Path) -> None:
        """Hashes made with different secrets are unrelated, and never link.

        Even secrets one character apart give hashes that agree no more than
        chance would have them agree.
        """
        # --- Changing one character of the secret gives independent hashes ---
        patients_file = self._generate_patients(
            tmp_path, n=50, seed="secret_sensitivity", prefix="sens"
        )

        secret_a = tmp_path / "secret_a.txt"
        secret_b = tmp_path / "secret_b.txt"
        write_text(secret_a, "a" * 63 + "0\n")
        write_text(secret_b, "a" * 63 + "1\n")

        hashes_a = self._hash_patients(
            tmp_path, patients_file, secret_a, "sens_hashes_a.hashes.pprl"
        )
        hashes_b = self._hash_patients(
            tmp_path, patients_file, secret_b, "sens_hashes_b.hashes.pprl"
        )

        df_a = members(hashes_a, "hashes")
        df_b = members(hashes_b, "hashes")

        densities_a = []
        densities_b = []
        agreements = []

        for clk_a, clk_b in zip(df_a["hash"], df_b["hash"], strict=True):
            ba_a = hash_from_text(clk_a)
            ba_b = hash_from_text(clk_b)
            p_a = ba_a.count() / len(ba_a)
            p_b = ba_b.count() / len(ba_b)
            densities_a.append(p_a)
            densities_b.append(p_b)
            matching = (ba_a & ba_b).count() + (~ba_a & ~ba_b).count()
            agreements.append(matching / len(ba_a))

        avg_p_a = sum(densities_a) / len(densities_a)
        avg_p_b = sum(densities_b) / len(densities_b)
        observed_similarity = sum(agreements) / len(agreements)

        expected_similarity = avg_p_a * avg_p_b + (1 - avg_p_a) * (1 - avg_p_b)

        assert abs(observed_similarity - expected_similarity) < 0.03, (
            f"Observed similarity {observed_similarity:.4f} deviates from "
            f"expected-under-independence {expected_similarity:.4f} by "
            f"{abs(observed_similarity - expected_similarity):.4f}. "
            f"Hashes with different secrets should be statistically independent."
        )

        # --- Different secrets produce uncorrelated hashes (phi near 0) ---
        phi = self._compute_phi_coefficient(hashes_a, hashes_b)

        assert -0.05 <= phi <= 0.05, (
            f"Phi coefficient {phi:.4f} outside expected range [-0.05, 0.05]. "
            f"Different secrets should produce uncorrelated hashes."
        )

        # --- Different secrets produce zero linkages ---
        patients_link = self._generate_patients(
            tmp_path, n=30, seed="no_cross_link", prefix="cross"
        )

        secret_x = tmp_path / "secret_x.txt"
        secret_y = tmp_path / "secret_y.txt"
        write_text(secret_x, "0123456789abcdef" * 4 + "\n")
        write_text(secret_y, "fedcba9876543210" * 4 + "\n")

        hashes_x = self._hash_patients(
            tmp_path,
            patients_link,
            secret_x,
            "link_hashes_a.hashes.pprl",
            site="site_a",
        )
        hashes_y = self._hash_patients(
            tmp_path,
            patients_link,
            secret_y,
            "link_hashes_b.hashes.pprl",
            site="site_b",
        )

        x, y = (
            [hash_from_text(c) for c in members(h, "hashes")["hash"]]
            for h in (hashes_x, hashes_y)
        )
        with _link._comparing([x, y], 1) as compare:
            sims, _, _ = _link._candidate_pairs(compare, [len(x), len(y)], 0.95)
        assert len(sims) == 0, (
            f"Found {len(sims)} pairs with different secrets at threshold=0.95. "
            f"Expected 0 -- secrets must match exactly for linkage."
        )

        # --- Link links nothing, and its summary says so for that pair of sites ---
        with held() as lines:
            rc = _link.link(
                hashes=[hashes_x.name, hashes_y.name],
                threshold=0.95,
                outputs=["x.linkage.pprl", "y.linkage.pprl"],
                summary=True,
                **call_kwargs(tmp_path),
            )
        assert rc == 0
        linked = linked_records(
            [_pprl_file.read(tmp_path / f"{s}.linkage.pprl") for s in ("x", "y")]
        )
        assert len(linked) == 0
        assert shows(msg.NOTHING_LINKED_PAIR, "\n".join(lines)), (
            "The summary finds that site_a and site_b linked no records"
        )

    # =========================================================================
    # GUARANTEE: Confinement to the workspace
    # =========================================================================

    def test_paths_confined(self, tmp_path: Path) -> None:
        """Commands refuse paths that lead out of their folder, even if called directly.

        The CLI also forces every command's data and output folder to be the
        workspace, and the usability grid runs these paths through the CLI
        for every command.
        """
        assert synthesize_patients(tmp_path, n=5) == 0
        assert synthesize_patients(tmp_path, n=5, cleaned=False) == 0
        write_yaml(
            tmp_path / "scenario.yml",
            {
                "seed": 1,
                "sites": ["site_a"],
                "outputs": ["patients"],
                "generated_individuals": [{"sites": ["site_a"], "count": 1}],
            },
        )

        def hash_with(**paths: str) -> int:
            config: dict[str, Any] = {
                "patients": "site_a.clean.pprl",
                "output": "out.pprl",
            } | paths
            return _hash.hash_records(
                secret=SYNTH_SECRET,
                fields=SYNTH_FIELDS,
                hashing=HASHING,
                provenance=provenance("site_a"),
                **config,
                **call_kwargs(tmp_path),
            )

        def clean_with(**paths: str) -> int:
            config: dict[str, Any] = {
                "patients": "patients.csv",
                "id_column": SYNTH_ID,
                "fields": SYNTH_FIELDS,
                "output": "new.clean.pprl",
            } | paths
            return _clean.clean(
                **config, provenance=provenance("site_a"), **call_kwargs(tmp_path)
            )

        write_text(
            tmp_path.parent / "outside.csv", read_text(tmp_path / "patients.csv")
        )
        for path in (str(tmp_path / "file.csv"), "../outside.csv", "a/../../b.csv"):
            assert hash_with(patients=path) == 1, f"hash: patients {path}"
            assert hash_with(output=path) == 1, f"hash: output {path}"
            assert clean_with(patients=path) == 1, f"clean: patients {path}"
            assert clean_with(output=path) == 1, f"clean: output {path}"
        assert not (tmp_path.parent / "b.csv").exists(), "Nothing written outside"
        assert (
            synthesize(str(tmp_path / "scenario.yml"), **call_kwargs(tmp_path)) == 1
        ), "synth: absolute scenario path"

    @pytest.mark.parametrize(
        ("role", "command", "link", "message"),
        [
            ("coordinator", "bundles", "outbox", msg.OUTPUT_OUTSIDE),
            ("coordinator", "invite", "outbox/site_b", msg.OUTPUT_OUTSIDE),
            ("site", "destroy", "outbox", msg.OUTPUT_OUTSIDE),
            ("site", "select", "site_a.log", msg.LOG_OPEN_FAILED),
        ],
    )
    def test_links_confined(
        self, tmp_path: Path, role: str, command: str, link: str, message: Message
    ) -> None:
        """A command never writes or deletes through a link out of the workspace.

        It stops, and leaves the workspace as it was too.
        """
        study, outside = tmp_path / "study", tmp_path / "elsewhere"
        if command == "invite":  # It makes the workspace.
            study.mkdir()
            write_yaml(study / "project.yml", PROJECT_SETTINGS | with_sites(SITES))
        else:
            make_workspace(study, role=role, project=with_sites(SITES))
        if command == "bundles":
            save_public_keys(study, SITES)
        outside.mkdir()
        write_text(outside / "keep.txt", "keep\n")
        is_log = link.endswith(".log")
        shutil.rmtree(study / "outbox", ignore_errors=True)
        (study / link).parent.mkdir(exist_ok=True)
        try:
            (study / link).symlink_to(
                outside / "keep.txt" if is_log else outside,
                target_is_directory=not is_log,
            )
        except OSError:
            pytest.skip("This system does not allow symbolic links")
        before = {name for name in files_in(study) if not name.endswith(".log")}
        rc, output = run_in(study, [command], DESTROY_YES)
        assert files_in(outside) == ["keep.txt"], output
        assert read_text(outside / "keep.txt") == "keep\n", output
        assert rc == 1, output
        assert shows(message, output), output
        after = {name for name in files_in(study) if not name.endswith(".log")}
        assert after == before, output

    @pytest.mark.parametrize(
        "change",
        [
            lambda path: write_text(path, "new\n"),
            lambda path: write_text(path, "new\n", replace=True),
            lambda path: _entered(_io.for_writing_together(path)),
            lambda path: _entered(_io.for_writing_folder(path)),
            lambda path: _entered(_io.temporary_folder(path.parent)),
            lambda path: _io.for_appending(path).close(),
            lambda path: _io.rename_new(path, _io.workspace() / "taken.txt"),
            lambda path: _io.rename_new(_io.workspace() / "own.txt", path),
            _io.remove,
            _io.make_folder,
            _io.remove_folder,
        ],
        ids=[
            *("write", "replace", "together", "folder", "temporary", "append"),
            *("take", "give", "remove", "make folder", "remove folder"),
        ],
    )
    def test_changes_confined(
        self, tmp_path: Path, change: Callable[[Path], object]
    ) -> None:
        """Nothing that changes a file or folder does so outside the workspace.

        This holds for a path through a link, one with "..", and an absolute
        one. A link to another folder of the workspace can be used.
        """
        study, outside = tmp_path / "study", tmp_path / "elsewhere"
        (study / "inside").mkdir(parents=True)
        write_text(study / "own.txt", "own\n")
        (outside / "empty").mkdir(parents=True)
        write_text(outside / "keep.txt", "keep\n")
        before = files_in(study), files_in(outside)
        with contextlib.chdir(study), _io.confined():
            for name in ("keep.txt", "empty", "new"):
                for path in (outside / name, study / ".." / "elsewhere" / name):
                    with pytest.raises(_io.OutsideWorkspaceError):
                        change(path)
        assert (files_in(study), files_in(outside)) == before
        try:
            (study / "out").symlink_to(outside, target_is_directory=True)
            (study / "in").symlink_to(study / "inside", target_is_directory=True)
        except OSError:
            pytest.skip("This system does not allow symbolic links")
        with contextlib.chdir(study), _io.confined():
            for name in ("keep.txt", "empty", "new"):
                with pytest.raises(_io.OutsideWorkspaceError):
                    change(study / "out" / name)
            write_text(study / "in" / "new.txt", "new\n")
        assert files_in(outside) == before[1]
        assert read_text(outside / "keep.txt") == "keep\n"
        assert (study / "inside" / "new.txt").exists()

    @pytest.mark.parametrize("name", ["/etc/x", "C:x", "C:\\x", "\\\\server\\share\\x"])
    def test_windows_names_confined(
        self, name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Names with a Windows drive or root are outside the workspace."""
        monkeypatch.setattr("pprl_kit._io.Path", PureWindowsPath)
        with pytest.raises(ValueError) as raised:  # noqa: PT011 (the message is checked below)
            validated_name(name, key="patients")
        assert str(raised.value) == msg.NAME_OUTSIDE(what="`patients`", name=name)

    # =========================================================================
    # GUARANTEE: Other users have no access to what pprl makes
    # =========================================================================

    @pytest.mark.skipif(os.name == "nt", reason="needs POSIX permissions")
    @pytest.mark.parametrize(
        "make",
        [
            lambda path: write_text(path, "new\n"),
            lambda path: write_text(path, "new\n", replace=True),
            _written_together,
            _written_in_folder,
            _appended,
            _io.make_folder,
        ],
        ids=["write", "replace", "together", "folder", "append", "make folder"],
    )
    @pytest.mark.usefixtures("no_umask")
    def test_made_private(self, tmp_path: Path, make: Callable[[Path], object]) -> None:
        """Every file and folder is private, whatever the computer's own default.

        This includes each folder made on the way. A folder that was already
        there keeps its permissions, and so does a file that is added to.
        """
        theirs = tmp_path / "theirs"
        theirs.mkdir()
        write_text(tmp_path / "shared.log", "old\n")
        (tmp_path / "shared.log").chmod(0o664)
        make(theirs / "a" / "b" / "new")
        _io.for_appending(tmp_path / "shared.log").close()
        made = files_in(theirs)
        assert {"a", "a/b", "a/b/new"} <= set(made)
        assert not open_to_others(theirs, made)
        assert open_to_others(tmp_path, ["shared.log", "theirs"]) == [
            "664 shared.log",
            "777 theirs",
        ]

    # =========================================================================
    # GUARANTEE: Messages reveal no patient information and no secret
    # =========================================================================

    def test_messages_reveal_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No message, and no line of the log, quotes anything that must stay private.

        Private values are a patient's details, site data, the secret, and the
        hashing settings.

        Users may send their output to the coordinator. So messages name
        files, columns, row numbers and study_ids, but never values, and never
        a site's own ids. Each run below is rejected, or warns, because of a
        value marked SHOULD_NOT_APPEAR. That value is a patient's details or
        id, site data, a secret or a hashing setting, placed in a file or in
        the bundle. None of the output may contain it, including the report
        of an unexpected error.
        """
        hidden = "SHOULD_NOT_APPEAR"
        rows = (
            f"1,First Last,City,{hidden},{hidden},{hidden}\n"
            "2,???,City,MA,02101,1990-01-01\n"
        )
        header = "study_id,name,city,state,zip,dob\n"
        patients = "person_id,name,city,state,zip,dob\n" + rows
        repeated_ids = (
            "person_id,name,city,state,zip,dob\n"
            f"{hidden},A,B,MA,02101,1990-01-01\n{hidden},C,D,MA,02101,1990-01-01\n"
        )
        counter = iter(range(1000))

        def workspace(files: dict, role: str = "site", **settings: object) -> Path:
            """Make a workspace for ``role`` holding ``files``.

            The bundle gets ``settings``. Each file is given as a CSV file's
            text, or, for a pprl file, as its kind, its members as CSV texts,
            and its site. A tables file names a linkage file of one run of
            link as its input, and is locked to the merge agent's public key,
            as pprl pack locks it. A hash file is locked to the link agent's
            public key, as pprl hash locks it.
            """
            folder = tmp_path / f"workspace_{next(counter)}"
            make_workspace(folder, role=role, **cast("dict[str, Any]", settings))
            for name, text in files.items():
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                if isinstance(text, str):
                    write_text(folder / name, text)
                    continue
                kind, texts, site = text
                frames = {
                    member: read_strings_csv(io.StringIO(csv))
                    for member, csv in texts.items()
                }
                if kind == "hashes":
                    write_locked_hashes(
                        folder / name, frames["hashes"], provenance=provenance(site)
                    )
                    continue
                if kind == "tables":
                    write_locked_tables(
                        folder / name,
                        frames,
                        provenance=provenance(site),
                        inputs=[_linkage_of_one_run(site)],
                    )
                    continue
                _pprl_file.write(
                    folder / name, kind, frames, provenance=provenance(site)
                )
            return folder

        cleaned = ("clean", {"patients": header + rows}, "site_a")
        site = {"patients.csv": patients, "site_a.clean.pprl": cleaned}
        runs = [
            (workspace(site), ["hash"]),
            (workspace(site), ["clean"]),
            (workspace({"patients.csv": repeated_ids}), ["clean"]),
            (
                workspace(
                    {
                        "tables/scores.csv": f"person_id,score\n{hidden},{hidden}\n",
                        "site_a.clean.pprl": (
                            "clean",
                            {
                                "patients": header + rows,
                                "study_ids": "person_id,study_id\n1,1\n",
                                "not_hashed": "person_id,group_id\n",
                            },
                            "site_a",
                        ),
                    }
                ),
                ["pack"],
            ),
            (
                workspace({"malformed.csv": f'study_id,name\n1,"{hidden}\n'}),
                ["inspect", "malformed.csv"],
            ),
            (
                workspace(
                    {
                        f"site_{s}.hashes.pprl": (
                            "hashes",
                            {"hashes": f"study_id,hash\n1,{hidden}\n"},
                            f"site_{s}",
                        )
                        for s in ("a", "b")
                    },
                    role="link",
                ),
                ["link"],
            ),
        ]
        tables = {
            f"site_{s}.tables.pprl": (
                "tables",
                {"scores": f"person_key,score,date\n1,{hidden},{hidden}\n"},
                f"site_{s}",
            )
            for s in ("a", "b")
        }
        scale = {"column": "score", "scale": ["low", "high"]}
        for strategy, compared in (
            ({"highest": "score"}, "score"),
            ({"latest": "date"}, "date"),
            ({"earliest": "date"}, "date"),
            ({"top_ordinal": scale}, "score"),
        ):
            rules = {
                "score": {"prefer": [strategy]},
                "date": {"drop": True},
            }
            if compared == "date":
                rules["date"] = {"same_row_as": "score"}
            folder = workspace(
                tables,
                role="merge",
                tables={"scores": {"primary_key": ["person_id"], "columns": rules}},
            )
            runs.append((folder, ["merge"]))

        for folder, argv in runs:
            rc, output = run_in(folder, argv)
            assert rc in (0, 1), f"{argv} crashed:\n{output}"
            assert hidden not in output.upper(), f"{argv} showed:\n{output}"
            log = read_text(log_of(folder))
            assert hidden not in log.upper(), f"{argv} logged:\n{log}"

        # An unexpected error is reported by its kind and place, not its text.
        def broken(*_args: object, **_kwargs: object) -> Never:
            reason = f"{hidden}, born {hidden}"
            raise ValueError(reason)

        clean = (
            "clean",
            {"patients": header + "1,A,B,MA,02101,1990-01-01\n"},
            "site_a",
        )
        folder = workspace({"site_a.clean.pprl": clean})
        monkeypatch.setattr("pprl_kit._pprl_file.zlib.compressobj", broken)
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.UNEXPECTED, output), output
        assert hidden not in output.upper(), output
        assert hidden not in read_text(log_of(folder)).upper()

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def _generate_patients(
        self, tmp_path: Path, n: int, seed: int | str, prefix: str = "test"
    ) -> Path:
        """Generate synthetic patients as the cleaned file of the site ``prefix``."""
        output_file = f"{prefix}.clean.pprl"
        rc = synthesize_patients(
            tmp_path, n=n, site=prefix, seed=seed, output=output_file
        )
        assert rc == 0, f"synth failed with exit code {rc}"
        return tmp_path / output_file

    def _hash_patients(
        self,
        tmp_path: Path,
        patients_file: Path,
        secret_file: Path,
        output_name: str,
        site: str = "site_a",
    ) -> Path:
        """Hash a cleaned patient file with the given secret, as ``site``'s file.

        The records are the same, presented as that site's cleaned file.
        """
        cleaned = _pprl_file.read(patients_file)
        site_file = tmp_path / f"{site}_{patients_file.name}"
        if not site_file.exists():
            _pprl_file.write(
                site_file,
                "clean",
                cleaned.members,
                provenance=provenance(site),
            )
        rc = _hash.hash_records(
            patients=site_file.name,
            fields=SYNTH_FIELDS,
            secret=read_text(secret_file).strip(),
            output=output_name,
            hashing=HASHING,
            provenance=provenance(site),
            **call_kwargs(tmp_path),
        )
        assert rc == 0, f"hash failed with exit code {rc}"
        return tmp_path / output_name

    def _compute_phi_coefficient(self, hashes_a: Path, hashes_b: Path) -> float:
        """Compute the phi coefficient between two hash files."""
        df_a = members(hashes_a, "hashes")
        df_b = members(hashes_b, "hashes")

        all_a = bitarray()
        all_b = bitarray()
        for clk_a, clk_b in zip(df_a["hash"], df_b["hash"], strict=True):
            all_a += hash_from_text(clk_a)
            all_b += hash_from_text(clk_b)

        a = (~all_a & ~all_b).count()
        b = (all_a & ~all_b).count()
        c = (~all_a & all_b).count()
        d = (all_a & all_b).count()

        numerator = (a * d) - (b * c)
        denominator = ((a + b) * (c + d) * (a + c) * (b + d)) ** 0.5

        return numerator / denominator if denominator != 0 else 0
