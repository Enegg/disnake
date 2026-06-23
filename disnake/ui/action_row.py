# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Generator, Iterator, Mapping, Sequence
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
from ._types import (
    ActionRowChildComponent,
    MessageComponents,
    MessageRootComponent,
    ModalComponents,
    ModalRootComponent,
)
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

    To handle interactions created by components sent in action rows or entirely independently,
    event listeners must be used. For buttons and selects, the related events are
    :func:`disnake.on_button_click` and :func:`disnake.on_dropdown`, respectively. Alternatively,
    :func:`disnake.on_message_interaction` can be used for either. For modals, the related event is
    :func:`disnake.on_modal_submit`.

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
    def width(self) -> int:
        return sum(child.width for child in self.children)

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

    @staticmethod
    def walk_components(
        action_rows: Sequence[ActionRow],
    ) -> Generator[tuple[ActionRow, ActionRowChildComponent]]:
        r"""Iterate over the components in a sequence of action rows, yielding each
        individual component together with the action row of which it is a child.

        .. note::
            This only supports :class:`ActionRow`\s, i.e. no v2 components.
            See :func:`.ui.walk_components` for a function that supports all component types.

        .. versionadded:: 2.6

        Parameters
        ----------
        action_rows: :class:`~collections.abc.Sequence`\[:class:`ActionRow`]
            The sequence of action rows over which to iterate.

        Yields
        ------
        :class:`tuple`\[:class:`ActionRow`, :class:`WrappedComponent`]
            A tuple containing an action row and a component of that action row.
        """
        for row in tuple(action_rows):
            for component in tuple(row.children):
                yield row, component


@overload
def normalize_components(
    components: MessageComponents,
) -> Sequence[MessageRootComponent]: ...
@overload
def normalize_components(
    components: ModalComponents,
) -> Sequence[ModalRootComponent]: ...
def normalize_components(
    components: MessageComponents | ModalComponents,
) -> Sequence[MessageRootComponent | ModalRootComponent]:
    """Wraps consecutive actionrow-compatible components or lists in `ActionRow`s,
    while respecting the width limit. Other components are returned as-is.
    """
    if not isinstance(components, Sequence):
        components = [components]

    return components


def normalize_components_to_dict(
    components: MessageComponents,
) -> tuple[list[MessageTopLevelComponentPayload], bool]:
    """`normalize_components`, but also turns components into dicts.
    Returns ([d1, d2, ...], has_v2_component).
    """
    component_payloads: list[Mapping[str, Any]] = []
    is_v2 = False

    for c in normalize_components(components):
        component_payloads.append(c.to_component_dict())
        is_v2 |= c.is_v2

    return cast("list[MessageTopLevelComponentPayload]", component_payloads), is_v2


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
