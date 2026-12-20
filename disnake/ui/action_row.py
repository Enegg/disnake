# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any, ClassVar, SupportsIndex, cast, overload

from typing_extensions import TypeVar

from ..components import (
    ActionRow as ActionRowComponent,
    Button as ButtonComponent,
    ChannelSelectMenu as ChannelSelectComponent,
    Checkbox as CheckboxComponent,
    CheckboxGroup as CheckboxGroupComponent,
    Component,
    Container as ContainerComponent,
    FileComponent as FileComponent,
    FileUpload as FileUploadComponent,
    Label as LabelComponent,
    MediaGallery as MediaGalleryComponent,
    MentionableSelectMenu as MentionableSelectComponent,
    RadioGroup as RadioGroupComponent,
    RoleSelectMenu as RoleSelectComponent,
    Section as SectionComponent,
    Separator as SeparatorComponent,
    StringSelectMenu as StringSelectComponent,
    TextDisplay as TextDisplayComponent,
    TextInput as TextInputComponent,
    Thumbnail as ThumbnailComponent,
    UserSelectMenu as UserSelectComponent,
)
from ..enums import ComponentType
from ._types import ActionRowChildComponent, MessageComponents
from .button import Button
from .checkbox import Checkbox
from .checkbox_group import CheckboxGroup
from .container import Container
from .file import File
from .file_upload import FileUpload
from .item import UIComponent
from .label import Label
from .media_gallery import MediaGallery
from .radio_group import RadioGroup
from .section import Section
from .select import ChannelSelect, MentionableSelect, RoleSelect, StringSelect, UserSelect
from .separator import Separator
from .text_display import TextDisplay
from .text_input import TextInput
from .thumbnail import Thumbnail

if TYPE_CHECKING:
    from typing_extensions import Self

    from ..types.components import (
        ActionRow as ActionRowPayload,
        MessageTopLevelComponent as MessageTopLevelComponentPayload,
    )

__all__ = ("ActionRow",)


class ActionRow(UIComponent):
    r"""Represents a UI action row. Useful for lower level component manipulation.

    .. collapse:: operations

        .. describe:: x[i]

            Returns the component at position ``i``. Also supports slices.

            .. versionadded:: 2.6

        .. describe:: len(x)

            Returns the number of components in this row.
            Note that this means empty rows will be considered falsy.

            .. versionadded:: 2.6

        .. describe:: iter(x)

            Returns an iterator for the components in this row.

            .. versionadded:: 2.6

    To add/remove components to/from an action row,
    either use the action row's methods like :meth:`append_item` (which perform some validation),
    or access the :attr:`.children` list and use its methods directly.

    .. versionadded:: 2.4

    .. versionchanged:: 2.6
        Requires and provides stricter typing for contained components.

    Parameters
    ----------
    *components: :class:`~.ui.Button` | :class:`~.ui.StringSelect` | :class:`~.ui.UserSelect` | :class:`~.ui.RoleSelect` | :class:`~.ui.MentionableSelect` | :class:`~.ui.ChannelSelect`
        The components of this action row.

        .. versionchanged:: 2.6
            Components can now be either valid in the context of a message, or in the
            context of a modal. Combining components from both contexts is not supported.
    id: :class:`int`
        The numeric identifier for the component. Must be unique within a message.
        This is always present in components received from the API.
        If set to ``0`` (the default) when sending a component, the API will assign
        sequential identifiers to the components in the message.

        .. versionadded:: 2.11

    Attributes
    ----------
    children: :class:`list`\[:class:`~.ui.Button` | :class:`~.ui.StringSelect` | :class:`~.ui.UserSelect` | :class:`~.ui.RoleSelect` | :class:`~.ui.MentionableSelect` | :class:`~.ui.ChannelSelect`]
        A list of UI components stored in this action row.

        .. versionchanged:: 2.6
            Returns an immutable sequence instead of a list.

        .. versionchanged:: |vnext|
            This is now a public attribute that holds a (mutable) list.
    """

    __repr_attributes__: ClassVar[tuple[str, ...]] = ("children", "_id")

    children: list[ActionRowChildComponent]

    def __init__(self, *components: ActionRowChildComponent, id: int = 0) -> None:
        self.id: int = id
        self.children = list(components)

    def __len__(self) -> int:
        return len(self.children)

    @property
    def _underlying(self) -> ActionRowComponent:
        return ActionRowComponent._raw_construct(
            type=ComponentType.action_row,
            id=self.id,
            children=[comp._underlying for comp in self.children],
        )

    # narrower return type compared to the base type
    if TYPE_CHECKING:

        def to_component_dict(self) -> ActionRowPayload: ...

    @classmethod
    def from_component(cls, action_row: ActionRowComponent) -> Self:
        return cls(
            *cast(
                "list[ActionRowChildComponent]",
                [_to_ui_component(c) for c in action_row.children],
            ),
            id=action_row.id,
        )

    def __delitem__(self, index: SupportsIndex | slice[SupportsIndex | None]) -> None:
        del self.children[index]

    @overload
    def __getitem__(self, index: SupportsIndex) -> ActionRowChildComponent: ...

    @overload
    def __getitem__(self, index: slice[SupportsIndex | None]) -> list[ActionRowChildComponent]: ...

    def __getitem__(
        self, index: SupportsIndex | slice[SupportsIndex | None]
    ) -> ActionRowChildComponent | list[ActionRowChildComponent]:
        return self.children[index]

    def __iter__(self) -> Iterator[ActionRowChildComponent]:
        return iter(self.children)


def normalize_components_to_dict(
    components: MessageComponents,
) -> tuple[list[MessageTopLevelComponentPayload], bool]:
    """`normalize_components`, but also turns components into dicts.
    Returns ([d1, d2, ...], has_v2_component).
    """
    component_payloads: list[Mapping[str, Any]] = [c.to_component_dict() for c in components]
    return cast("list[MessageTopLevelComponentPayload]", component_payloads), False


ComponentT = TypeVar("ComponentT", Component, UIComponent)


UI_COMPONENT_LOOKUP: Mapping[type[Component], type[UIComponent]] = {
    ActionRowComponent: ActionRow,
    ButtonComponent: Button,
    StringSelectComponent: StringSelect,
    TextInputComponent: TextInput,
    UserSelectComponent: UserSelect,
    RoleSelectComponent: RoleSelect,
    MentionableSelectComponent: MentionableSelect,
    ChannelSelectComponent: ChannelSelect,
    SectionComponent: Section,
    TextDisplayComponent: TextDisplay,
    ThumbnailComponent: Thumbnail,
    MediaGalleryComponent: MediaGallery,
    FileComponent: File,
    SeparatorComponent: Separator,
    ContainerComponent: Container,
    LabelComponent: Label,
    FileUploadComponent: FileUpload,
    RadioGroupComponent: RadioGroup,
    CheckboxGroupComponent: CheckboxGroup,
    CheckboxComponent: Checkbox,
}


def _to_ui_component(component: Component) -> UIComponent:
    try:
        ui_cls = UI_COMPONENT_LOOKUP[type(component)]
    except KeyError:
        # this should never happen
        msg = f"unknown component type: {type(component)}"
        raise TypeError(msg) from None
    else:
        return ui_cls.from_component(component)
