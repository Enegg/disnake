# SPDX-License-Identifier: MIT

from __future__ import annotations

from typing import TYPE_CHECKING

__all__ = ("Reaction",)

if TYPE_CHECKING:
    from .emoji import Emoji
    from .message import Message
    from .partial_emoji import PartialEmoji
    from .types.message import Reaction as ReactionPayload


class Reaction:
    """Represents a reaction to a message.

    Depending on the way this object was created, some of the attributes can
    have a value of :data:`None`.

    .. collapse:: operations

        .. describe:: x == y

            Checks if two reactions are equal. This works by checking if the emoji
            is the same. So two messages with the same reaction will be considered
            "equal".

        .. describe:: x != y

            Checks if two reactions are not equal.

        .. describe:: hash(x)

            Returns the reaction's hash.

        .. describe:: str(x)

            Returns the string form of the reaction's emoji.

    Attributes
    ----------
    emoji: :class:`Emoji` | :class:`PartialEmoji` | :class:`str`
        The reaction emoji. May be a custom emoji, or a unicode emoji.
    count: :class:`int`
        Number of times this reaction was made
    me: :class:`bool`
        If the user sent this reaction.
    message: :class:`Message`
        The message this reaction belongs to.
    """

    __slots__ = ("message", "count", "emoji", "me")

    def __init__(
        self,
        *,
        message: Message,
        data: ReactionPayload,
        emoji: PartialEmoji | Emoji | str | None = None,
    ) -> None:
        self.message: Message = message
        # _get_emoji_from_data won't return None
        self.emoji: PartialEmoji | Emoji | str = emoji or message._state._get_emoji_from_data(
            data["emoji"]
        )  # pyright: ignore[reportAttributeAccessIssue]
        self.count: int = data.get("count", 1)
        self.me: bool = data["me"]

    def __eq__(self, other: object) -> bool:
        return isinstance(other, self.__class__) and other.emoji == self.emoji

    def __hash__(self) -> int:
        return hash(self.emoji)

    def __str__(self) -> str:
        return str(self.emoji)

    def __repr__(self) -> str:
        return f"<Reaction emoji={self.emoji!r} me={self.me} count={self.count}>"
