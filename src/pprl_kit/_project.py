"""Check project.yml, and write the invitations and bundles made from it.

The coordinator writes project.yml in a new folder, and runs ``pprl init``
there to make the folder their workspace:

    name: Study 2026
    pprl_version: 5.0.0              # the pprl-kit that everyone installs
    output: merged_dataset           # what the project produces
    people:                          # each participant, and what they hold
      - {name: Jo Example, email: jo@example.org, role: coordinator}
      - {name: Ana Example, email: ana@example.org, site: site_a}
      - ...                          # every site, link, merge and recipient
    waive_role_separation: false     # true only for a combination of roles
    patient_id: person_id            # each site's id column
    fields:                          # what is hashed
      dob: {type: date, weight: 0.25, required: false}
    hashing:
      hash_length: 1024              # bits in each hash
      fill_ratio: 1.0                # bits set by all fields / hash_length
      xor_folds: 0
      project_salt: null
      record_salt: null
    linkage:
      threshold: 0.80
      expected_overlap: 0.20         # a guess at the share of the smaller
                                     # site's records that link
    site_priority: [site_a, site_b]  # merge's tie-breaking order, the
                                     # definitive site first
    tables: {...}                    # each table's selection and merge rules

It gives every setting, even one that the project does not use, so nothing
about the project is left to a default. `pprl_version` is the release of
pprl-kit that is running, and that every guide installs from PyPI. The
sites are in the order of
`people`, which only `site_priority` overrides, for the merge.

``pprl invite`` then writes one invitation for each site, each agent and the
recipient into the workspace's outbox, in the folder of the role it is for:
outbox/site_a/site_a.invitation.pprl, outbox/link/link.invitation.pprl and
so on. Each carries the public half of the coordinator's signing key, which
``pprl init`` made. Otherwise ``pprl invite`` needs only the project's
name, pprl version, output and people, so the coordinator can send the
invitations while still choosing the other settings. Each role's
``pprl init`` makes a workspace and a key pair from its invitation, and
the role sends its public key to the coordinator, who saves the public
keys in this workspace, as site_a.public_key.pprl, link.public_key.pprl,
merge.public_key.pprl, recipient.public_key.pprl and so on.

Once every public key is saved and the settings are final, ``pprl bundles``
writes one bundle for each role into the outbox in the same way:
outbox/site_a/site_a.bundle.pprl, outbox/link/link.bundle.pprl,
outbox/merge/merge.bundle.pprl, outbox/recipient/recipient.bundle.pprl and
so on. Each bundle holds only its role's settings:

- A site's bundle gives each table's columns, its primary key, the rules that
  ``pprl select`` applies, and the columns that merge will compare.
- The link agent's bundle gives the linkage settings, and no tables.
- The merge agent's bundle gives the merge rules, without the selection
  rules.
- The recipient's bundle holds no settings of its own.

Each bundle also holds the keys its role needs. ``pprl bundles`` makes one
new secret, and puts it in each site's bundle, with both agents' public
keys; it keeps no copy. The link agent's bundle holds each site's public
key, the merge agent's the recipient's public key, and the recipient's the
merge agent's public signing key. Each bundle is locked, whole, to its
owner's public key, so a bundle sent to the wrong person cannot be opened,
and signed with the coordinator's signing key, so nobody else can make one.

The project's id is the workspace's. The bundle set is a new id on each
run, and each run makes a new secret. The keys belong to no bundle set, so
the coordinator can write a new set of bundles without new keys. The
release is the installed pprl's.
"""

import uuid
from typing import TYPE_CHECKING, cast

from . import _bundle, _encoding, _locking, _wording
from . import _messages as msg
from ._bundle import bundle_name, invitation_name
from ._config import load_config
from ._inputs import (
    check_fields,
    check_id_column,
    check_number_in_range,
    check_pprl_input,
    checked_key_file,
    new_secret,
)
from ._io import display_name, for_writing_together
from ._merge_checks import (
    SELECTION_KEYS,
    check_table,
    check_tables,
    site_comparisons,
)
from ._merge_rules import table_columns
from ._messages import Label
from ._people import Person, check_people, sites_of
from ._pprl_file import PprlFileError, file_name
from ._process import OUTPUTS
from ._rules import check_site_tables
from ._settings import form_problems
from ._shared import (
    AGENTS,
    PROJECT_FILE,
    RELEASE,
    Role,
    is_number,
    is_text,
    outbox,
    present,
)
from ._ui import ValidationContext, add_work, advance, fact, finish_progress, ok_user

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from ._messages import Message
    from ._pprl_file import PprlFile
    from ._workspace import Marker

PROJECT_KEYS = (
    "name",
    "pprl_version",
    "output",
    "people",
    "waive_role_separation",
    "patient_id",
    "fields",
    "hashing",
    "linkage",
    "site_priority",
    "tables",
)
LINKAGE_KEYS = ("threshold", "expected_overlap")
# The roles other than the sites that get a bundle.
BUNDLE_ROLES = (*AGENTS, Role.RECIPIENT)


def _check_name(ctx: ValidationContext, name: object) -> bool:
    """Check `name`, the project's name as people call it."""
    if is_text(name):
        return True
    ctx.fail(Label.PROJECT_NAME, msg.PROJECT_NAME_INVALID(value=_wording.shown(name)))
    return False


def _check_output(ctx: ValidationContext, output: object) -> bool:
    """Check `output`, what the project produces. Return whether it is valid."""
    if output in OUTPUTS:
        return True
    ctx.fail(
        Label.PROJECT_OUTPUT,
        msg.OUTPUT_INVALID(
            allowed=_wording.listed(OUTPUTS), value=_wording.shown(output)
        ),
    )
    return False


def _check_participants(ctx: ValidationContext, project: dict) -> list[Person] | None:
    """Check `output`, `people` and `waive_role_separation`.

    Return the people, or None if they can't be used; ``ctx`` records each
    problem.
    """
    if "output" in project:
        _check_output(ctx, project["output"])
    if "people" not in project:
        return None
    # A missing waiver is reported with the other missing settings.
    waive = project.get("waive_role_separation", False)
    return check_people(ctx, project["people"], waive)


def _check_site_priority(
    ctx: ValidationContext, priority: object, sites: list[str] | None
) -> None:
    """Check `site_priority`: every one of ``sites`` once, in any order.

    ``sites`` is None if the sites in `people` can't be used, and then only
    the form of the list is checked.
    """
    names = isinstance(priority, list) and all(isinstance(s, str) for s in priority)
    if names and (sites is None or sorted(priority) == sorted(sites)):
        return
    ctx.fail(
        Label.SITE_PRIORITY,
        msg.SITE_PRIORITY_INVALID(
            value=_wording.shown(priority),
            sites=_wording.listed(sites or ["those in `people`"]),
        ),
    )


def _check_pprl_version(ctx: ValidationContext, version: object) -> None:
    """Check `pprl_version`: the release of pprl-kit that is running."""
    if version == RELEASE:
        return
    ctx.fail(
        Label.PPRL_VERSION,
        msg.PPRL_VERSION_INVALID(value=_wording.shown(version), release=RELEASE),
    )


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


def roles_sent_to(sites: list[str], roles: Iterable[str] = BUNDLE_ROLES) -> list:
    """List the roles the coordinator sends files to, as (role, site).

    The list has each site first, then each of ``roles``, which have no site.
    By default, ``roles`` is the agents and the recipient, which get one
    bundle each.

    >>> [(str(role), site) for role, site in roles_sent_to(["site_a"])]
    [('site', 'site_a'), ('link', None), ('merge', None), ('recipient', None)]
    """
    return [(Role.SITE, site) for site in sites] + [(r, None) for r in roles]


def _outbox_paths(sites: list[str], name: Callable[[str, str | None], str]) -> dict:
    """Map each role to its file's path in the outbox: the sites, then the others.

    ``name`` gives the file's name from the role and site, such as
    bundle_name.
    """
    return {
        site or role: outbox(site or role, name(role, site))
        for role, site in roles_sent_to(sites)
    }


def site_tables(tables: dict) -> dict:
    """Return each table's settings for a site's bundle.

    These are the table's columns, its primary key, the rules that pprl
    select applies to it, and what merge will compare in it (see _rules).
    """
    return {
        name: {
            "columns": table_columns(rules),
            "primary_key": rules["primary_key"],
            "keep": rules["keep"],
            "censor": rules["censor"],
            **site_comparisons(rules, rules["censor"]),
        }
        for name, rules in tables.items()
    }


def _merge_tables(tables: dict) -> dict:
    """Return each table's merge rules, for the merge agent's bundle.

    They are without the selection rules, which only the sites' bundles hold.
    """
    return {
        name: {key: value for key, value in rules.items() if key not in SELECTION_KEYS}
        for name, rules in tables.items()
    }


def _bundles(project: dict, sites: list[str], project_id: str) -> dict[str, dict]:
    """Return each bundle's contents, by its owner.

    Each bundle holds its role's settings from project.yml. A site's bundle
    also holds the site's own name. Each bundle holds only the table rules
    that its role applies. The link agent's bundle lists ``sites``, in the
    order of `people`, and the merge agent's lists them in `site_priority`'s.
    """
    common = {
        "project": {"id": project_id, "name": project["name"]},
        "bundle_set": str(uuid.uuid4()),
        "release": RELEASE,
    }
    tables = {
        Role.SITE: site_tables(project["tables"]),
        Role.MERGE: _merge_tables(project["tables"]),
    }
    bundles = {}
    for role, site in roles_sent_to(sites):
        settings = project | {
            "sites": project["site_priority"] if role == Role.MERGE else sites,
            "site": site,
            "tables": tables.get(role),
        }
        bundles[site or role] = common | {
            "role": role,
            **{key: settings[key] for key in _bundle.ROLE_KEYS[role]},
        }
    return bundles


def _check_linkage(ctx: ValidationContext, linkage: object) -> None:
    """Check `linkage`, the block that holds every one of LINKAGE_KEYS."""
    for problem in form_problems(msg.PLACE_LINKAGE, linkage, LINKAGE_KEYS):
        ctx.fail(Label.LINKAGE, problem)
    if not isinstance(linkage, dict):
        return
    if "threshold" in linkage:
        check_number_in_range(
            ctx, Label.THRESHOLD, msg.THRESHOLD_INVALID, linkage["threshold"]
        )
    if "expected_overlap" in linkage:
        _check_expected_overlap(ctx, linkage["expected_overlap"])


def _check_project_tables(
    ctx: ValidationContext, tables: object, id_column: str | None
) -> None:
    """Check each table's settings in `tables`: its form, then its rules.

    A selection rule may look in another table, so those rules are checked
    only once every table has the right form.
    """
    if not check_tables(ctx, tables):
        return
    tables = cast("dict[str, dict]", tables)
    formed = [
        check_table(ctx, name, rules, id_column, selection=True)
        for name, rules in tables.items()
    ]
    if all(formed):
        check_site_tables(ctx, site_tables(tables), id_column, Label.SELECTION)


def check_project(ctx: ValidationContext, project: dict) -> list[Person] | None:
    """Check every setting in project.yml. Return its people, if they are usable.

    Every setting that project.yml leaves out is reported, in every block.
    """
    place = msg.PLACE_PROJECT(name=PROJECT_FILE)
    for problem in form_problems(place, project, PROJECT_KEYS):
        ctx.fail(Label.CONFIG_FILE, problem)
    if "name" in project:
        _check_name(ctx, project["name"])
    if "pprl_version" in project:
        _check_pprl_version(ctx, project["pprl_version"])
    people = _check_participants(ctx, project)
    fields = project.get("fields")
    id_column = None
    if "patient_id" in project and check_id_column(ctx, project["patient_id"], fields):
        id_column = project["patient_id"]
    if "fields" in project:
        check_fields(ctx, fields)
    if "hashing" in project:
        _encoding.check_settings(ctx, project["hashing"], [fields])
    if "linkage" in project:
        _check_linkage(ctx, project["linkage"])
    if "site_priority" in project:
        sites = sites_of(people) if people is not None else None
        _check_site_priority(ctx, project["site_priority"], sites)
    if "tables" in project:
        _check_project_tables(ctx, project["tables"], id_column)
    return people


def _refuse_existing(
    ctx: ValidationContext,
    folder: Path,
    paths: dict[str, str],
    messages: tuple[Message, Message],
) -> None:
    """Report each of ``paths``, by owner, that already exists in ``folder``.

    ``messages`` are the problem's label, which names the owner, and its text.
    """
    label, message = messages
    for owner, path in paths.items():
        if (folder / path).exists():
            ctx.fail(label(who=owner), message(name=path))


def _signing_file(
    ctx: ValidationContext, folder: Path, project: str
) -> PprlFile | None:
    """Read the coordinator's private key file, which signs the bundles.

    It is in the coordinator's workspace ``folder``, and must belong to the
    project with id ``project``. Return None if it cannot be used; ``ctx``
    records the problem.
    """
    return checked_key_file(
        ctx,
        Label.PRIVATE_KEY,
        file_name("private_key", Role.COORDINATOR),
        folder,
        "private_key",
        check=_locking.check_signer,
        provenance={"project": project},
    )


def write_invitations(marker: Marker, folder: Path) -> int:
    """Run ``pprl invite``: write every role's invitation to the outbox.

    Check the project's name, pprl version, output and people in
    project.yml, in the workspace ``folder``, whose marker is ``marker``, and
    the coordinator's signing key there. Then write an invitation for each
    site, both agents and the recipient, with the key's public half. Return
    the exit code.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project

    ctx = ValidationContext()
    place = msg.PLACE_PROJECT(name=PROJECT_FILE)
    needed = ("name", "pprl_version", "output", "people", "waive_role_separation")
    for problem in form_problems(place, project, needed, PROJECT_KEYS):
        ctx.fail(Label.CONFIG_FILE, problem)
    if "name" in project:
        _check_name(ctx, project["name"])
    if "pprl_version" in project:
        _check_pprl_version(ctx, project["pprl_version"])
    people = _check_participants(ctx, project)
    if people is not None:
        paths = _outbox_paths(sites_of(people), invitation_name)
        _refuse_existing(ctx, folder, paths, (Label.INVITATION, msg.INVITATION_EXISTS))
    signing_file = _signing_file(ctx, folder, marker.project)
    if ctx.conclude():
        return 1

    # These are None only after a failure, which conclude has reported.
    signing = _locking.public_signing_key(present(signing_file))
    sites = sites_of(present(people))
    paths = {owner: folder / path for owner, path in paths.items()}
    add_work(len(paths))
    with for_writing_together(*paths.values()):
        for (role, site), path in zip(
            roles_sent_to(sites), paths.values(), strict=True
        ):
            _bundle.write_invitation(
                path,
                {
                    "project": {"id": marker.project, "name": project["name"]},
                    "role": role,
                    "site": site,
                    "signing": signing,
                },
            )
            advance()
    finish_progress()
    ok_user(
        msg.WROTE_INVITATIONS(
            names=_wording.listed(display_name(p) for p in paths.values())
        )
    )
    return 0


def _public_keys(
    ctx: ValidationContext, sites: list[str], folder: Path, project: str
) -> dict[str, PprlFile]:
    """Read the public key of each of ``sites``, both agents and the recipient.

    The keys are saved in the coordinator's workspace ``folder``, and must
    belong to the project with id ``project``, and each to its owner. Return
    each key that can be read and locked to, by its owner; ``ctx`` records
    each problem.
    """
    found = {}
    for role, site in roles_sent_to(sites):
        owner = site or role
        label = Label.OWNER_KEY(owner=owner)
        key = check_pprl_input(
            ctx,
            label,
            file_name("public_key", owner),
            folder,
            "public_key",
            provenance={"project": project},
            site=site,
        )
        if key is None:
            continue
        with ctx.attempt(label, PprlFileError) as attempt:
            _locking.check_public_key(key)
            if role == Role.MERGE:
                _locking.signing_key(key)
        if not attempt.failed:
            found[owner] = key
    return found


def _key_members(
    sites: list[str], found: dict[str, PprlFile]
) -> dict[str, tuple[dict, list[PprlFile]]]:
    """Make the ``key`` member of each opened bundle, by owner (see KEY_MEMBERS).

    ``found`` holds every role's public key, by owner. Give each of
    ``sites`` one new secret, with both agents' keys beside it, and the link
    agent each site's public key. Give the merge agent the recipient's
    public key, and the recipient the merge agent's public signing key.
    Return each member with the public key files it is made from, besides
    its owner's.
    """
    agents = {str(role): _locking.public_key(found[role]) for role in AGENTS}
    of_agents = [found[role] for role in AGENTS]
    secret = new_secret()
    members = {site: ({"secret": secret, **agents}, of_agents) for site in sites}
    members[Role.LINK] = (
        {site: _locking.public_key(found[site]) for site in sites},
        [found[site] for site in sites],
    )
    recipient, merge = found[Role.RECIPIENT], found[Role.MERGE]
    members[Role.MERGE] = {"public": _locking.public_key(recipient)}, [recipient]
    members[Role.RECIPIENT] = {"signing": _locking.signing_key(merge)}, [merge]
    return members


def write_bundles(marker: Marker, folder: Path) -> int:
    """Run ``pprl bundles``: write every role's bundle to the outbox.

    Check project.yml in the workspace ``folder``, whose marker is
    ``marker``, the coordinator's signing key there, and the public key of
    every role saved there. Then write the bundles for the workspace's
    project, each signed, and locked to its owner's public key, with one new
    secret in each site's. The secret is kept nowhere else, so each run makes
    a different secret. Return the exit code.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project

    ctx = ValidationContext()
    found: dict[str, PprlFile] = {}
    people = check_project(ctx, project)
    if people is not None:
        paths = _outbox_paths(sites_of(people), bundle_name)
        _refuse_existing(ctx, folder, paths, (Label.BUNDLE, msg.BUNDLE_EXISTS))
        found = _public_keys(ctx, sites_of(people), folder, marker.project)
    signing_file = _signing_file(ctx, folder, marker.project)
    if ctx.conclude():
        return 1

    # These are None only after a failure, which conclude has reported.
    signing_file = present(signing_file)
    sites = sites_of(present(people))
    bundles = _bundles(project, sites, marker.project)
    keys = _key_members(sites, found)
    paths = {owner: folder / path for owner, path in paths.items()}
    add_work(len(paths))
    with for_writing_together(*paths.values()):
        for owner, path in paths.items():
            key, inputs = keys[owner]
            _bundle.write(
                path,
                bundles[owner],
                key,
                found[owner],
                signing_file=signing_file,
                inputs=inputs,
            )
            advance()
    fact("bundle_set", bundles[sites[0]]["bundle_set"])
    finish_progress()
    ok_user(
        msg.WROTE_BUNDLES(
            names=_wording.listed(display_name(p) for p in paths.values())
        )
    )
    return 0
