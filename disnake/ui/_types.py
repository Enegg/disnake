# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, TypeAlias, Union

from typing_extensions import TypeVar

if TYPE_CHECKING:
    from typing import TypeAlias

    from ..components import MessageTopLevelComponent as MessageTopLevelRawComponent
    from . import (
        ActionRow,
        Button,
        Container,
        File,
        Label,
        MediaGallery,
        Section,
        Separator,
        TextDisplay,
    )
    from .select import ChannelSelect, MentionableSelect, RoleSelect, StringSelect, UserSelect


AnySelect: TypeAlias = Union[
    "ChannelSelect", "MentionableSelect", "RoleSelect", "StringSelect", "UserSelect"
]

# valid `ActionRow.components` item types in a message/modal
ActionRowMessageComponent: TypeAlias = Union["Button", "AnySelect"]

# valid message component types (v1/v2)
MessageTopLevelComponentV1: TypeAlias = "ActionRow"
MessageTopLevelComponentV2: TypeAlias = Union[
    "Section",
    "TextDisplay",
    "MediaGallery",
    "File",
    "Separator",
    "Container",
]
MessageTopLevelComponent: TypeAlias = Union[MessageTopLevelComponentV1, MessageTopLevelComponentV2]  # noqa: UP007

# valid modal component types (separate type with ActionRow until fully deprecated)
ModalTopLevelComponent: TypeAlias = Union[
    "TextDisplay",
    "Label",
]

NonActionRowChildT = TypeVar(
    "NonActionRowChildT",
    bound=MessageTopLevelComponentV2 | ModalTopLevelComponent,
)

# generic utility type for any single ui component (within some generic bounds)
AnyUIComponentInput: TypeAlias = Union[
    ActionRowMessageComponent,  # action row child component
    "ActionRow",  # action row with given child types
    NonActionRowChildT,  # some subset of (v2) components that work outside of action rows
]

# The generic to end all generics.
# This represents valid input types where components are expected,
# providing some shortcuts/quality-of-life input shapes.
ComponentInput: TypeAlias = (
    AnyUIComponentInput[NonActionRowChildT]
    | Sequence[AnyUIComponentInput[NonActionRowChildT] | Sequence[ActionRowMessageComponent]]
)

MessageComponents = ComponentInput[MessageTopLevelComponentV2]
ModalComponents = ComponentInput[ModalTopLevelComponent]


class MessageWithComponents(Protocol):
    @property
    def components(self) -> Sequence[MessageTopLevelRawComponent]: ...
