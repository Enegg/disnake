# SPDX-License-Identifier: MIT

from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any, TypeAlias, TypeVar

if TYPE_CHECKING:
    from disnake import CommandInteraction

T = TypeVar("T")

FuncT = TypeVar("FuncT", bound=Callable[..., Any])

Coro: TypeAlias = Coroutine[Any, Any, T]
CoroFunc: TypeAlias = Callable[..., Coro[Any]]

AnyContext: TypeAlias = "CommandInteraction"
AppCheck: TypeAlias = Callable[["CommandInteraction"], bool | Coro[bool]]
