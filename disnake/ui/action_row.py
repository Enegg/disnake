# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Generator, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast, overload

from ..components import (
    ActionRow as ActionRowComponent,
    ActionRowChildComponent as ActionRowMessageComponentRaw,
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
from ..utils import assert_never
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
from .item import UIComponent, WrappedComponent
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
    """Represents a UI action row. Useful for lower level component manipulation.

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
    *components: :class:`WrappedComponent`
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
    """

    __repr_attributes__: ClassVar[tuple[str, ...]] = ("children",)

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

    # already provided by base type, reimplemented here for more precise return types
    def to_component_dict(self) -> ActionRowPayload:
        return self._underlying.to_dict()

    @classmethod
    def from_component(cls, action_row: ActionRowComponent) -> Self:
        return cls(
            *cast(
                "list[ActionRowChildComponent]",
                [_to_ui_component(c) for c in action_row.children],
            ),
            id=action_row.id,
        )

    def __delitem__(self, index: int | slice) -> None:
        del self.children[index]

    @overload
    def __getitem__(self, index: int) -> ActionRowChildComponent: ...

    @overload
    def __getitem__(self, index: slice[int]) -> Sequence[ActionRowChildComponent]: ...

    def __getitem__(
        self, index: int | slice[int]
    ) -> ActionRowChildComponent | Sequence[ActionRowChildComponent]:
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

    result: list[MessageRootComponent | ModalRootComponent] = []
    auto_row = ActionRow()

    for component in components:
        if isinstance(component, WrappedComponent):
            # action row child component, try to insert into current row, otherwise create new row
            try:
                auto_row.children.append(component)
            except ValueError:
                result.append(auto_row)
                auto_row = ActionRow(component)
        else:
            if auto_row.width > 0:
                # if the current action row has items, finish it
                result.append(auto_row)
                auto_row = ActionRow()

            if isinstance(component, UIComponent):
                # append non-actionrow-child components as-is
                # (action rows, v2 components, or actionrow-child components in modals)
                result.append(component)

            elif isinstance(component, Sequence):
                result.append(ActionRow(*component))

            else:
                assert_never(component)
                msg = (
                    "`components` must be a single component, "
                    "a sequence/list of components (or action rows), "
                    "or a nested sequence/list of action row compatible components"
                )
                raise TypeError(msg)

    return result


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


def _message_component_to_item(
    component: ActionRowMessageComponentRaw,
) -> ActionRowChildComponent | None:
    if isinstance(
        component,
        (
            ButtonComponent,
            StringSelectComponent,
            UserSelectComponent,
            RoleSelectComponent,
            MentionableSelectComponent,
            ChannelSelectComponent,
        ),
    ):
        return _to_ui_component(component)  # pyright: ignore[reportReturnType]

    assert_never(component)
    return None
