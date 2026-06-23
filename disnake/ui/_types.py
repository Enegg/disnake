# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, TypeAlias, Union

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


MessageComponents: TypeAlias = Sequence[MessageRootComponent]
ModalComponents: TypeAlias = ModalRootComponent | Sequence[ModalRootComponent]
