"""Run ``pprl unpack``: unlock the merged dataset in the recipient's workspace.

The merge agent sends the recipient a merged dataset file, locked to the
recipient's public key and signed with the merge agent's signing key.
unpack checks the signature with the merge agent's public signing key, from
the recipient's bundle, then unlocks the file with the recipient's
private key, and writes each table as a CSV file in a new folder.

- unpack runs only in the recipient's workspace.
- The merged file and the bundle must belong to this workspace's project
  and bundle set, and the private key to its project.
- A file that the merge agent did not sign, or that has changed since, is
  refused before anything is unlocked.
- If any check fails, or the file does not unlock whole, nothing is written.
- Once every table is written, unpack deletes the merged dataset file,
  which nothing else can use. For a recipient who is also the merge agent,
  it deletes the sites' tables files that the merged file was made from too.
"""

from typing import TYPE_CHECKING

from . import _locking
from . import _messages as msg
from ._inputs import check_output, check_pprl_input, delete_spent, opened_bundle
from ._io import display_name
from ._messages import Label
from ._pprl_file import PprlFileError, lineage_ids
from ._shared import Role, present
from ._ui import ValidationContext, fact, finish_progress, ok_user

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def unpack(
    merged: str | None = None,
    bundle: str | None = None,
    private_key: str | None = None,
    output: str | None = None,
    tables: Callable[[str], str] | None = None,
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
        Filename of the merged dataset file the merge agent sent. unpack
        deletes it once the folder is written.
    bundle : str
        Filename of the recipient's bundle, which holds the merge agent's
        public signing key.
    private_key : str
        Filename of the recipient's private key file, which unlocks it.
    output : str
        Name of the new folder to write each table to, as <table>.csv (in
        output_folder).
    tables : callable, optional
        For a recipient who merged the sites' tables, the name of a site's
        tables file, given the site. unpack deletes each one that the merged
        file was made from, once the folder is written.
    role : str
        The role of the workspace's bundle, which must be the recipient.
    provenance : dict
        The ``project`` and ``bundle_set`` that every file must belong to.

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
    private_file = check_pprl_input(
        ctx,
        Label.PRIVATE_KEY,
        private_key,
        data_folder,
        "private_key",
        provenance=provenance,
    )
    key_file = opened_bundle(
        ctx,
        bundle,
        private_file,
        data_folder,
        provenance,
        role=Role.RECIPIENT,
        check=_locking.check_verifier,
    )
    rows = None
    if not ctx.has_failures:
        # These are None only after a failure.
        merged_file, private_file = present(merged_file), present(private_file)
        key_file, out_path = present(key_file), present(out_path)
        with ctx.attempt(Label.MERGED_FILE, PprlFileError):
            rows = _locking.unlock_merged(merged_file, private_file, key_file, out_path)
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    rows, out_path = present(rows), present(out_path)
    finish_progress()
    fact("tables", rows)
    ok_user(msg.UNPACKED(name=merged, output=display_name(out_path) + "/"))
    merged_file = present(merged_file)
    spent = [merged_file.path]
    if tables is not None:
        made_from = lineage_ids(merged_file.header["inputs"], "tables")
        spent += [merged_file.path.parent / tables(site) for site in made_from]
    delete_spent(spent)
    return 0
