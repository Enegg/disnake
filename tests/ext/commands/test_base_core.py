# SPDX-License-Identifier: MIT

import warnings

import pytest

import disnake
from disnake import Permissions
from disnake.ext import commands


class DecoratorMeta:
    def __init__(self, type: str) -> None:
        self.decorator = {
            "slash": commands.slash_command,
            "user": commands.user_command,
            "message": commands.message_command,
        }[type]
        self.attr_key = f"{type}_command_attrs"


@pytest.fixture(params=["slash", "user", "message"])
def meta(request) -> DecoratorMeta:
    return DecoratorMeta(request.param)


class TestDefaultPermissions:
    def test_decorator(self, meta: DecoratorMeta) -> None:
        @meta.decorator(default_member_permissions=64)
        async def cmd(_) -> None: ...

        @commands.default_member_permissions(64)
        @meta.decorator()
        async def above(_) -> None: ...

        @meta.decorator()
        @commands.default_member_permissions(64)
        async def below(_) -> None: ...

        assert cmd.default_member_permissions == Permissions(64)
        assert above.default_member_permissions == Permissions(64)
        assert below.default_member_permissions == Permissions(64)

    def test_decorator_overwrite(self, meta: DecoratorMeta) -> None:
        # putting the decorator above should fail
        with pytest.raises(ValueError, match="Cannot set `default_member_permissions`"):

            @commands.default_member_permissions(32)
            @meta.decorator(default_member_permissions=64)
            async def above(_) -> None: ...

        # putting the decorator below shouldn't fail, for now
        # FIXME: (this is a side effect of how command copying works,
        # and while this *should* probably fail, we're just testing
        # for regressions for now)
        @meta.decorator(default_member_permissions=64)
        @commands.default_member_permissions(32)
        async def below(_) -> None: ...

        assert below.default_member_permissions == Permissions(32)


def test_contexts_guildcommandinteraction(meta: DecoratorMeta) -> None:
    # this shouldn't raise, it should be silently ignored
    @commands.contexts(bot_dm=True)
    @commands.install_types(user=True)
    # this is a legacy parameter, essentially the same as using `GuildCommandInteraction`
    @meta.decorator(guild_only=True)
    async def cmd(_) -> None: ...

    assert cmd.contexts == disnake.InteractionContextTypes(guild=True)
    assert cmd.install_types == disnake.ApplicationInstallTypes(guild=True)


class TestDefaultContexts:
    @pytest.fixture
    def bot(self) -> commands.InteractionBot:
        return commands.InteractionBot(
            default_contexts=disnake.InteractionContextTypes(bot_dm=True)
        )

    def test_default(self, bot: commands.InteractionBot) -> None:
        @bot.slash_command()
        async def c(inter) -> None: ...

        assert c.body.to_dict().get("contexts") == [1]
        assert "dm_permission" not in c.body.to_dict()

    def test_decorator_override(self, bot: commands.InteractionBot) -> None:
        @commands.contexts(private_channel=True)
        @bot.slash_command()
        async def c(inter) -> None: ...

        assert c.body.to_dict().get("contexts") == [2]

    def test_annotation_override(self, bot: commands.InteractionBot) -> None:
        @bot.slash_command()
        async def c(inter: disnake.GuildCommandInteraction) -> None: ...

        assert c.body.to_dict().get("contexts") == [0]

    def test_dm_permission(self, bot: commands.InteractionBot) -> None:
        with warnings.catch_warnings(record=True):

            @bot.slash_command(dm_permission=False)  # pyright: ignore[reportDeprecated]
            async def c(inter) -> None: ...

        # if dm_permission was set, the `contexts` default shouldn't apply
        assert c.body.to_dict().get("contexts") is None
        assert c.body.to_dict().get("dm_permission") is False


def test_localization_copy() -> None:
    @commands.slash_command()
    async def cmd(
        inter,
        param: int = commands.Param(name=disnake.Localized("param", key="PARAM")),
    ) -> None: ...

    with pytest.warns(disnake.LocalizationWarning):
        assert cmd.options[0].name_localizations.data is None
