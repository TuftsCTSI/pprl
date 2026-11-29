"""Run ``pprl unpack``: unlock the merged dataset at a recipient site.

The integration agent sends each recipient site a merged dataset file, locked to
the public key in the site's tables file. unpack unlocks it with the site's
private key, and writes each table as a CSV file in a new folder.

- unpack runs only at a site that its bundle makes a recipient.
- The merged file must have been made from the tables file that this site
  sent, which pprl pack left in its outbox. The merged file's lock proves
  nothing about who made it, so this check is what shows that its maker had
  this site's tables file.
- If any check fails, or the file does not unlock whole, nothing is written.
"""

from typing import TYPE_CHECKING

from . import _locking
from . import _messages as msg
from ._inputs import check_output, check_pprl_input
from ._io import display_name
from ._messages import Label
from ._pprl_file import PprlFileError, lineage_ids
from ._ui import ValidationContext, finish_progress, ok_user

if TYPE_CHECKING:
    from pathlib import Path

# The steps of unpack's progress bar, with each step's share of the bar.
STEPS = ((msg.STEP_UNLOCKING, 1),)


def unpack(
    merged: str | None = None,
    private_key: str | None = None,
    tables: str | None = None,
    output: str | None = None,
    *,
    recipient: object = None,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Unlock a recipient site's merged dataset file into a folder of CSV files.

    Parameters
    ----------
    merged : str
        Filename of the merged dataset file the integration agent sent.
    private_key : str
        Filename of the site's private key file, which unlocks it.
    tables : str
        Filename of the tables file that pprl pack wrote, and the site sent
        to the integration agent. The merged file must have been made from it.
    output : str
        Name of the new folder to write each table to, as <table>.csv (in
        output_folder).
    recipient : bool
        Whether the site's bundle makes it a recipient site.
    provenance : dict
        The ``project``, bundle ``set`` and ``site`` that every file must
        belong to.

    Returns
    -------
    int
        0 on success, 1 on validation failure.
    """
    ctx = ValidationContext()
    site = provenance["site"]
    if recipient is not True:
        return ctx.fail_once(Label.RECIPIENT, msg.UNPACK_NOT_RECIPIENT(site=site))
    out_path = check_output(ctx, Label.OUTPUT_FOLDER, "output", output, output_folder)
    merged_file = check_pprl_input(
        ctx,
        Label.MERGED_FILE,
        merged,
        data_folder,
        "merged",
        provenance=provenance,
        site=site,
        lazy=True,
    )
    private_file = check_pprl_input(
        ctx,
        Label.PRIVATE_KEY,
        private_key,
        data_folder,
        "private_key",
        provenance=provenance,
        site=site,
    )
    tables_file = check_pprl_input(
        ctx,
        Label.TABLES_FILE,
        tables,
        data_folder,
        "tables",
        provenance=provenance,
        site=site,
        lazy=True,
    )
    if (
        merged_file
        and tables_file
        and lineage_ids(merged_file.header["inputs"], "tables").get(site)
        != tables_file.id
    ):
        ctx.fail(
            Label.MERGED_FILE,
            msg.UNPACK_OTHER_TABLES(merged=merged, tables=tables),
        )
    rows = None
    if not ctx.has_failures:
        # These are None only after a failure.
        if merged_file is None or private_file is None or out_path is None:
            raise AssertionError
        with ctx.attempt(Label.MERGED_FILE, PprlFileError):
            rows = _locking.unlock_merged(merged_file, private_file, out_path)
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
