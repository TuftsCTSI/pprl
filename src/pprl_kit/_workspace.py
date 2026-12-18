"""Manage the workspace: the folder that holds one participant's files and its marker.

A workspace is a folder that holds the marker file, pprl-workspace.yml.
Every command except init and destroy runs in a workspace. The workspace is
always the current folder, never a parent of it. The
marker records whose workspace it is: every role of its participant, in
Role's order, and their site if they hold one:

    # pprl workspace marker: pprl reads this file. Please leave it as it is, ...
    workspace: 7f3c2a9e-5b1d-4c8e-9a20-3e6f1d2b4c55
    project: 3b9e41c7-0d2a-4f6e-8a51-c2d7e9f01b34
    roles: [site]
    site: site_a
    settings: null
    release: 3.0.0
    created: '2026-11-16T09:15:02-05:00'

A participant's own files, such as the log, are named for one of their
roles (see ``_shared.participant_name``).

The coordinator's marker gives, as ``settings``, the fingerprint of the
project.yml that ``pprl invite`` checked (see ``_config.fingerprint``). The
settings are fixed from then on, and the commands that read them refuse a
file with another fingerprint. Every other marker has none.

The marker names no bundle set. The workspace is made from an invitation,
before any bundle is written, and a later set of bundles may replace the
first. Each command takes the set from the bundle in the workspace.

The marker is kept separate from the log. Users may edit the log before
they send it, but the marker is never sent.
"""

import uuid
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from . import _bundle
from . import _messages as msg
from ._io import YamlParseError, for_writing, load_yaml
from ._names import SITE, is_name
from ._shared import (
    RELEASE,
    Role,
    UserFacingError,
    is_other_release,
    is_text,
    now,
    ordered_roles,
    participant_name,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import IO

MARKER_NAME = "pprl-workspace.yml"
MARKER_HEADER = (
    "# pprl workspace marker: pprl reads this file. Please leave it as it "
    "is, in this folder, and keep it out of anything you send.\n"
)


class WorkspaceError(UserFacingError):
    """Raised for a folder that pprl cannot work in."""


@dataclass(frozen=True)
class Marker:
    """The contents of a workspace's marker."""

    workspace: str
    project: str
    roles: tuple[Role, ...]
    site: str | None
    settings: str | None
    release: str
    created: str

    @property
    def owner(self) -> str:
        """Return a phrase saying whose workspace this is."""
        return msg.holder(self.roles, self.site)

    @property
    def name(self) -> str:
        """Return the name of the participant's own files, such as site_a."""
        return participant_name(self.roles, self.site)

    @property
    def log_name(self) -> str:
        """Return the file name of the workspace's log, such as site_a.log."""
        return f"{self.name}.log"

    @property
    def bundle_name(self) -> str | None:
        """Return the file name of the workspace's bundle.

        Return None for the workspace of a coordinator who holds no other
        role, which has no bundle.
        """
        if self.roles == (Role.COORDINATOR,):
            return None
        return _bundle.bundle_name(self.name)


def _problem(roles: object, site: object, settings: object) -> str | None:
    """Say what is wrong with a marker's ``roles``, ``site`` and ``settings``.

    The roles are a list of roles, at least one, each once, in Role's order. A workspace
    has a site if and only if it holds a site's role, and settings if and
    only if it holds the coordinator's. Return None if nothing is wrong.
    """
    if not (
        isinstance(roles, (list, tuple))
        and roles
        and all(role in Role for role in roles)
        and tuple(roles) == ordered_roles(roles)
    ):
        return f"a workspace can't hold the roles {roles!r}"
    if (Role.SITE in roles) != (site is not None):
        return "a site's workspace, and only a site's, has a site"
    if site is not None and not (isinstance(site, str) and is_name(site, SITE)):
        return f"a site can't be named {site!r}"
    if (Role.COORDINATOR in roles) != (settings is not None):
        return "the coordinator's workspace, and only that, has settings"
    return None


def create(
    folder: Path,
    *,
    project: str,
    roles: Iterable[str],
    site: str | None = None,
    settings: str | None = None,
) -> Marker:
    """Make the existing folder ``folder`` a workspace by writing its marker.

    ``project`` is the project's id, and ``roles`` are every role of the
    workspace's participant. ``site`` is the site's name, for a site's
    participant only. ``settings`` is the fingerprint of project.yml, for
    the coordinator's workspace only. Raise FileExistsError if the folder
    already has a marker.
    """
    listed = tuple(roles)
    problem = _problem(listed, site, settings)
    if problem is not None:
        raise ValueError(problem)
    held = tuple(Role(role) for role in listed)
    marker = Marker(
        workspace=str(uuid.uuid4()),
        project=str(project),
        roles=held,
        site=site,
        settings=settings,
        release=RELEASE,
        created=now().isoformat(timespec="seconds"),
    )
    with for_writing(Path(folder) / MARKER_NAME) as handle:
        _write(handle, marker)
    return marker


def _write(handle: IO[str], marker: Marker) -> None:
    handle.write(MARKER_HEADER)
    # safe_dump only writes plain str values and lists, so convert the roles.
    contents = asdict(marker) | {"roles": [str(role) for role in marker.roles]}
    yaml.safe_dump(contents, handle, sort_keys=False, allow_unicode=True)


def _valid(contents: object) -> bool:
    """Tell whether a marker's contents have the form that ``create`` writes."""
    names = {f.name for f in fields(Marker)}
    if not isinstance(contents, dict) or set(contents) != names:
        return False
    if _problem(contents["roles"], contents["site"], contents["settings"]):
        return False
    optional = ("roles", "site", "settings")
    return all(is_text(v) for name, v in contents.items() if name not in optional)


def is_workspace(folder: Path) -> bool:
    """Tell whether ``folder`` holds a marker, even one that pprl cannot read."""
    return (Path(folder) / MARKER_NAME).is_file()


def read(folder: Path) -> Marker:
    """Read the marker in ``folder``.

    Raise WorkspaceError if the folder has no marker, or has one that pprl
    cannot read. Parent folders are never searched.
    """
    if not is_workspace(folder):
        raise WorkspaceError(msg.NOT_A_WORKSPACE())
    try:
        contents = load_yaml(Path(folder) / MARKER_NAME)
    except OSError, UnicodeDecodeError, YamlParseError:
        raise WorkspaceError(msg.MARKER_DAMAGED()) from None
    if not _valid(contents) or not isinstance(contents, dict):
        raise WorkspaceError(msg.MARKER_DAMAGED())
    return Marker(
        workspace=contents["workspace"],
        project=contents["project"],
        roles=tuple(Role(role) for role in contents["roles"]),
        site=contents["site"],
        settings=contents["settings"],
        release=contents["release"],
        created=contents["created"],
    )


def verify(marker: Marker) -> None:
    """Check that pprl can work in the workspace whose marker is ``marker``.

    The workspace must have been made by this release. Raise WorkspaceError
    if it was not.
    """
    if is_other_release(marker.release):
        raise WorkspaceError(
            msg.WORKSPACE_OTHER_RELEASE(release=marker.release, version=RELEASE)
        )
