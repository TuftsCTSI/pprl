"""Check project.yml, and write the bundles and secrets made from it.

The coordinator writes project.yml in a new folder, and runs ``pprl init``
there to make the folder their workspace:

    name: Study 2026
    id: person_id                    # each site's id column
    sites: [site_a, site_b, site_c]  # also merge's tie-breaking order,
                                     # the definitive site first
    fields: {name: 0.5, dob: {weight: 0.25, type: date}}
    hash_length: 1024                # bits in each hash
    fill_ratio: 1.0                  # bits set by all fields / hash_length
    threshold: 0.80
    expected_overlap: 0.20           # a guess at the share of the smaller
                                     # site's records that link
    secret_check: true               # whether link runs the same-secret check
    tables: {...}                    # each table's selection and merge rules

``pprl bundles`` then writes one bundle for each site, each agent and the
recipient into the workspace's outbox, in the folder of the role it is for:
outbox/site_a/site_a.bundle.pprl, outbox/link/link.bundle.pprl,
outbox/merge/merge.bundle.pprl, outbox/recipient/recipient.bundle.pprl and
so on. Each bundle holds only its role's settings:

- A site's bundle gives each table's columns, its primary key, and the rules that
  ``pprl select`` applies.
- The link agent's bundle gives the linkage settings, and no tables.
- The merge agent's bundle gives the merge rules, without the selection
  rules.
- The recipient's bundle holds no settings of its own.

The project's id is the workspace's. The bundle set is a new id on each
run. The release is the installed pprl's.

No bundle holds the secret. Each role's ``pprl init`` writes its public
key. The coordinator saves the public keys in this workspace, as
site_a.public_key.pprl, link.public_key.pprl, merge.public_key.pprl,
recipient.public_key.pprl and so on. ``pprl secrets`` then makes one new
secret and locks it to each site's public key, with both agents' public
keys beside it. It writes outbox/site_a/site_a.secret.pprl and the others,
and keeps no copy. It also writes the merge agent's key file,
outbox/merge/merge.keys.pprl, which holds the recipient's public key, and
the recipient's, outbox/recipient/recipient.keys.pprl, which holds the
merge agent's public signing key.
"""

import uuid
from typing import TYPE_CHECKING, cast

from . import _bundle, _locking, _pprl_file, _wording
from . import _messages as msg
from ._bundle import RESERVED_SITES, bundle_name
from ._config import load_config
from ._inputs import (
    check_fields,
    check_fill_ratio,
    check_hash_length,
    check_id_column,
    check_number_in_range,
    check_pprl_input,
    check_project_salt,
    check_record_salt,
    check_sites,
    check_xor_folds,
    new_secret,
)
from ._io import display_name, for_writing_together
from ._merge_checks import check_table, check_tables
from ._merge_rules import table_columns
from ._messages import Label
from ._pprl_file import PprlFileError, file_name
from ._rules import check_site_tables
from ._shared import (
    AGENTS,
    PROJECT_FILE,
    RELEASE,
    Member,
    Role,
    is_number,
    is_text,
    outbox,
)
from ._ui import ValidationContext, add_work, advance, finish_progress, ok_user

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from ._pprl_file import PprlFile
    from ._workspace import Marker

PROJECT_KEYS = (
    "name",
    "id",
    "sites",
    "fields",
    "hash_length",
    "fill_ratio",
    "xor_folds",
    "project_salt",
    "record_salt",
    "threshold",
    "expected_overlap",
    "secret_check",
    "tables",
)
# The roles that pprl secrets writes a key file for.
_KEY_FILES = (Role.MERGE, Role.RECIPIENT)
# The roles other than the sites that get a bundle.
BUNDLE_ROLES = (*AGENTS, Role.RECIPIENT)
# The table settings that pprl select applies. Only the sites' bundles hold
# them.
SELECTION_KEYS = ("keep", "censor")


def _check_name(ctx: ValidationContext, name: object) -> bool:
    """Check `name`, the project's name as people call it."""
    if is_text(name):
        return True
    ctx.fail(Label.PROJECT_NAME, msg.PROJECT_NAME_INVALID(value=_wording.shown(name)))
    return False


def _check_expected_overlap(ctx: ValidationContext, value: object) -> None:
    """Check `expected_overlap`, the coordinator's guess at how much links.

    It is the share of the smaller site's records expected to link, one
    share for every pair of sites: a number above 0, up to 1. It is a guess,
    so pprl never stops for it.
    """
    if not (is_number(value) and 0 < value <= 1):
        ctx.fail(
            Label.EXPECTED_OVERLAP,
            msg.EXPECTED_OVERLAP_INVALID(value=_wording.shown(value)),
        )


def _check_secret_check(ctx: ValidationContext, value: object) -> None:
    """Check `secret_check`, which says whether link runs the same-secret check.

    The coordinator must give it, as true or false. A project that uses
    `record_salt` turns the check off, since salting each record makes it fail.
    """
    if not isinstance(value, bool):
        ctx.fail(
            Label.SECRET_CHECK,
            msg.SECRET_CHECK_INVALID(value=_wording.shown(value)),
        )


def roles_sent_to(sites: list[str], roles: Iterable[str] = BUNDLE_ROLES) -> list:
    """List the roles the coordinator sends files to, as (role, site).

    The list has each site first, then each of ``roles``, which have no site.
    By default, ``roles`` is the agents and the recipient, which get one
    bundle each.

    >>> [(str(role), site) for role, site in roles_sent_to(["site_a"])]
    [('site', 'site_a'), ('link', None), ('merge', None), ('recipient', None)]
    """
    return [(Role.SITE, site) for site in sites] + [(r, None) for r in roles]


def _bundle_names(sites: list[str]) -> dict[str, str]:
    """Map each role to its bundle's file name: the sites, then the others."""
    return {
        site or role: bundle_name(role, site) for role, site in roles_sent_to(sites)
    }


def _site_tables(tables: dict) -> dict:
    """Return each table's settings for a site's bundle.

    These are the table's columns, its primary key, and the rules that pprl
    select applies to it.
    """
    return {
        name: {
            "columns": table_columns(rules),
            "primary_key": rules["primary_key"],
            "keep": rules.get("keep", []),
            "censor": rules.get("censor", []),
        }
        for name, rules in tables.items()
    }


def _merge_tables(tables: dict) -> dict:
    """Return each table's merge rules, for the merge agent's bundle."""
    return {
        name: {key: value for key, value in rules.items() if key not in SELECTION_KEYS}
        for name, rules in tables.items()
    }


def _bundles(project: dict, sites: list[str], project_id: str) -> dict[str, dict]:
    """Return each bundle's contents, keyed by its path in the outbox.

    Each bundle holds its role's settings from
    project.yml. A site's bundle also holds the site's own name. Each bundle
    holds only the table rules that its role applies.
    """
    common = {
        "project": {"id": project_id, "name": project["name"]},
        "bundle_set": str(uuid.uuid4()),
        "release": RELEASE,
    }
    tables = {
        Role.SITE: _site_tables(project["tables"]),
        Role.MERGE: _merge_tables(project["tables"]),
    }
    bundles = {}
    for role, site in roles_sent_to(sites):
        settings = (
            {"xor_folds": 0, "project_salt": None, "record_salt": None}
            | project
            | {
                "sites": sites,
                "site": site,
                "tables": tables.get(role),
            }
        )
        bundles[outbox(site or role, bundle_name(role, site))] = common | {
            "role": role,
            **{key: settings[key] for key in _bundle.ROLE_KEYS[role]},
        }
    return bundles


def check_project(ctx: ValidationContext, project: dict) -> bool:
    """Check every setting in project.yml. Return whether its sites are usable."""
    _check_name(ctx, project.get("name"))
    id_ok = check_id_column(ctx, project.get("id"), project.get("fields"))
    sites_ok = check_sites(
        ctx, project.get("sites"), msg.SITES_NOT_LIST, 2, RESERVED_SITES
    )
    check_fields(ctx, project.get("fields"))
    check_hash_length(ctx, project.get("hash_length"), project.get("fields"))
    check_fill_ratio(ctx, project.get("fill_ratio"))
    check_xor_folds(ctx, project.get("xor_folds", 0), project.get("hash_length"))
    check_project_salt(ctx, project.get("project_salt"))
    check_record_salt(ctx, project.get("record_salt"), project.get("fields"))
    check_number_in_range(
        ctx, Label.THRESHOLD, msg.THRESHOLD_INVALID, project.get("threshold")
    )
    _check_expected_overlap(ctx, project.get("expected_overlap"))
    _check_secret_check(ctx, project.get("secret_check"))
    id_column = project["id"] if id_ok else None
    if check_tables(ctx, project.get("tables"), id_column):
        check_site_tables(
            ctx, _site_tables(project["tables"]), id_column, Label.SELECTION
        )
        if id_column is not None:
            for name, rules in _merge_tables(project["tables"]).items():
                check_table(ctx, name, rules, id_column)
    return sites_ok


def write_bundles(marker: Marker, folder: Path) -> int:
    """Run ``pprl bundles``: write every role's bundle to the outbox.

    Check project.yml in the workspace ``folder``, whose marker is
    ``marker``. Then write the bundles for the workspace's project. Return
    the exit code.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project

    ctx = ValidationContext()
    if check_project(ctx, project):
        for who, name in _bundle_names(project["sites"]).items():
            label = Label.BUNDLE(who=who)
            if (folder / outbox(who, name)).exists():
                ctx.fail(label, msg.BUNDLE_EXISTS(name=outbox(who, name)))
    if ctx.conclude():
        return 1

    bundles = _bundles(project, project["sites"], marker.project)
    add_work(len(bundles))
    with for_writing_together(*(folder / path for path in bundles)):
        for path, contents in bundles.items():
            _bundle.write(folder / path, contents)
            advance()
    finish_progress()
    ok_user(
        msg.WROTE_BUNDLES(
            names=_wording.listed(display_name(folder / p) for p in bundles)
        )
    )
    return 0


def _public_keys(
    ctx: ValidationContext, sites: list[str], folder: Path, project: str
) -> dict[str, PprlFile]:
    """Read the public key of each of ``sites``, both agents and the recipient.

    The keys are saved in the coordinator's workspace ``folder``, and must
    belong to the project with id ``project``, and to one bundle set. Return
    each key that can be read, by its owner; ``ctx`` records each problem.
    """
    # Each role whose public key is read, with its site, if it is one.
    owners = {**{site: site for site in sites}, **dict.fromkeys(BUNDLE_ROLES)}
    found = {}
    for owner, site in owners.items():
        key = check_pprl_input(
            ctx,
            Label.OWNER_KEY(owner=owner),
            file_name("public_key", owner),
            folder,
            "public_key",
            provenance={"project": project},
            site=site,
        )
        if key:
            found[owner] = key
    if len({key.header["bundle_set"] for key in found.values()}) > 1:
        ctx.fail(Label.KEYS, msg.KEYS_OF_SEVERAL_SETS())
    return found


def _written(
    ctx: ValidationContext, sites: list[str], found: dict[str, PprlFile]
) -> dict[str, tuple[dict, list[PprlFile]]]:
    """Make the ``key`` member of each file that pprl secrets writes.

    ``found`` holds the public keys, by owner. Lock one new secret to each of
    ``sites``' keys, with both agents' keys beside it. Give the merge agent
    the recipient's public key, and the recipient the merge agent's public
    signing key. Return each member, with the files it is made from, by the
    role it is for; ``ctx`` records each problem.
    """
    agents, written = {}, {}
    for role in AGENTS:
        if key := found.get(role):
            with ctx.attempt(Label.OWNER_KEY(owner=role), PprlFileError):
                agents[role] = _locking.public_key(key)
    if key := found.get(Role.MERGE):
        with ctx.attempt(Label.OWNER_KEY(owner=Role.MERGE), PprlFileError):
            written[Role.RECIPIENT] = {"signing": _locking.signing_key(key)}, [key]
    if key := found.get(Role.RECIPIENT):
        with ctx.attempt(Label.OWNER_KEY(owner=Role.RECIPIENT), PprlFileError):
            written[Role.MERGE] = {"public": _locking.public_key(key)}, [key]
    if len(agents) < len(AGENTS):
        return written
    secret = new_secret()
    of_agents = [found[role] for role in AGENTS]
    for site in sites:
        if key := found.get(site):
            with ctx.attempt(Label.OWNER_KEY(owner=site), PprlFileError):
                member = _locking.lock(secret, key, agents)
                written[site] = member, [key, *of_agents]
    return written


def write_secrets(marker: Marker, folder: Path) -> int:
    """Run ``pprl secrets``: lock a new secret, and write the key files.

    Make one new secret. Lock it to the public key of each site in
    project.yml, with both agents' public keys beside it; the keys are saved
    in the workspace ``folder``, whose marker is ``marker``. Write each
    site's secret file to the outbox, with the merge agent's key file, which
    holds the recipient's public key, and the recipient's, which holds the
    merge agent's public signing key. The secret is not kept anywhere else,
    so each run makes a different secret. Return the exit code.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project

    ctx = ValidationContext()
    sites = project.get("sites")
    if not check_sites(ctx, sites, msg.SITES_NOT_LIST, 2, RESERVED_SITES):
        sites = []
    sites = cast("list[str]", sites)  # check_sites has already ensured a list
    found = _public_keys(ctx, sites, folder, marker.project)
    names = {
        **{site: outbox(site, file_name("secret", site)) for site in sites},
        **{role: outbox(role, file_name("keys", role)) for role in _KEY_FILES},
    }
    for owner, name in names.items():
        if (folder / name).exists():
            ctx.fail(Label.OWNER_KEY(owner=owner), msg.SECRET_EXISTS(name=name))
    written = _written(ctx, sites, found)
    if ctx.conclude():
        return 1

    paths = {owner: folder / name for owner, name in names.items()}
    add_work(len(paths))
    with for_writing_together(*paths.values()):
        for owner, path in paths.items():
            member, inputs = written[owner]
            _pprl_file.write(
                path,
                "keys" if owner in _KEY_FILES else "secret",
                {Member.KEY: member},
                provenance=inputs[0].header,
                inputs=inputs,
            )
            advance()
    finish_progress()
    ok_user(
        msg.WROTE_SECRETS(
            names=_wording.listed(display_name(path) for path in paths.values())
        )
    )
    return 0
