# SPDX-License-Identifier: MIT

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar

from typing_extensions import Self

__all__ = ("UIComponent",)

if TYPE_CHECKING:
    from ..components import Component
    from ..enums import ComponentType


class UIComponent(ABC):
    """Represents the base UI component that all UI components inherit from.

    The following classes implement this ABC:

    - :class:`disnake.ui.ActionRow`
    - :class:`disnake.ui.Button`
    - subtypes of :class:`disnake.ui.BaseSelect` (:class:`disnake.ui.ChannelSelect`, :class:`disnake.ui.MentionableSelect`, :class:`disnake.ui.RoleSelect`, :class:`disnake.ui.StringSelect`, :class:`disnake.ui.UserSelect`)
    - :class:`disnake.ui.TextInput`
    - :class:`disnake.ui.Section`
    - :class:`disnake.ui.TextDisplay`
    - :class:`disnake.ui.Thumbnail`
    - :class:`disnake.ui.MediaGallery`
    - :class:`disnake.ui.File`
    - :class:`disnake.ui.Separator`
    - :class:`disnake.ui.Container`
    - :class:`disnake.ui.Label`
    - :class:`disnake.ui.FileUpload`
    - :class:`disnake.ui.RadioGroup`
    - :class:`disnake.ui.CheckboxGroup`
    - :class:`disnake.ui.Checkbox`

    .. versionadded:: 2.11
    """

    __repr_attributes__: ClassVar[tuple[str, ...]]

    @property
    @abstractmethod
    def _underlying(self) -> Component: ...

    def __repr__(self) -> str:
        attrs = " ".join(
            f"{key.lstrip('_')}={getattr(self, key)!r}" for key in self.__repr_attributes__
        )
        return f"<{self.__class__.__name__} {attrs}>"

    @property
    def is_v2(self) -> bool:
        return self._underlying.is_v2

    @property
    def type(self) -> ComponentType:
        return self._underlying.type

    @property
    def id(self) -> int:
        """:class:`int`: The numeric identifier for the component.
        Must be unique within a message or modal.
        This is always present in components received from the API.

        .. versionadded:: 2.11
        """
        return self._underlying.id

    @id.setter
    def id(self, value: int) -> None:
        self._underlying.id = value

    def to_component_dict(self) -> dict[str, Any]:
        return self._underlying.to_dict()

    @classmethod
    def from_component(cls, component: Component, /) -> Self:
        return cls()
