# SPDX-License-Identifier: MIT

from __future__ import annotations

import asyncio
import logging
import warnings
from collections.abc import Iterable, Sequence
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    TypedDict,
    TypeVar,
    overload,
)

from typing_extensions import NotRequired, ParamSpec

import disnake
from disnake import CommandInteraction
from disnake.app_commands import ApplicationCommand
from disnake.custom_warnings import SyncWarning
from disnake.enums import ApplicationCommandType
from disnake.flags import ApplicationInstallTypes, InteractionContextTypes

from . import errors
from .base_core import AppCmdIndex, InvokableApplicationCommand
from .common_bot_base import CommonBotBase
from .ctx_menus_core import (
    InvokableMessageCommand,
    InvokableUserCommand,
)
from .flags import CommandSyncFlags
from .slash_core import InvokableSlashCommand, SubCommand, SubCommandGroup

if TYPE_CHECKING:
    from ._types import CoroFunc

__all__ = ("InteractionBotBase",)

MISSING: Any = disnake.utils.MISSING

T = TypeVar("T")
P = ParamSpec("P")
CFT = TypeVar("CFT", bound="CoroFunc")


_log = logging.getLogger(__name__)


class _Diff(TypedDict):
    no_changes: list[ApplicationCommand]
    upsert: list[ApplicationCommand]
    edit: list[ApplicationCommand]
    delete: list[ApplicationCommand]
    delete_ignored: NotRequired[list[ApplicationCommand]]


def _get_to_send_from_diff(diff: _Diff) -> list[ApplicationCommand]:
    return diff["no_changes"] + diff["upsert"] + diff["edit"] + diff.get("delete_ignored", [])


def _app_commands_diff(
    new_commands: Iterable[ApplicationCommand],
    old_commands: Iterable[ApplicationCommand],
) -> _Diff:
    new_cmds = {(cmd.name, cmd.type): cmd for cmd in new_commands}
    old_cmds = {(cmd.name, cmd.type): cmd for cmd in old_commands}

    diff: _Diff = {
        "no_changes": [],
        "upsert": [],
        "edit": [],
        "delete": [],
    }

    for name_and_type, new_cmd in new_cmds.items():
        old_cmd = old_cmds.get(name_and_type)
        if old_cmd is None:
            diff["upsert"].append(new_cmd)
        elif new_cmd._always_synced:
            diff["no_changes"].append(old_cmd)
            continue
        elif new_cmd != old_cmd:
            diff["edit"].append(new_cmd)
        else:
            diff["no_changes"].append(new_cmd)

    for name_and_type, old_cmd in old_cmds.items():
        if name_and_type not in new_cmds:
            diff["delete"].append(old_cmd)

    return diff


_diff_map = {
    "upsert": "To upsert:",
    "edit": "To edit:",
    "delete": "To delete:",
    "no_changes": "No changes:",
    "delete_ignored": "Ignored due to delete flags:",
}


def _format_diff(diff: _Diff) -> str:
    lines: list[str] = []
    for key, label in _diff_map.items():
        if key not in diff:
            continue
        lines.append(label)
        if changes := diff[key]:
            lines.extend(f"    <{cmd.__class__.__name__} name={cmd.name!r}>" for cmd in changes)
        else:
            lines.append("    -")

    return "\n".join(f"| {line}" for line in lines)


def _match_subcommand_chain(
    command: InvokableSlashCommand, chain: Sequence[str]
) -> InvokableSlashCommand | SubCommand | SubCommandGroup | None:
    """An internal function that returns a subcommand with a route matching the chain.
    If there's no match then :data:`None` is returned.
    """
    if command.name != chain[0]:
        return None

    match chain:
        case [_]:
            return command
        case [_, subcommand_name]:
            return command.children.get(subcommand_name)
        case [_, group_name, subcommand_name]:
            group = command.children.get(group_name)
            if isinstance(group, SubCommandGroup):
                return group.children.get(subcommand_name)
            return None
        case _:
            msg = "Expected at most 3 command name parts"
            raise ValueError(msg)


class InteractionBotBase(CommonBotBase):
    def __init__(
        self,
        *,
        command_sync_flags: CommandSyncFlags | None = None,
        test_guilds: Sequence[int] | None = None,
        default_install_types: ApplicationInstallTypes | None = None,
        default_contexts: InteractionContextTypes | None = None,
        **options: Any,
    ) -> None:
        if test_guilds and not all(isinstance(guild_id, int) for guild_id in test_guilds):
            msg = "test_guilds must be a sequence of int."
            raise ValueError(msg)

        super().__init__(**options)

        test_guilds = None if test_guilds is None else tuple(test_guilds)
        self._test_guilds: tuple[int, ...] | None = test_guilds

        if command_sync_flags is not None:
            # this makes a copy so it cannot be changed after setting
            command_sync_flags = CommandSyncFlags._from_value(command_sync_flags.value)
        else:
            command_sync_flags = CommandSyncFlags.default()

        self._command_sync_flags = command_sync_flags
        self._sync_queued: asyncio.Lock = asyncio.Lock()

        self._default_install_types = default_install_types
        self._default_contexts = default_contexts

        self._all_app_commands: dict[AppCmdIndex, InvokableApplicationCommand] = {}

    @property
    def command_sync_flags(self) -> CommandSyncFlags:
        """:class:`~.CommandSyncFlags`: The command sync flags configured for this bot.

        .. versionadded:: 2.7
        """
        return CommandSyncFlags._from_value(self._command_sync_flags.value)

    def add_app_command(self, app_command: InvokableApplicationCommand, /) -> None:
        """Adds an :class:`InvokableApplicationCommand` into the internal list of app commands.

        This is usually not called, instead shortcut decorators are used, such as
        :meth:`.slash_command`, :meth:`.user_command` or :meth:`.message_command`.

        The app command is registered to guilds specified in the ``guild_ids`` attribute.
        If this attribute is :data:`None` then the command is registered globally, unless
        the ``test_guilds`` parameter is specified in the bot constructor, in which case
        this command is registered to those guilds.

        .. versionadded:: |vnext|

        .. note::
            Any change to the command's ``name`` and ``guild_ids`` attributes
            after the command was added to the client are not supported and may
            result in undefined behaviour.


        Parameters
        ----------
        app_command: :class:`InvokableApplicationCommand`
            The app command to add.

        Raises
        ------
        ApplicationCommandRegistrationError
            The app command is already registered.
        TypeError
            The app command passed is not an instance of :class:`InvokableApplicationCommand`.
        """
        assert isinstance(self, disnake.Client)

        if isinstance(app_command, (SubCommand, SubCommandGroup)):
            msg = (
                "The app_command passed must be a top level command, "
                "not an instance of SubCommand or SubCommandGroup"
            )
            raise TypeError(msg)

        test_guilds = (None,) if self._test_guilds is None else self._test_guilds
        guild_ids = app_command.guild_ids or test_guilds

        app_command._apply_defaults(self)
        app_command.body.localize(self.i18n)

        # note: this is done in two separate steps/loops, so that any
        # errors from duplicate commands/indices don't result in an only
        # partially updated command cache
        indices: list[AppCmdIndex] = []
        for guild_id in guild_ids:
            cmd_index = AppCmdIndex(
                type=app_command.body.type, name=app_command.name, guild_id=guild_id
            )
            if cmd_index in self._all_app_commands:
                raise errors.ApplicationCommandRegistrationError(cmd_index)
            indices.append(cmd_index)

        for cmd_index in indices:
            # note that we're adding the same command object for each guild_id;
            # this ensures that any changes that happen to the command after add_app_command
            # (such as hook attachments or permission modifications) apply properly
            self._all_app_commands[cmd_index] = app_command

    @overload
    def _get_app_command(
        self,
        cmd_type: Literal[ApplicationCommandType.chat_input],
        name: str,
        *,
        guild_id: int | None = None,
    ) -> InvokableSlashCommand | None: ...
    @overload
    def _get_app_command(
        self,
        cmd_type: Literal[ApplicationCommandType.user],
        name: str,
        *,
        guild_id: int | None = None,
    ) -> InvokableUserCommand | None: ...
    @overload
    def _get_app_command(
        self,
        cmd_type: Literal[ApplicationCommandType.message],
        name: str,
        *,
        guild_id: int | None = None,
    ) -> InvokableMessageCommand | None: ...
    def _get_app_command(
        self, cmd_type: ApplicationCommandType, name: str, *, guild_id: int | None = None
    ) -> InvokableApplicationCommand | None:
        cmd_index = AppCmdIndex(type=cmd_type, name=name, guild_id=guild_id)
        return self._all_app_commands.get(cmd_index)

    def get_slash_command(
        self, name: str, *, guild_id: int | None = None
    ) -> InvokableSlashCommand | SubCommandGroup | SubCommand | None:
        """Works like ``Bot.get_command``, but for slash commands.

        If the name contains spaces, then it will assume that you are looking for a :class:`SubCommand` or
        a :class:`SubCommandGroup`.
        e.g: ``'foo bar'`` will get the sub command or group named ``bar`` of the top-level slash command
        ``foo`` if found, otherwise :data:`None`.

        Parameters
        ----------
        name: :class:`str`
            The name of the slash command to get.
        guild_id: :class:`int` | :data:`None`
            The guild ID corresponding to the slash command or :data:`None` if it's a global command.
            If this is not specified but multiple commands with this name exist, an error will be raised.

            .. versionadded:: |vnext|

        Raises
        ------
        ValueError
            The ``guild_id`` parameter was not provided in a case where different slash commands
            have the same name but different guild_ids, or the ``name`` parameter contained
            more than 3 space-separated parts.

        Returns
        -------
        :class:`InvokableSlashCommand` | :class:`SubCommandGroup` | :class:`SubCommand` | :data:`None`
            The slash command that was requested. If not found, returns :data:`None`.
        """
        name = name.removeprefix("/")  # tiny QOL fixup
        chain = name.split()
        if not chain:
            return None

        cmd = self._get_app_command(ApplicationCommandType.chat_input, chain[0], guild_id=guild_id)
        if cmd is None:
            return None
        return _match_subcommand_chain(cmd, chain)

    def get_user_command(
        self, name: str, *, guild_id: int | None = None
    ) -> InvokableUserCommand | None:
        """Gets an :class:`InvokableUserCommand` from the internal list
        of user commands.

        Parameters
        ----------
        name: :class:`str`
            The name of the user command to get.
        guild_id: :class:`int` | :data:`None`
            The guild ID corresponding to the user command or :data:`None` if it's a global command.
            If this is not specified but multiple commands with this name exist, an error will be raised.

            .. versionadded:: |vnext|

        Raises
        ------
        ValueError
            The ``guild_id`` parameter was not provided in a case where different user commands
            have the same name but different guild_ids.

        Returns
        -------
        :class:`InvokableUserCommand` | :data:`None`
            The user command that was requested. If not found, returns :data:`None`.
        """
        return self._get_app_command(ApplicationCommandType.user, name, guild_id=guild_id)

    def get_message_command(
        self, name: str, *, guild_id: int | None = None
    ) -> InvokableMessageCommand | None:
        """Gets an :class:`InvokableMessageCommand` from the internal list
        of message commands.

        Parameters
        ----------
        name: :class:`str`
            The name of the message command to get.
        guild_id: :class:`int` | :data:`None`
            The guild ID corresponding to the message command or :data:`None` if it's a global command.
            If this is not specified but multiple commands with this name exist, an error will be raised.

            .. versionadded:: |vnext|

        Raises
        ------
        ValueError
            The ``guild_id`` parameter was not provided in a case where different message commands
            have the same name but different guild_ids.

        Returns
        -------
        :class:`InvokableMessageCommand` | :data:`None`
            The message command that was requested. If not found, returns :data:`None`.
        """
        return self._get_app_command(ApplicationCommandType.message, name, guild_id=guild_id)

    # command synchronisation

    def _ordered_unsynced_commands(
        self,
    ) -> tuple[list[ApplicationCommand], dict[int, list[ApplicationCommand]]]:
        global_cmds: list[ApplicationCommand] = []
        guilds: dict[int, list[ApplicationCommand]] = {}

        for key, cmd in self._all_app_commands.items():
            if not cmd.auto_sync:
                cmd.body._always_synced = True

            guild_id = key.guild_id

            if guild_id is None:
                global_cmds.append(cmd.body)
            elif guild_id not in guilds:
                guilds[guild_id] = [cmd.body]
            else:
                guilds[guild_id].append(cmd.body)

        return global_cmds, guilds

    async def _cache_application_commands(self) -> None:
        if not isinstance(self, disnake.Client):
            raise NotImplementedError

        _, guilds = self._ordered_unsynced_commands()

        # Here we only cache global commands and commands from guilds that are specified in the code.
        # They're collected from the "test_guilds" kwarg of commands.InteractionBotBase
        # and the "guild_ids" kwarg of the decorators. This is the only way to avoid rate limits.
        # If we cache guild commands from everywhere, the limit of invalid requests gets exhausted.
        # This is because we don't know the scopes of the app in all guilds in advance, so we'll have to
        # catch a lot of "Forbidden" errors, exceeding the limit of 10k invalid requests in 10 minutes (for large bots).
        # However, our approach has blind spots. We deal with them in :meth:`process_application_commands`.

        try:
            commands = await self._connection.fetch_global_commands(with_localizations=True)
            self._connection._global_application_commands = {
                command.id: command for command in commands
            }
        except (disnake.HTTPException, TypeError):
            pass
        for guild_id in guilds:
            try:
                commands = await self._connection.fetch_guild_commands(
                    guild_id, with_localizations=True
                )
                if commands:
                    self._connection._guild_application_commands[guild_id] = {
                        command.id: command for command in commands
                    }
            except (disnake.HTTPException, TypeError):
                pass

    async def _sync_application_commands(self) -> None:
        if not isinstance(self, disnake.Client):
            raise NotImplementedError

        if not self._command_sync_flags._sync_enabled or self._is_closed or self.loop.is_closed():
            return

        # We assume that all commands are already cached.
        # Group all invocable commands by guild IDs:
        global_cmds, guild_cmds = self._ordered_unsynced_commands()

        if self._command_sync_flags.sync_global_commands:
            # Update global commands first
            diff = _app_commands_diff(
                global_cmds, self._connection._global_application_commands.values()
            )
            if not self._command_sync_flags.allow_command_deletion:
                # because allow_command_deletion is disabled, we want to never automatically delete a command
                # so we move the delete commands to delete_ignored
                diff["delete_ignored"] = diff["delete"]
                diff["delete"] = []
            update_required = bool(diff["upsert"] or diff["edit"] or diff["delete"])

            # Show the difference
            self._log_sync_debug(
                "Application command synchronization:\n"
                "GLOBAL COMMANDS\n"
                "===============\n"
                f"| Update is required: {update_required}\n{_format_diff(diff)}"
            )

            if update_required:
                # Notice that we don't do any API requests if there're no changes.
                to_send = _get_to_send_from_diff(diff)
                try:
                    await self._connection.bulk_overwrite_global_commands(to_send)
                except Exception as e:
                    warnings.warn(
                        f"Failed to overwrite global commands due to {e}", SyncWarning, stacklevel=1
                    )

        # Same process but for each specified guild individually.
        # Notice that we're not doing this for every single guild for optimisation purposes.
        # See the note in :meth:`_cache_application_commands` about guild app commands.
        if self._command_sync_flags.sync_guild_commands:
            for guild_id, cmds in guild_cmds.items():
                current_guild_cmds = self._connection._guild_application_commands.get(guild_id, {})
                diff = _app_commands_diff(cmds, current_guild_cmds.values())
                if not self._command_sync_flags.allow_command_deletion:
                    # because allow_command_deletion is disabled, we want to never automatically delete a command
                    # so we move the delete commands to delete_ignored
                    diff["delete_ignored"] = diff["delete"]
                    diff["delete"] = []
                update_required = bool(diff["upsert"] or diff["edit"] or diff["delete"])

                # Show diff
                self._log_sync_debug(
                    "Application command synchronization:\n"
                    f"COMMANDS IN {guild_id}\n"
                    "===============================\n"
                    f"| Update is required: {update_required}\n{_format_diff(diff)}"
                )

                # Do API requests and cache
                if update_required:
                    to_send = _get_to_send_from_diff(diff)
                    try:
                        await self._connection.bulk_overwrite_guild_commands(guild_id, to_send)
                    except Exception as e:
                        warnings.warn(
                            f"Failed to overwrite commands in <Guild id={guild_id}> due to {e}",
                            SyncWarning,
                            stacklevel=1,
                        )
        # Last debug message
        self._log_sync_debug("Command synchronization task has finished")

    def _log_sync_debug(self, text: str) -> None:
        if self._command_sync_flags.sync_commands_debug:
            # if sync debugging is enabled, *always* output logs
            if _log.isEnabledFor(logging.INFO):
                # if the log level is `INFO` or higher, use that
                _log.info(text)
            else:
                # if not, nothing would be logged, so just print instead
                print(text)
        else:
            # if debugging is not explicitly enabled, always use the debug log level
            _log.debug(text)

    async def _prepare_application_commands(self) -> None:
        if not isinstance(self, disnake.Client):
            raise NotImplementedError

        async with self._sync_queued:
            await self.wait_until_first_connect()
            await self._cache_application_commands()
            await self._sync_application_commands()

    # command processing

    async def process_app_command_autocompletion(self, inter: CommandInteraction) -> None:
        """|coro|

        This function processes the application command autocompletions.
        Without this coroutine, none of the autocompletions will be performed.

        By default, this coroutine is called inside the :func:`.on_application_command_autocomplete`
        event. If you choose to override the :func:`.on_application_command_autocomplete` event, then
        you should invoke this coroutine as well.

        Parameters
        ----------
        inter: :class:`disnake.ApplicationCommandInteraction`
            The interaction to process.
        """
        # `inter.data.guild_id` is the guild ID the command is registered to,
        # so this is correct even when a global command is called from a guild
        cmd_index = AppCmdIndex(
            type=inter.data.type, name=inter.data.name, guild_id=inter.data.guild_id
        )

        # this is generally expected to be a slash command, but check
        # nonetheless for `None` and in case a new autocompletable type is added
        slash_command = self._all_app_commands.get(cmd_index)
        if not isinstance(slash_command, InvokableSlashCommand):
            return

        if slash_command.guild_ids is None or inter.guild_id in slash_command.guild_ids:
            await slash_command._call_relevant_autocompleter(inter)

    async def process_application_commands(self, interaction: CommandInteraction) -> None:
        """|coro|

        This function processes the application commands that have been registered
        to the bot and other groups. Without this coroutine, none of the
        application commands will be triggered.

        By default, this coroutine is called inside the :func:`.on_application_command`
        event. If you choose to override the :func:`.on_application_command` event, then
        you should invoke this coroutine as well.

        Parameters
        ----------
        interaction: :class:`disnake.ApplicationCommandInteraction`
            The interaction to process commands for.
        """
        if not isinstance(self, disnake.Client):
            msg = "This method is only usable in disnake.Client subclasses"
            raise NotImplementedError(msg)

        # This usually comes from the blind spots of the sync algorithm.
        # Since not all guild commands are cached, it is possible to experience such issues
        # when a guild *used to* have synced app commands, but they have been removed from the
        # bot/cache, in which case the commands remain registered with the API.
        if (
            # if we're not currently syncing,
            not self._sync_queued.locked()
            # and we're instructed to sync guild commands,
            and self._command_sync_flags.sync_guild_commands
            # and we're in a guild and the current command was registered to a guild,
            and interaction.guild_id
            and interaction.data.guild_id
            # and we don't know the command
            and not self.get_guild_command(interaction.guild_id, interaction.data.id)
        ):
            warnings.warn(
                f"This command is not present in the bot's command cache for guild ID {interaction.guild_id}."
                " This can usually happen after removing the guild from the `guild_ids` of a command,"
                " or from the `test_guilds` of the bot."
                " To resolve this, consider clearing the guild command using"
                f" `await bot.bulk_overwrite_guild_commands({interaction.guild_id}, [])`.",
                SyncWarning,
                stacklevel=2,
            )
            return

        command_type = interaction.data.type
        # `inter.data.guild_id` is the guild ID the command is registered to,
        # so this is correct even when a global command is called from a guild
        cmd_index = AppCmdIndex(
            type=command_type, name=interaction.data.name, guild_id=interaction.data.guild_id
        )

        if (app_command := self._all_app_commands.get(cmd_index)) is None:
            # If we are here, the command being invoked is either unknown or has an unknown type.
            # This usually happens if auto sync is disabled, so let's just ignore this.
            return
        if (type_name := command_type._command_name) is None:
            # see above
            return
        event_name = f"{type_name}_command"

        self.dispatch(event_name, interaction)
        try:
            await app_command.invoke(interaction)
            self.dispatch(f"{event_name}_completion", interaction)
        except errors.CommandError:
            pass

    async def on_application_command(self, interaction: CommandInteraction) -> None:
        await self.process_application_commands(interaction)

    async def on_application_command_autocomplete(self, interaction: CommandInteraction) -> None:
        await self.process_app_command_autocompletion(interaction)
