"""Check project.yml, and write the invitations and bundles made from it.

The coordinator writes project.yml in a new folder, and runs ``pprl invite``
there to start the project:

    name: Study 2026
    pprl_version: 5.0.0              # the pprl-kit that everyone installs
    output: merged_dataset           # what the project produces
    people:                          # each participant, and what they hold
      - {name: Jo Example, email: jo@example.org, role: coordinator}
      - {name: Ana Example, email: ana@example.org, site: site_a}
      - ...                          # every site, link, merge and recipient
    waive_role_separation: false     # true only for a combination of roles
    patient_id: person_id            # each site's id column
    fields:                          # what is hashed; shares add up to 1
      dob: {type: date, share: 0.25, required: false}
    hashing:
      hash_length: 1024              # bits in each hash
      fill: 0.5                      # the share of bits a full record sets
      xor_folds: 0
      record_salt: null
    linkage:
      threshold: 0.80
    site_priority: [site_a, site_b]  # merge's tie-breaking order, the
                                     # definitive site first
    tables: {...}                    # each table's selection and merge rules

It gives every setting, even one that the project does not use, so nothing
about the project is left to a default. A project with `output:
linkage_report` stops once the sites are linked, and its output is the
report. It has no merge agent, recipient, `site_priority` or `tables`, and
pprl refuses them. `pprl_version` is the release of
pprl-kit that is running, and that every guide installs from PyPI. The
sites are in the order of
`people`, which only `site_priority` overrides, for the merge.

``pprl invite`` checks every setting, then makes the workspace, with one
invitation for each participant but the coordinator in the outbox, in the
folder named for them: outbox/site_a/site_a.invitation.pprl,
outbox/link/link.invitation.pprl and so on. Each names every role of its
participant, and carries the public half of the coordinator's signing key,
which ``pprl invite`` makes. Each participant's ``pprl init`` makes a
workspace from their invitation, with a key pair for each role, and the
participant sends their public key file to the coordinator, who saves it in
this workspace, as site_a.public_key.pprl, link.public_key.pprl,
merge.public_key.pprl, recipient.public_key.pprl and so on. ``pprl bundles``
takes each role's key from the file (see _locking.role_key).

The settings are fixed once ``pprl invite`` has checked them. The workspace's
marker records project.yml's fingerprint, and ``pprl bundles`` and ``pprl
report`` refuse a file with any other (see ``fixed_project``). They need not
check the settings again: the same file, read by the same release, passes
the same checks.

Once every public key is saved, ``pprl bundles`` writes one bundle for each
participant but the coordinator into the outbox in the same way:
outbox/site_a/site_a.bundle.pprl, outbox/link/link.bundle.pprl,
outbox/merge/merge.bundle.pprl, outbox/recipient/recipient.bundle.pprl and so
on. Each bundle has a part for each of its participant's roles, which holds
only that role's settings. A coordinator who is also a site's participant
gets no invitation: ``pprl invite`` makes the site's key pair in this
workspace, where its public key file stays, and ``pprl bundles`` writes
their bundle there too, as site_a.bundle.pprl. Their bundle has a part for
the site alone, since the coordinator needs none:

- A site's part gives each table's columns, its primary key, the rules that
  ``pprl hash`` applies, and the columns that merge will compare.
- The link agent's part gives the linkage settings, and no tables.
- The merge agent's part gives the merge rules, without the selection
  rules.
- The recipient's part holds no settings of its own.

A linkage report project has no tables, merge agent or recipient, so its
sites' parts give no tables, and nothing of a merge.

Each part also holds the keys its role needs. ``pprl bundles`` makes one
new secret, and puts it in each site's part, with both agents' public
keys; it keeps no copy. The link agent's part holds each site's public
key, the merge agent's the recipient's public key, and the recipient's the
merge agent's public signing key. In a linkage report project, a site's
part holds the link agent's public key alone beside the secret, and the
link agent's holds no key, since nothing is locked for a site. Each part
is locked to its role's public key, so a bundle sent to the wrong person
cannot be opened, and the bundle is signed with the coordinator's signing
key, so nobody else can make one.

The project's id is the workspace's. The bundle set is a new id on each
run, and each run makes a new secret. The keys belong to no bundle set, so
the coordinator can write a new set of bundles without new keys. The
release is the installed pprl's.
"""

import uuid
from typing import TYPE_CHECKING, cast

from . import _bundle, _encoding, _locking, _wording
from . import _messages as msg
from ._bundle import bundle_name
from ._config import fingerprint, load_config
from ._inputs import (
    check_fields,
    check_id_column,
    check_number_in_range,
    check_pprl_input,
    checked_key_file,
    new_secret,
)
from ._io import display_name, for_writing_together, resolve_in_workspace
from ._merge_checks import (
    SELECTION_KEYS,
    check_table,
    check_tables,
    site_comparisons,
)
from ._merge_rules import table_columns
from ._messages import Label
from ._people import (
    Person,
    bundled,
    bundled_roles,
    check_people,
    read_people,
    sites_of,
)
from ._pprl_file import PprlFileError, file_name
from ._process import LINKAGE_REPORT, MERGED_DATASET, OUTPUTS, output_roles
from ._rules import check_site_tables
from ._settings import form_problems
from ._shared import (
    AGENTS,
    CHECKED_FIELD_KEYS,
    PROJECT_FILE,
    RELEASE,
    Role,
    is_text,
    outbox,
    owner_name,
    present,
)
from ._ui import ValidationContext, add_work, advance, fact, finish_progress, ok_user

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from ._messages import Message
    from ._pprl_file import PprlFile
    from ._workspace import Marker

# The settings of every project, then those of a merged dataset project
# alone, which merge the sites' tables.
COMMON_KEYS = (
    "name",
    "pprl_version",
    "output",
    "people",
    "waive_role_separation",
    "patient_id",
    "fields",
    "hashing",
    "linkage",
)
MERGE_KEYS = ("site_priority", "tables")
# The settings of a project with each output, every one of them required
OUTPUT_KEYS = {MERGED_DATASET: (*COMMON_KEYS, *MERGE_KEYS), LINKAGE_REPORT: COMMON_KEYS}
PROJECT_KEYS = (*COMMON_KEYS, *MERGE_KEYS)
LINKAGE_KEYS = ("threshold",)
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
    output = project.get("output")
    if "output" in project:
        _check_output(ctx, output)
    if "people" not in project:
        return None
    # A missing waiver is reported with the other missing settings.
    waive = project.get("waive_role_separation", False)
    return check_people(ctx, project["people"], waive, output)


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


def roles_sent_to(sites: list[str], roles: Iterable[str] = BUNDLE_ROLES) -> list:
    """List the roles the coordinator sends files to, as (role, site).

    The list has each site first, then each of ``roles``, which have no site.
    By default, ``roles`` is the agents and the recipient, which get one
    bundle each.

    >>> [(str(role), site) for role, site in roles_sent_to(["site_a"])]
    [('site', 'site_a'), ('link', None), ('merge', None), ('recipient', None)]
    """
    return [(Role.SITE, site) for site in sites] + [(r, None) for r in roles]


def site_tables(tables: dict) -> dict:
    """Return each table's settings for a site's bundle.

    These are the table's columns, its primary key, the rules that pprl
    hash applies to it, and what merge will compare in it (see _rules).
    """
    return {
        name: {
            "columns": table_columns(rules),
            "primary_key": rules["primary_key"],
            "keep": rules["keep"],
            **site_comparisons(rules),
        }
        for name, rules in tables.items()
    }


def export_checks(project: dict) -> dict:
    """Return the settings of ``project`` that check a site's exports.

    These are what a site participant's invitation holds: `patient_id`, each
    field's type and whether it is required, and in a merged dataset
    project, each table's settings for a site (see ``site_tables``).
    They say nothing of how the site hashes.
    """
    checks = {
        "patient_id": project["patient_id"],
        "fields": {
            name: {key: field[key] for key in CHECKED_FIELD_KEYS}
            for name, field in project["fields"].items()
        },
    }
    if project["output"] == MERGED_DATASET:
        checks["tables"] = site_tables(project["tables"])
    return checks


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
    A linkage report project has no tables, merge agent or recipient.
    """
    output = project["output"]
    common = {
        "project": {"id": project_id, "name": project["name"], "output": output},
        "bundle_set": str(uuid.uuid4()),
        "release": RELEASE,
    }
    tables = {}
    if output == MERGED_DATASET:
        tables = {
            Role.SITE: site_tables(project["tables"]),
            Role.MERGE: _merge_tables(project["tables"]),
        }
    roles = [role for role in BUNDLE_ROLES if role in output_roles(output)]
    bundles = {}
    for role, site in roles_sent_to(sites, roles):
        settings = project | {
            "sites": project["site_priority"] if role == Role.MERGE else sites,
            "site": site,
            "tables": tables.get(role),
        }
        bundles[site or role] = common | {
            "role": role,
            **({"site": site} if site else {}),
            **{key: settings[key] for key in _bundle.stored_keys(role, output)},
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


def _check_form(ctx: ValidationContext, project: dict) -> dict:
    """Check that project.yml has every setting of its output, and no other.

    Return the settings that are its output's, which are the only ones
    checked further. If `output` is not valid, which is reported elsewhere,
    only the settings of every project are required, and the others may be
    there.
    """
    place = msg.PLACE_PROJECT(name=PROJECT_FILE)
    output = project.get("output")
    known = is_text(output) and output in OUTPUT_KEYS
    keys = OUTPUT_KEYS[output] if known else COMMON_KEYS
    for problem in form_problems(place, project, keys, PROJECT_KEYS):
        ctx.fail(Label.CONFIG_FILE, problem)
    unused = [key for key in PROJECT_KEYS if key in project and key not in keys]
    if not (known and unused):
        return project
    ctx.fail(
        Label.CONFIG_FILE,
        msg.OUTPUT_SETTINGS_UNUSED(place=place, keys=unused, output=output),
    )
    return {key: value for key, value in project.items() if key not in unused}


def check_project(ctx: ValidationContext, project: dict) -> list[Person] | None:
    """Check every setting in project.yml. Return its people, if they are usable.

    Every setting that project.yml leaves out is reported, in every block.
    """
    project = _check_form(ctx, project)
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


def load_project() -> tuple[dict, str] | int:
    """Read project.yml in the workspace, with its fingerprint.

    The fingerprint is taken before the file is read, so a file that changes
    in the meantime has another fingerprint than the settings read. Return
    the settings and the fingerprint. If the file can't be read, report the
    problem and return the exit code.
    """
    path = resolve_in_workspace(PROJECT_FILE)
    try:
        settings = fingerprint(path)
    except FileNotFoundError:
        return ValidationContext().fail_once(
            Label.CONFIG_FILE, msg.CONFIG_NOT_FOUND(name=display_name(path))
        )
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project
    return project, settings


def fixed_project(marker: Marker) -> dict | int:
    """Read project.yml in the coordinator's workspace, whose marker is ``marker``.

    The file must be the one that pprl invite checked, which the marker
    gives the fingerprint of. Return its settings. Otherwise report the
    problem and return the exit code.
    """
    loaded = load_project()
    if isinstance(loaded, int):
        return loaded
    project, settings = loaded
    if settings != marker.settings:
        return ValidationContext().fail_once(
            Label.CONFIG_FILE, msg.SETTINGS_CHANGED(name=PROJECT_FILE)
        )
    return project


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


def _public_keys(
    ctx: ValidationContext, people: list[Person], folder: Path, project: str
) -> dict[str, PprlFile]:
    """Read the public key of every role of ``people`` that a bundle has a part for.

    Each participant's public key file is saved in the coordinator's
    workspace ``folder``, named for them, and must belong to the project
    with id ``project``, and to their site if they hold one. Each role's key
    is taken from it (see _locking.role_key). Return each key that can be
    read and locked to, as a file of its own, by its role's owner: the site,
    or else the role. ``ctx`` records each problem.
    """
    found = {}
    for person in bundled(people):
        label = Label.OWNER_KEY(owner=person.owner)
        key_file = check_pprl_input(
            ctx,
            label,
            file_name("public_key", person.owner),
            folder,
            "public_key",
            provenance={"project": project},
            site=person.site,
        )
        if key_file is None:
            continue
        for role in bundled_roles(person):
            with ctx.attempt(label, PprlFileError) as attempt:
                key = _locking.role_key(key_file, role)
                _locking.check_public_key(key)
                if role == Role.MERGE:
                    _locking.signing_key(key)
            if not attempt.failed:
                found[owner_name(role, person.site)] = key
    return found


def _key_members(
    output: str, sites: list[str], found: dict[str, PprlFile]
) -> dict[str, tuple[dict, list[PprlFile]]]:
    """Make the ``key`` member of each opened bundle, by owner.

    Each holds what _bundle.key_members says.

    ``found`` holds every role's public key, by owner. Give each of
    ``sites`` one new secret, with the public key of each agent of a
    project with ``output`` beside it. In a merged dataset project, give the
    link agent each site's public key, the merge agent the recipient's
    public key, and the recipient the merge agent's public signing key. In
    a linkage report project, the link agent gets no key, since nothing is
    locked for a site. Return each member with the public key files it is
    made from, besides its owner's.
    """
    held = [role for role in AGENTS if role in output_roles(output)]
    agents = {str(role): _locking.public_key(found[role]) for role in held}
    of_agents = [found[role] for role in held]
    secret = new_secret()
    members = {site: ({"secret": secret, **agents}, of_agents) for site in sites}
    if output != MERGED_DATASET:
        members[Role.LINK] = {}, []
        return members
    members[Role.LINK] = (
        {site: _locking.public_key(found[site]) for site in sites},
        [found[site] for site in sites],
    )
    recipient, merge = found[Role.RECIPIENT], found[Role.MERGE]
    members[Role.MERGE] = {"public": _locking.public_key(recipient)}, [recipient]
    members[Role.RECIPIENT] = {"signing": _locking.signing_key(merge)}, [merge]
    return members


def bundle_path(person: Person) -> str:
    """Return where ``person``'s bundle goes in the coordinator's workspace.

    It goes to the outbox folder for them, or for the coordinator's own, to
    the workspace itself.

    >>> bundle_path(Person("Ana Example", "ana@example.org", site="site_a"))
    'outbox/site_a/site_a.bundle.pprl'
    >>> jo = Person("Jo Example", "jo@example.org", (Role.COORDINATOR,), "site_a")
    >>> bundle_path(jo)
    'site_a.bundle.pprl'
    """
    name = bundle_name(person.owner)
    return name if Role.COORDINATOR in person.held else outbox(person.owner, name)


def write_bundles(marker: Marker, folder: Path) -> int:
    """Run ``pprl bundles``: write every participant's bundle.

    Read project.yml in the workspace ``folder``, whose marker is
    ``marker``, unchanged since pprl invite (see ``fixed_project``). Check
    the coordinator's signing key there, and the public key of every role
    saved there. Then write the bundles for the workspace's project, one for
    each participant who holds a role but the coordinator's, with a part for
    each such role. Each goes to the outbox, but the coordinator's own, if
    they are also a site's participant, which stays in the workspace (see
    ``bundle_path``). Each bundle is signed, and each part locked to its role's public
    key, with one new secret in each site's. The secret is kept nowhere
    else, so each run makes a different secret. Return the exit code.
    """
    project = fixed_project(marker)
    if isinstance(project, int):
        return project

    ctx = ValidationContext()
    people = read_people(project)
    sites = sites_of(people)
    paths = {person.owner: bundle_path(person) for person in bundled(people)}
    _refuse_existing(ctx, folder, paths, (Label.BUNDLE, msg.BUNDLE_EXISTS))
    found = _public_keys(ctx, people, folder, marker.project)
    signing_file = _signing_file(ctx, folder, marker.project)
    if ctx.conclude():
        return 1

    # This is None only after a failure, which conclude has reported.
    signing_file = present(signing_file)
    bundles = _bundles(project, sites, marker.project)
    keys = _key_members(project["output"], sites, found)
    add_work(len(paths))
    with for_writing_together(*(folder / path for path in paths.values())):
        for person in bundled(people):
            owners = [owner_name(role, person.site) for role in bundled_roles(person)]
            _bundle.write(
                folder / paths[person.owner],
                [_bundle.Part(bundles[o], keys[o][0], found[o]) for o in owners],
                signing_file=signing_file,
                inputs=[key for o in owners for key in keys[o][1]],
            )
            advance()
    fact("bundle_set", bundles[sites[0]]["bundle_set"])
    finish_progress()
    ok_user(
        msg.WROTE_BUNDLES(
            names=_wording.listed(display_name(folder / p) for p in paths.values())
        )
    )
    return 0
