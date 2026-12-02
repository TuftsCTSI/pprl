"""Run ``pprl unpack``: unlock the merged dataset in the recipient's workspace.

The merge agent sends the recipient a merged dataset file, locked to the
recipient's public key and signed with the merge agent's signing key.
unpack checks the signature with the merge agent's public signing key, from
the recipient's key file, then unlocks the file with the recipient's
private key, and writes each table as a CSV file in a new folder.

- unpack runs only in the recipient's workspace.
- The merged file, the key file and the private key must belong to this
  workspace's project and bundle set.
- A file that the merge agent did not sign, or that has changed since, is
  refused before anything is unlocked.
- If any check fails, or the file does not unlock whole, nothing is written.
"""

from typing import TYPE_CHECKING

from . import _locking
from . import _messages as msg
from ._inputs import check_output, check_pprl_input
from ._io import display_name
from ._messages import Label
from ._pprl_file import PprlFileError
from ._shared import Role
from ._ui import ValidationContext, finish_progress, ok_user

if TYPE_CHECKING:
    from pathlib import Path

    from ._pprl_file import PprlFile


def unpack(
    merged: str | None = None,
    keys: str | None = None,
    private_key: str | None = None,
    output: str | None = None,
    *,
    role: object = None,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Unlock the recipient's merged dataset file into a folder of CSV files.

    Parameters
    ----------
    merged : str
        Filename of the merged dataset file the merge agent sent.
    keys : str
        Filename of the recipient's key file, which holds the merge agent's
        public signing key.
    private_key : str
        Filename of the recipient's private key file, which unlocks it.
    output : str
        Name of the new folder to write each table to, as <table>.csv (in
        output_folder).
    role : str
        The role of the workspace's bundle, which must be the recipient.
    provenance : dict
        The ``project`` and bundle ``set`` that every file must belong to.

    Returns
    -------
    int
        0 on success, 1 on validation failure.
    """
    ctx = ValidationContext()
    if role != Role.RECIPIENT:
        return ctx.fail_once(Label.RECIPIENT, msg.UNPACK_NOT_RECIPIENT())
    out_path = check_output(ctx, Label.OUTPUT_FOLDER, "output", output, output_folder)
    merged_file = check_pprl_input(
        ctx,
        Label.MERGED_FILE,
        merged,
        data_folder,
        "merged",
        provenance=provenance,
        lazy=True,
    )
    key_file = _check_key_file(ctx, keys, data_folder, provenance)
    private_file = check_pprl_input(
        ctx,
        Label.PRIVATE_KEY,
        private_key,
        data_folder,
        "private_key",
        provenance=provenance,
    )
    rows = None
    if not ctx.has_failures:
        # These are None only after a failure.
        if merged_file is None or private_file is None or out_path is None:
            raise AssertionError
        if key_file is None:
            raise AssertionError
        with ctx.attempt(Label.MERGED_FILE, PprlFileError):
            rows = _locking.unlock_merged(merged_file, private_file, key_file, out_path)
    if ctx.conclude():
        return 1
    if rows is None or out_path is None:  # Only after a failure
        raise AssertionError
    finish_progress()
    ok_user(
        msg.UNPACKED(
            name=merged,
            count=len(rows),
            output=display_name(out_path) + "/",
        )
    )
    return 0


def _check_key_file(
    ctx: ValidationContext,
    keys: object,
    data_folder: Path | str,
    provenance: dict,
) -> PprlFile | None:
    """Check the recipient's key file. Return the PprlFile, or None.

    The file must be complete, belong to this project and bundle set, and
    hold a usable public signing key for the merge agent.
    """
    key_file = check_pprl_input(
        ctx, Label.KEY_FILE, keys, data_folder, "keys", provenance=provenance
    )
    if key_file is None:
        return None
    with ctx.attempt(Label.KEY_FILE, PprlFileError) as attempt:
        _locking.check_verifier(key_file)
    return None if attempt.failed else key_file
