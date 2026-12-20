# SPDX-License-Identifier: MIT

from __future__ import annotations

import asyncio
import functools
from abc import ABC
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple, TypeAlias, TypedDict, TypeVar, overload

from disnake import ApplicationCommandType
from disnake.app_commands import ApplicationCommand
from disnake.flags import ApplicationInstallTypes, InteractionContextTypes
from disnake.permissions import Permissions
from disnake.utils import (
    _generated,
    _overload_with_permissions,
)

from .errors import CommandError, CommandInvokeError

if TYPE_CHECKING:
    from typing import Concatenate

    from typing_extensions import ParamSpec, Self, Unpack

    from disnake.interactions import CommandInteraction

    from ._types import AppCheck, Coro
    from .interaction_bot_base import InteractionBotBase

    ApplicationCommandInteractionT = TypeVar(
        "ApplicationCommandInteractionT", bound=CommandInteraction, covariant=True
    )

    P = ParamSpec("P")

    CommandCallback: TypeAlias = Callable[..., Coro[Any]]
    InteractionCommandCallback: TypeAlias = Callable[
        Concatenate[ApplicationCommandInteractionT, P], Coro[Any]
    ]

    class _AppCommandArgs(TypedDict, total=False):
        guild_only: bool
        extras: dict[str, Any] | None
        checks: list[AppCheck]


__all__ = (
    "AppCmdIndex",
    "InvokableApplicationCommand",
    "default_member_permissions",
    "install_types",
    "contexts",
)


T = TypeVar("T")
AppCommandT = TypeVar("AppCommandT", bound="InvokableApplicationCommand")


def _get_overridden_method(method):
    return getattr(method.__func__, "__cog_special_method__", method)


def wrap_callback(coro):
    @functools.wraps(coro)
    async def wrapped(*args, **kwargs):
        try:
            ret = await coro(*args, **kwargs)
        except CommandError:
            raise
        except asyncio.CancelledError:
            return None
        except Exception as exc:
            raise CommandInvokeError(exc) from exc
        return ret

    return wrapped


class AppCmdIndex(NamedTuple):
    """A named tuple used for indexing :class:`InvokableApplicationCommand`
    objects handled by the bot.

    .. versionadded:: |vnext|

    Attributes
    ----------
    type: :class:`.ApplicationCommandType`
        The type of the application command being stored.
    name: :class:`str`
        The name of the application command being stored.
    guild_id: :class:`int` | :data:`None`
        One of the guild IDs this command is registered to,
        or :data:`None` if it's a global command.
    """

    type: ApplicationCommandType
    name: str
    guild_id: int | None


class InvokableApplicationCommand(ABC):
    r"""A base class that implements the protocol for a bot application command.

    These are not created manually, instead they are created via the
    decorator or functional interface.

    The following classes implement this ABC:

    - :class:`~.InvokableSlashCommand`
    - :class:`~.InvokableMessageCommand`
    - :class:`~.InvokableUserCommand`

    Attributes
    ----------
    name: :class:`str`
        The name of the command.
    qualified_name: :class:`str`
        The full command name, including parent names in the case of slash subcommands or groups.
        For example, the qualified name for ``/one two three`` would be ``one two three``.
    body: :class:`.ApplicationCommand`
        An object being registered in the API.
    callback: :ref:`coroutine function <coroutine>`
        The coroutine function that is executed when the command is called.
    cog: :class:`Cog` | :data:`None`
        The cog that this command belongs to. :data:`None` if there isn't one.
    checks: :class:`list`\[:class:`~collections.abc.Callable`\[[:class:`.ApplicationCommandInteraction`], :class:`bool`]]
        A list of predicates that verifies if the command could be executed
        with the given :class:`.ApplicationCommandInteraction` as the sole parameter. If an exception
        is necessary to be thrown to signal failure, then one inherited from
        :exc:`.CommandError` should be used. Note that if the checks fail then
        :exc:`.CheckFailure` exception is raised to the :func:`.on_slash_command_error`
        event.
    guild_ids: :class:`tuple`\[:class:`int`, ...] | :data:`None`
        The list of IDs of the guilds where the command is synced. :data:`None` if this command is global.
    auto_sync: :class:`bool`
        Whether to automatically register the command.
    extras: :class:`dict`\[:class:`str`, :data:`~typing.Any`]
        A dict of user provided extras to attach to the command.

        .. versionadded:: 2.5
    """

    __original_kwargs__: dict[str, Any]
    body: ApplicationCommand

    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        self = super().__new__(cls)
        # todo: refactor to not require None and change this to be based on the presence of a kwarg
        self.__original_kwargs__ = {k: v for k, v in kwargs.items() if v is not None}
        return self

    def __init__(
        self, func: CommandCallback, *, name: str | None = None, **kwargs: Unpack[_AppCommandArgs]
    ) -> None:
        self.__command_flag__ = None
        self._callback: CommandCallback = func
        self.name: str = name or func.__name__
        self.qualified_name: str = self.name
        # Annotation parser needs this attribute because body doesn't exist at this moment.
        # We will use this attribute later in order to set the allowed contexts.
        self._guild_only: bool = kwargs.get("guild_only", False)

        self.checks: list[AppCheck] = kwargs.get("checks", [])

        self.guild_ids: tuple[int, ...] | None = None
        self.auto_sync: bool = True

    def _apply_guild_only(self) -> None:
        # If we have a `GuildCommandInteraction` annotation, set `contexts` and `install_types` accordingly.
        # This matches the old pre-user-apps behavior.
        if self._guild_only:
            # n.b. this overwrites any user-specified parameter
            # FIXME(3.0): this should raise if these were set elsewhere (except `*_command_attrs`) already
            self.body.contexts = InteractionContextTypes(guild=True)
            self.body.install_types = ApplicationInstallTypes(guild=True)

    def _apply_defaults(self, bot: InteractionBotBase) -> None:
        self.body._default_install_types = bot._default_install_types
        self.body._default_contexts = bot._default_contexts

    @property
    def default_member_permissions(self) -> Permissions | None:
        """:class:`.Permissions` | :data:`None`: The default required member permissions for this command.
        A member must have *all* these permissions to be able to invoke the command in a guild.

        This is a default value, the set of users/roles that may invoke this command can be
        overridden by moderators on a guild-specific basis, disregarding this setting.

        If :data:`None` is returned, it means everyone can use the command by default.
        If an empty :class:`.Permissions` object is returned (that is, all permissions set to ``False``),
        this means no one can use the command.

        .. versionadded:: 2.5
        """
        return self.body.default_member_permissions

    @property
    def install_types(self) -> ApplicationInstallTypes | None:
        """:class:`.ApplicationInstallTypes` | :data:`None`: The installation types
        where the command is available. Only available for global commands.

        .. versionadded:: 2.10
        """
        return self.body.install_types

    @property
    def contexts(self) -> InteractionContextTypes | None:
        """:class:`.InteractionContextTypes` | :data:`None`: The interaction contexts
        where the command can be used. Only available for global commands.

        .. versionadded:: 2.10
        """
        return self.body.contexts

    @property
    def callback(self) -> CommandCallback:
        return self._callback

    async def __call__(self, interaction: CommandInteraction, *args: Any, **kwargs: Any) -> Any:
        """|coro|

        Calls the internal callback that the application command holds.

        .. note::

            This bypasses all mechanisms -- including checks, converters,
            invoke hooks, cooldowns, etc. You must take care to pass
            the proper arguments and types to this function.

        """
        return await self.callback(interaction, *args, **kwargs)

    # This method isn't really usable in this class, but it's usable in subclasses.
    async def invoke(self, inter: CommandInteraction, *args: Any, **kwargs: Any) -> None:
        try:
            await self(inter, *args, **kwargs)
        except CommandError:
            raise
        except asyncio.CancelledError:
            return
        except Exception as exc:
            raise CommandInvokeError(exc) from exc


@overload
@_generated
def default_member_permissions(
    value: int = 0,
    *,
    add_reactions: bool = ...,
    administrator: bool = ...,
    attach_files: bool = ...,
    ban_members: bool = ...,
    bypass_slowmode: bool = ...,
    change_nickname: bool = ...,
    connect: bool = ...,
    create_events: bool = ...,
    create_forum_threads: bool = ...,
    create_guild_expressions: bool = ...,
    create_instant_invite: bool = ...,
    create_private_threads: bool = ...,
    create_public_threads: bool = ...,
    deafen_members: bool = ...,
    embed_links: bool = ...,
    external_emojis: bool = ...,
    external_stickers: bool = ...,
    kick_members: bool = ...,
    manage_channels: bool = ...,
    manage_emojis: bool = ...,
    manage_emojis_and_stickers: bool = ...,
    manage_events: bool = ...,
    manage_guild: bool = ...,
    manage_guild_expressions: bool = ...,
    manage_messages: bool = ...,
    manage_nicknames: bool = ...,
    manage_permissions: bool = ...,
    manage_roles: bool = ...,
    manage_threads: bool = ...,
    manage_webhooks: bool = ...,
    mention_everyone: bool = ...,
    moderate_members: bool = ...,
    move_members: bool = ...,
    mute_members: bool = ...,
    pin_messages: bool = ...,
    priority_speaker: bool = ...,
    read_message_history: bool = ...,
    read_messages: bool = ...,
    request_to_speak: bool = ...,
    send_messages: bool = ...,
    send_messages_in_threads: bool = ...,
    send_polls: bool = ...,
    send_tts_messages: bool = ...,
    send_voice_messages: bool = ...,
    set_voice_channel_status: bool = ...,
    speak: bool = ...,
    start_embedded_activities: bool = ...,
    stream: bool = ...,
    use_application_commands: bool = ...,
    use_embedded_activities: bool = ...,
    use_external_apps: bool = ...,
    use_external_emojis: bool = ...,
    use_external_sounds: bool = ...,
    use_external_stickers: bool = ...,
    use_slash_commands: bool = ...,
    use_soundboard: bool = ...,
    use_voice_activation: bool = ...,
    view_audit_log: bool = ...,
    view_channel: bool = ...,
    view_creator_monetization_analytics: bool = ...,
    view_guild_insights: bool = ...,
) -> Callable[[T], T]: ...


@overload
@_generated
def default_member_permissions(
    value: int = 0,
) -> Callable[[T], T]: ...


@_overload_with_permissions
def default_member_permissions(value: int = 0, **permissions: bool) -> Callable[[T], T]:
    """A decorator that sets default required member permissions for the application command.
    Unlike :func:`~.has_permissions`, this decorator does not add any checks.
    Instead, it prevents the command from being run by members without *all* required permissions,
    if not overridden by moderators on a guild-specific basis.

    See also the ``default_member_permissions`` parameter for application command decorators.

    .. note::
        This does not work with slash subcommands/groups.

    .. versionadded:: 2.5

    Example
    -------

    This would only allow members with :attr:`~.Permissions.manage_messages` *and*
    :attr:`~.Permissions.view_audit_log` permissions to use the command by default,
    however moderators can override this and allow/disallow specific users and
    roles to use the command in their guilds regardless of this setting.

    .. code-block:: python3

        @bot.slash_command()
        @commands.default_member_permissions(manage_messages=True, view_audit_log=True)
        async def purge(inter, num: int):
            ...

    Parameters
    ----------
    value: :class:`int`
        A raw permission bitfield of an integer representing the required permissions.
        May be used instead of specifying kwargs.
    **permissions: bool
        The required permissions for a command. A member must have *all* these
        permissions to be able to invoke the command.
        Setting a permission to ``False`` does not affect the result.
    """
    if isinstance(value, bool):
        msg = "`value` cannot be a bool value"
        raise TypeError(msg)
    perms_value = Permissions(value, **permissions).value

    def decorator(func: T) -> T:
        from .slash_core import SubCommand, SubCommandGroup

        if isinstance(func, InvokableApplicationCommand):
            if isinstance(func, (SubCommand, SubCommandGroup)):
                msg = "Cannot set `default_member_permissions` on subcommands or subcommand groups"
                raise TypeError(msg)
            if func.body._default_member_permissions is not None:
                msg = "Cannot set `default_member_permissions` in both parameter and decorator"
                raise ValueError(msg)
            func.body._default_member_permissions = perms_value
        else:
            func.__default_member_permissions__ = perms_value  # pyright: ignore[reportAttributeAccessIssue]
        return func

    return decorator


def install_types(*, guild: bool = False, user: bool = False) -> Callable[[T], T]:
    """A decorator that sets the installation types where the
    application command is available.

    See also the ``install_types`` parameter for application command decorators.

    .. note::
        This does not work with slash subcommands/groups.

    .. versionadded:: 2.10

    Parameters
    ----------
    **params: bool
        The installation types; see :class:`.ApplicationInstallTypes`.
        Setting a parameter to ``False`` does not affect the result.
    """

    def decorator(func: T) -> T:
        from .slash_core import SubCommand, SubCommandGroup

        install_types = ApplicationInstallTypes(guild=guild, user=user)
        if isinstance(func, InvokableApplicationCommand):
            if isinstance(func, (SubCommand, SubCommandGroup)):
                msg = "Cannot set `install_types` on subcommands or subcommand groups"
                raise TypeError(msg)
            # special case - don't overwrite if `_guild_only` was set, since that takes priority
            if not func._guild_only:
                if func.body.install_types is not None:
                    msg = "Cannot set `install_types` in both parameter and decorator"
                    raise ValueError(msg)
                func.body.install_types = install_types
        else:
            func.__install_types__ = install_types  # pyright: ignore[reportAttributeAccessIssue]
        return func

    return decorator


def contexts(
    *, guild: bool = False, bot_dm: bool = False, private_channel: bool = False
) -> Callable[[T], T]:
    """A decorator that sets the interaction contexts where the application command can be used.

    See also the ``contexts`` parameter for application command decorators.

    .. note::
        This does not work with slash subcommands/groups.

    .. versionadded:: 2.10

    Parameters
    ----------
    **params: bool
        The interaction contexts; see :class:`.InteractionContextTypes`.
        Setting a parameter to ``False`` does not affect the result.
    """

    def decorator(func: T) -> T:
        from .slash_core import SubCommand, SubCommandGroup

        contexts = InteractionContextTypes(
            guild=guild, bot_dm=bot_dm, private_channel=private_channel
        )
        if isinstance(func, InvokableApplicationCommand):
            if isinstance(func, (SubCommand, SubCommandGroup)):
                msg = "Cannot set `contexts` on subcommands or subcommand groups"
                raise TypeError(msg)
            # special case - don't overwrite if `_guild_only` was set, since that takes priority
            if not func._guild_only:
                if func.body.contexts is not None:
                    msg = "Cannot set `contexts` in both parameter and decorator"
                    raise ValueError(msg)
                func.body.contexts = contexts
        else:
            func.__contexts__ = contexts  # pyright: ignore[reportAttributeAccessIssue]
        return func

    return decorator
