"""The one video that comes with the factory, and the permission that comes with it.

The makers of this repository made the video, so they can say what it may be used for, and they said it here. The permission
names the file by its checksum. For every other file the rule ``rights.grant.other_file`` blocks it at every step, so nothing
else can be brought in under it, whoever confirms it.
"""
from __future__ import annotations

from pathlib import Path

from clipfactory.core.ids import sha256_file
from clipfactory.core.models import Actor, Creator, PermissionClass, RightsGrant
from clipfactory.rights import Registry

FILE = "examples/bakery-podcast.mp4"
SHA256 = "a80824bda7fb6334da19c939d37cd9923e9abe4f3b55ccf4b1e5098600ebec4c"
CREATOR = Creator(id="clipfactory-sample", name="Clipping factory, sample video")
GRANT = RightsGrant(id="bundled-sample", creator_id=CREATOR.id, permission=PermissionClass.OWNED, third_party_content="none", files=[SHA256])
MAKERS = Actor(name="the makers of clipping-factory, in the repository", kind="human")
NOTE = "We made this video ourselves: drawn hosts, computer voices, our own script. Anyone may cut it to try the factory. See examples/README.md."


class WrongSample(Exception):
    """The file under the sample's name is not the one we made."""


def path() -> Path:
    from clipfactory.editing.styles import root
    p = root() / FILE
    if not p.is_file():
        raise WrongSample(f"the sample video is not there: {p}")
    if sha256_file(p) != SHA256:
        raise WrongSample(f"{p} is not the video that comes with the factory, and its permission covers no other")
    return p


def register(registry: Registry) -> None:
    """Put the creator and the permission on file, unconfirmed. Safe to repeat; a changed one with this name is refused by the caller's rules."""
    if registry.repo.get_creator(CREATOR.id) is None:
        registry.add_creator(CREATOR, MAKERS)
    if registry.repo.get_grant(GRANT.id) is None:
        registry.add_grant(GRANT, MAKERS)


def intact(registry: Registry) -> bool:
    """Still the permission as we wrote it, apart from who confirmed it."""
    g = registry.repo.get_grant(GRANT.id)
    return g is not None and g.model_copy(update={"human_confirmed": False}) == GRANT
