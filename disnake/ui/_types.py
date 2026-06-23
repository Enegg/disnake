# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, TypeAlias, TypeVar, Union

if TYPE_CHECKING:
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
    from .item import WrappedComponent
    from .select import ChannelSelect, MentionableSelect, RoleSelect, StringSelect, UserSelect


AnySelect: TypeAlias = Union[
    "ChannelSelect", "MentionableSelect", "RoleSelect", "StringSelect", "UserSelect"
]

# valid `ActionRow.components`
ActionRowChildComponent: TypeAlias = Union["Button", "AnySelect"]

# valid message component types
MessageRootComponent: TypeAlias = Union[
    "ActionRow",
    "Section",
    "TextDisplay",
    "MediaGallery",
    "File",
    "Separator",
    "Container",
]

# valid modal component types
ModalRootComponent: TypeAlias = Union["TextDisplay", "Label"]

NonActionRowChildT = TypeVar(
    "NonActionRowChildT",
    bound=MessageRootComponent | ModalRootComponent,
)

# generic utility type for any single ui component (within some generic bounds)
AnyUIComponentInput: TypeAlias = Union[
    "WrappedComponent",  # action row child component
    "ActionRow",  # action row with given child types
    NonActionRowChildT,  # some subset of (v2) components that work outside of action rows
]

MessageComponents: TypeAlias = (
    MessageRootComponent
    | Sequence[MessageRootComponent | Sequence[ActionRowChildComponent]]
    | Sequence[ActionRowChildComponent]
)
ModalComponents: TypeAlias = ModalRootComponent | Sequence[ModalRootComponent]
