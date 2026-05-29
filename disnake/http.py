# SPDX-License-Identifier: MIT

from __future__ import annotations

import asyncio
import logging
import re
import sys
import weakref
from collections.abc import Coroutine, Iterable, Mapping, Sequence
from errno import ECONNRESET
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Final,
    Literal,
    TypeAlias,
    TypeVar,
    cast,
    overload,
)
from urllib.parse import quote as _uriquote

import aiohttp
import yarl
from typing_extensions import TypedDict, Unpack

from . import __version__, utils
from .errors import (
    DiscordServerError,
    Forbidden,
    GatewayNotFound,
    HTTPException,
    LoginFailure,
    NotFound,
)
from .gateway import DiscordClientWebSocketResponse, GatewayParams
from .utils import MISSING

_log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from types import TracebackType

    from typing_extensions import Never, Self

    from .enums import InteractionResponseType
    from .file import File
    from .message import Attachment
    from .types import (
        appinfo,
        channel,
        components,
        embed,
        emoji,
        entitlement,
        gateway,
        guild,
        interactions,
        invite,
        member,
        message,
        poll,
        role,
        sku,
        subscription,
        threads,
        user,
        webhook,
    )
    from .types.snowflake import Snowflake, SnowflakeList

    T = TypeVar("T")
    Response = Coroutine[Any, Any, T]

_API_VERSION = 10


def _workaround_set_api_version(version: Literal[9, 10]) -> None:
    """Stopgap measure for verified bots without message content intent while intent is not enforced on api v9.

    .. note::
        This must be ran **before** connecting to the gateway.
    """
    if version not in (9, 10):
        msg = "version must be either 9 or 10"
        raise TypeError(msg)

    global _API_VERSION  # noqa: PLW0603
    _API_VERSION = version
    Route.BASE = f"https://discord.com/api/v{_API_VERSION}"


USER_AGENT: Final[str] = (  # noqa: UP032
    "DiscordBot (https://github.com/DisnakeDev/disnake {0}) Python/{1[0]}.{1[1]} aiohttp/{2}"
).format(__version__, sys.version_info, aiohttp.__version__)


async def json_or_text(response: aiohttp.ClientResponse) -> dict[str, Any] | str:
    text = await response.text(encoding="utf-8")
    try:
        if response.headers["content-type"] == "application/json":
            return utils._from_json(text)
    except KeyError:
        # Thanks Cloudflare
        pass

    return text


def set_attachments(payload: dict[str, Any], files: Sequence[File]) -> None:
    """Updates the payload's attachments list based on the provided files

    note: this method modifies the provided ``payload`` and ``payload["attachments"]`` collections
    """
    attachments: list[message.AttachmentRequestData] = payload.get("attachments", [])
    for index, file in enumerate(files):
        attachments.append(
            {
                "id": index,
                "description": file.description,
                "is_spoiler": file.spoiler,
            }
        )

    # if existing attachments weren't in the payload before and we
    # didn't add any new ones, don't add the list to the payload.
    if attachments:
        payload["attachments"] = attachments


def to_multipart(payload: Mapping[str, Any], files: Sequence[File]) -> list[dict[str, Any]]:
    """Converts the payload and list of files to a multipart payload,
    as specified by https://docs.discord.com/developers/reference#uploading-files
    """
    multipart: list[dict[str, Any]] = []
    for index, file in enumerate(files):
        multipart.append(
            {
                "name": f"files[{index}]",
                "value": file.fp,
                "filename": file.filename,
                "content_type": "application/octet-stream",
            }
        )

    multipart.append({"name": "payload_json", "value": utils._to_json(payload)})
    return multipart


def to_multipart_with_attachments(
    payload: dict[str, Any], files: Sequence[File]
) -> list[dict[str, Any]]:
    """Updates the payload's attachments and converts it to a multipart payload

    Shorthand for ``set_attachments`` + ``to_multipart``
    """
    set_attachments(payload, files)
    return to_multipart(payload, files)


class RouteParameters(TypedDict, total=False):
    # major parameters
    channel_id: Snowflake
    guild_id: Snowflake
    webhook_id: Snowflake
    webhook_token: str

    user_id: Snowflake
    message_id: Snowflake
    answer_id: Snowflake
    reaction_emoji: str
    member_id: Snowflake
    template_code: str
    sticker_id: Snowflake
    pack_id: Snowflake
    emoji_id: Snowflake
    integration_id: Snowflake
    invite_id: str
    role_id: Snowflake
    overwrite_id: Snowflake
    event_id: Snowflake
    rule_id: Snowflake
    application_id: Snowflake
    entitlement_id: Snowflake
    sku_id: Snowflake
    subscription_id: Snowflake
    command_id: Snowflake
    interaction_id: Snowflake
    interaction_token: str
    sound_id: Snowflake


# https://docs.python.org/3/library/http.html#http-methods
HTTPMethod: TypeAlias = Literal["GET", "POST", "PUT", "DELETE", "PATCH"]


class Route:
    BASE: ClassVar[str] = "https://discord.com/api/v10"

    def __init__(
        self, method: HTTPMethod, path: str, **parameters: Unpack[RouteParameters]
    ) -> None:
        self.method: HTTPMethod = method
        self.path: str = path
        url = self.BASE + self.path
        if parameters:
            url = url.format_map(
                {
                    # `/` should not be considered a safe character by default
                    k: _uriquote(v, safe="") if isinstance(v, str) else v
                    for k, v in parameters.items()
                }
            )
        self.url: str = url

        # parameters used in buckets
        self.channel_id: Snowflake | None = parameters.get("channel_id")
        self.guild_id: Snowflake | None = parameters.get("guild_id")
        self.webhook_id: Snowflake | None = parameters.get("webhook_id")
        self.webhook_token: str | None = parameters.get("webhook_token")

    @property
    def bucket(self) -> str:
        # the bucket is just method + path w/ major parameters
        return f"{self.channel_id}:{self.guild_id}:{self.path}"


class MaybeUnlock:
    def __init__(self, lock: asyncio.Lock) -> None:
        self.lock: asyncio.Lock = lock
        self._unlock: bool = True

    def __enter__(self) -> Self:
        return self

    def defer(self) -> None:
        self._unlock = False

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._unlock:
            self.lock.release()


# For some reason, the Discord voice websocket expects this header to be
# completely lowercase while aiohttp respects spec and does it as case-insensitive
aiohttp.hdrs.WEBSOCKET = "websocket"  # pyright: ignore[reportAttributeAccessIssue]


class HTTPClient:
    """Represents an HTTP client sending HTTP requests to the Discord API."""

    def __init__(
        self,
        connector: aiohttp.BaseConnector | None = None,
        *,
        loop: asyncio.AbstractEventLoop,
        proxy: str | None = None,
        proxy_auth: aiohttp.BasicAuth | None = None,
        unsync_clock: bool = True,
    ) -> None:
        self.loop: asyncio.AbstractEventLoop = loop
        self.connector = connector
        self.__session: aiohttp.ClientSession = MISSING  # filled in static_login
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
        self._global_over: asyncio.Event = asyncio.Event()
        self._global_over.set()
        self.token: str | None = None
        self.bot_token: bool = False
        self.proxy: str | None = proxy
        self.proxy_auth: aiohttp.BasicAuth | None = proxy_auth
        self.use_clock: bool = not unsync_clock

        # n.b. if this is changed after the ClientSession is created,
        # the new user agent will not be used until the session is recreated
        self.user_agent: str = USER_AGENT

    def recreate(self) -> None:
        if self.__session.closed:
            self.__session = aiohttp.ClientSession(
                connector=self.connector,
                ws_response_class=DiscordClientWebSocketResponse,
                headers={
                    "User-Agent": self.user_agent,
                },
            )

    async def ws_connect(self, url: str, *, compress: int = 0) -> aiohttp.ClientWebSocketResponse:
        timeout = cast(
            "Any",
            aiohttp.ClientWSTimeout(ws_close=30.0)  # pyright: ignore[reportCallIssue]
            if hasattr(aiohttp, "ClientWSTimeout")
            else 30.0,
        )

        # in Python 3.10, ws_connect() returns a `Response[bool]` instead of `Response[Literal[True]]`,
        # so this explicit annotation is required to avoid typing issues
        ws: aiohttp.ClientWebSocketResponse[Any] = await self.__session.ws_connect(
            url,
            proxy_auth=self.proxy_auth,
            proxy=self.proxy,
            max_msg_size=0,
            timeout=timeout,
            autoclose=False,
            headers={
                "User-Agent": self.user_agent,
            },
            compress=compress,
        )
        return ws

    async def request(
        self,
        route: Route,
        *,
        files: Sequence[File] | None = None,
        form: Iterable[Mapping[str, Any]] | None = None,
        reason: str | None = None,
        # note: _RequestOptions requires aiohttp>=3.10, but its absence on <3.10 shouldn't cause
        # issues thanks to __future__, besides resulting in **kwargs: Unknown
        **kwargs: Unpack[aiohttp.client._RequestOptions],
    ) -> Any:
        bucket = route.bucket
        method = route.method
        url = route.url

        lock = self._locks.get(bucket)
        if lock is None:
            self._locks[bucket] = lock = asyncio.Lock()

        # header creation
        # User-Agent is set on the session itself
        headers: dict[str, str] = {}

        if self.token is not None:
            headers["Authorization"] = "Bot " + self.token
        # some checking if it's a JSON request
        if "json" in kwargs:
            headers["Content-Type"] = "application/json"
            kwargs["data"] = utils._to_json(kwargs.pop("json"))
        if reason:
            headers["X-Audit-Log-Reason"] = _uriquote(reason, safe="/ ")

        kwargs["headers"] = headers

        # Proxy support
        if self.proxy is not None:
            kwargs["proxy"] = self.proxy
        if self.proxy_auth is not None:
            kwargs["proxy_auth"] = self.proxy_auth

        if not self._global_over.is_set():
            # wait until the global lock is complete
            await self._global_over.wait()

        response: aiohttp.ClientResponse | None = None
        data: dict[str, Any] | str | None = None
        await lock.acquire()
        with MaybeUnlock(lock) as maybe_lock:
            for tries in range(5):
                if files:
                    for f in files:
                        f.reset(seek=tries)

                if form:
                    # NOTE: for `quote_fields`, see https://github.com/aio-libs/aiohttp/issues/4012
                    form_data = aiohttp.FormData(quote_fields=False)
                    for p in form:
                        # manually escape chars, just in case
                        name = re.sub(
                            r"[^\x21\x23-\x5b\x5d-\x7e]", lambda m: f"\\{m.group(0)}", p["name"]
                        )
                        form_data.add_field(
                            name=name, **{k: v for k, v in p.items() if k != "name"}
                        )
                    kwargs["data"] = form_data

                try:
                    async with self.__session.request(method, url, **kwargs) as response:
                        _log.debug(
                            "%s %s with %s has returned %s",
                            method,
                            url,
                            kwargs.get("data"),
                            response.status,
                        )

                        # even errors have text involved in them so this is safe to call
                        data = await json_or_text(response)

                        # check if we have rate limit header information
                        remaining = response.headers.get("X-Ratelimit-Remaining")
                        if remaining == "0" and response.status != 429:
                            # we've depleted our current bucket
                            delta = utils._parse_ratelimit_header(
                                response, use_clock=self.use_clock
                            )
                            _log.debug(
                                "A rate limit bucket has been exhausted (bucket: %s, retry: %s).",
                                bucket,
                                delta,
                            )
                            maybe_lock.defer()
                            self.loop.call_later(delta, lock.release)

                        # the request was successful so just return the text/json
                        if 300 > response.status >= 200:
                            _log.debug("%s %s has received %s", method, url, data)
                            return data

                        # we are being rate limited
                        if response.status == 429:
                            if not response.headers.get("Via") or isinstance(data, str):
                                # Banned by Cloudflare more than likely.
                                raise HTTPException(response, data)

                            fmt = 'We are being rate limited. Retrying in %.2f seconds. Handled under the bucket "%s"'

                            # sleep a bit
                            retry_after: float = data["retry_after"]
                            _log.warning(fmt, retry_after, bucket)

                            # check if it's a global rate limit
                            is_global = data.get("global", False)
                            if is_global:
                                _log.warning(
                                    "Global rate limit has been hit. Retrying in %.2f seconds.",
                                    retry_after,
                                )
                                self._global_over.clear()

                            await asyncio.sleep(retry_after)
                            _log.debug("Done sleeping for the rate limit. Retrying...")

                            # release the global lock now that the
                            # global rate limit has passed
                            if is_global:
                                self._global_over.set()
                                _log.debug("Global rate limit is now over.")

                            continue

                        # we've received a 500, 502, or 504, unconditional retry
                        if response.status in {500, 502, 504}:
                            await asyncio.sleep(1 + tries * 2)
                            continue

                        # the usual error cases
                        if response.status == 403:
                            raise Forbidden(response, data)
                        elif response.status == 404:
                            raise NotFound(response, data)
                        elif response.status >= 500:
                            raise DiscordServerError(response, data)
                        else:
                            raise HTTPException(response, data)

                # This is handling exceptions from the request
                except OSError as e:
                    # Connection reset by peer
                    if tries < 4 and e.errno == ECONNRESET:
                        await asyncio.sleep(1 + tries * 2)
                        continue
                    raise

            if response is not None:
                # We've run out of retries, raise.
                if response.status >= 500:
                    raise DiscordServerError(response, data)

                raise HTTPException(response, data)

            msg = "Unreachable code in HTTP handling"
            raise RuntimeError(msg)

    async def get_from_cdn(self, url: str) -> bytes:
        async with self.__session.get(url) as resp:
            if resp.status == 200:
                return await resp.read()
            elif resp.status == 404:
                raise NotFound(resp, "asset not found")
            elif resp.status == 403:
                raise Forbidden(resp, "cannot retrieve asset")
            else:
                raise HTTPException(resp, "failed to get asset")

    # state management

    async def close(self) -> None:
        if self.__session:
            await self.__session.close()

    # login management

    async def static_login(self, token: str) -> user.User:
        # Necessary to get aiohttp to stop complaining about session creation
        self.__session = aiohttp.ClientSession(
            connector=self.connector,
            ws_response_class=DiscordClientWebSocketResponse,
            headers={
                "User-Agent": self.user_agent,
            },
        )
        old_token = self.token
        self.token = token

        try:
            data: user.User = await self.request(Route("GET", "/users/@me"))
        except HTTPException as exc:
            self.token = old_token
            if exc.status == 401:
                msg = "Improper token has been passed."
                raise LoginFailure(msg) from exc
            raise

        return data

    def create_party(
        self,
        channel_id: Snowflake,
        max_age: int,
        max_uses: int,
        target_application_id: Snowflake,
        *,
        reason: str | None = None,
    ) -> Response[invite.Invite]:
        payload = {
            "max_age": max_age,
            "max_uses": max_uses,
            "target_application_id": target_application_id,
            "target_type": 2,
            "temporary": False,
            "validate": None,
        }
        return self.request(
            Route("POST", "/channels/{channel_id}/invites", channel_id=channel_id),
            json=payload,
            reason=reason,
        )

    # Group functionality

    def start_group(
        self, user_id: Snowflake, recipients: list[int]
    ) -> Response[channel.GroupDMChannel]:
        payload = {
            "recipients": recipients,
        }

        return self.request(
            Route("POST", "/users/{user_id}/channels", user_id=user_id), json=payload
        )

    def leave_group(self, channel_id: Snowflake) -> Response[None]:
        return self.request(Route("DELETE", "/channels/{channel_id}", channel_id=channel_id))

    # Message management

    def start_private_message(self, user_id: Snowflake) -> Response[channel.DMChannel]:
        payload = {
            "recipient_id": user_id,
        }

        return self.request(Route("POST", "/users/@me/channels"), json=payload)

    @overload
    def send_message(
        self,
        channel_id: Snowflake,
        /,
        *,
        tts: bool = False,
        embeds: list[embed.Embed] | None = None,
        files: Sequence[File] | None = None,
        nonce: str | int | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
        message_reference: message.MessageReference | None = None,
        stickers: Sequence[Snowflake] | None = None,
        components: Sequence[components.Component] | None = None,
        poll: poll.PollCreatePayload | None = None,
        shared_client_theme: message.SharedClientTheme | None = None,
        flags: int | None = None,
    ) -> Response[message.Message]: ...

    @overload
    def send_message(self: Never, channel_id: Never, /) -> Response[message.Message]: ...

    def send_message(
        self,
        channel_id: Snowflake,
        /,
        *,
        files: Sequence[File] | None = None,
        **fields: Any,
    ) -> Response[message.Message]:
        r = Route("POST", "/channels/{channel_id}/messages", channel_id=channel_id)

        fields = {k: v for k, v in fields.items() if v is not None}

        if files:
            multipart = to_multipart_with_attachments(fields, files)
            return self.request(r, form=multipart, files=files)
        return self.request(r, json=fields)

    def send_typing(self, channel_id: Snowflake) -> Response[None]:
        return self.request(Route("POST", "/channels/{channel_id}/typing", channel_id=channel_id))

    def send_multipart_helper(
        self,
        route: Route,
        *,
        files: Sequence[File],
        content: str | None = None,
        tts: bool = False,
        embed: embed.Embed | None = None,
        embeds: list[embed.Embed] | None = None,
        nonce: str | int | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
        message_reference: message.MessageReference | None = None,
        stickers: Sequence[Snowflake] | None = None,
        components: Sequence[components.Component] | None = None,
        poll: poll.PollCreatePayload | None = None,
        flags: int | None = None,
    ) -> Response[message.Message]:
        payload: dict[str, Any] = {"tts": tts}
        if content:
            payload["content"] = content
        if embed:
            payload["embeds"] = [embed]
        if embeds:
            payload["embeds"] = embeds
        if nonce:
            payload["nonce"] = nonce
        if allowed_mentions:
            payload["allowed_mentions"] = allowed_mentions
        if message_reference:
            payload["message_reference"] = message_reference
        if components:
            payload["components"] = components
        if stickers:
            payload["sticker_ids"] = stickers
        if flags is not None:
            payload["flags"] = flags
        if poll:
            payload["poll"] = poll

        multipart = to_multipart_with_attachments(payload, files)

        return self.request(route, form=multipart, files=files)

    @utils.noop_deprecated("Use .send_message() instead.")
    def send_files(
        self,
        channel_id: Snowflake,
        *,
        files: Sequence[File],
        content: str | None = None,
        tts: bool = False,
        embed: embed.Embed | None = None,
        embeds: list[embed.Embed] | None = None,
        nonce: str | int | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
        message_reference: message.MessageReference | None = None,
        stickers: Sequence[Snowflake] | None = None,
        components: Sequence[components.Component] | None = None,
        poll: poll.PollCreatePayload | None = None,
        flags: int | None = None,
    ) -> Response[message.Message]:
        r = Route("POST", "/channels/{channel_id}/messages", channel_id=channel_id)
        return self.send_multipart_helper(
            r,
            files=files,
            content=content,
            tts=tts,
            embed=embed,
            embeds=embeds,
            nonce=nonce,
            allowed_mentions=allowed_mentions,
            message_reference=message_reference,
            stickers=stickers,
            components=components,
            poll=poll,
            flags=flags,
        )

    def delete_message(
        self, channel_id: Snowflake, message_id: Snowflake, *, reason: str | None = None
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return self.request(r, reason=reason)

    def delete_messages(
        self, channel_id: Snowflake, message_ids: SnowflakeList, *, reason: str | None = None
    ) -> Response[None]:
        r = Route("POST", "/channels/{channel_id}/messages/bulk-delete", channel_id=channel_id)
        payload = {
            "messages": message_ids,
        }

        return self.request(r, json=payload, reason=reason)

    def edit_message(
        self,
        channel_id: Snowflake,
        message_id: Snowflake,
        *,
        files: Sequence[File] | None = None,
        **fields: Any,
    ) -> Response[message.Message]:
        r = Route(
            "PATCH",
            "/channels/{channel_id}/messages/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        if files:
            multipart = to_multipart_with_attachments(fields, files)
            return self.request(r, form=multipart, files=files)
        return self.request(r, json=fields)

    def add_reaction(
        self, channel_id: Snowflake, message_id: Snowflake, emoji: str
    ) -> Response[None]:
        r = Route(
            "PUT",
            "/channels/{channel_id}/messages/{message_id}/reactions/{reaction_emoji}/@me",
            channel_id=channel_id,
            message_id=message_id,
            reaction_emoji=emoji,
        )
        return self.request(r)

    def remove_reaction(
        self, channel_id: Snowflake, message_id: Snowflake, emoji: str, member_id: Snowflake
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}/reactions/{reaction_emoji}/{member_id}",
            channel_id=channel_id,
            message_id=message_id,
            member_id=member_id,
            reaction_emoji=emoji,
        )
        return self.request(r)

    def remove_own_reaction(
        self, channel_id: Snowflake, message_id: Snowflake, emoji: str
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}/reactions/{reaction_emoji}/@me",
            channel_id=channel_id,
            message_id=message_id,
            reaction_emoji=emoji,
        )
        return self.request(r)

    def get_reaction_users(
        self,
        channel_id: Snowflake,
        message_id: Snowflake,
        emoji: str,
        limit: int,
        after: Snowflake | None = None,
    ) -> Response[list[user.User]]:
        r = Route(
            "GET",
            "/channels/{channel_id}/messages/{message_id}/reactions/{reaction_emoji}",
            channel_id=channel_id,
            message_id=message_id,
            reaction_emoji=emoji,
        )

        params: dict[str, Any] = {
            "limit": limit,
        }
        if after:
            params["after"] = after
        return self.request(r, params=params)

    def clear_reactions(self, channel_id: Snowflake, message_id: Snowflake) -> Response[None]:
        r = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}/reactions",
            channel_id=channel_id,
            message_id=message_id,
        )

        return self.request(r)

    def clear_single_reaction(
        self, channel_id: Snowflake, message_id: Snowflake, emoji: str
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/channels/{channel_id}/messages/{message_id}/reactions/{reaction_emoji}",
            channel_id=channel_id,
            message_id=message_id,
            reaction_emoji=emoji,
        )
        return self.request(r)

    def get_message(
        self, channel_id: Snowflake, message_id: Snowflake
    ) -> Response[message.Message]:
        r = Route(
            "GET",
            "/channels/{channel_id}/messages/{message_id}",
            channel_id=channel_id,
            message_id=message_id,
        )
        return self.request(r)

    def get_channel(self, channel_id: Snowflake) -> Response[channel.Channel]:
        r = Route("GET", "/channels/{channel_id}", channel_id=channel_id)
        return self.request(r)

    def logs_from(
        self,
        channel_id: Snowflake,
        limit: int,
        before: Snowflake | None = None,
        after: Snowflake | None = None,
        around: Snowflake | None = None,
    ) -> Response[list[message.Message]]:
        params: dict[str, Any] = {
            "limit": limit,
        }

        if before is not None:
            params["before"] = before
        if after is not None:
            params["after"] = after
        if around is not None:
            params["around"] = around

        return self.request(
            Route("GET", "/channels/{channel_id}/messages", channel_id=channel_id), params=params
        )

    # Member management

    def edit_profile(self, payload: dict[str, Any]) -> Response[user.User]:
        return self.request(Route("PATCH", "/users/@me"), json=payload)

    def change_nickname(
        self,
        guild_id: Snowflake,
        user_id: Snowflake,
        nickname: str,
        *,
        reason: str | None = None,
    ) -> Response[member.Member]:
        r = Route(
            "PATCH", "/guilds/{guild_id}/members/{user_id}", guild_id=guild_id, user_id=user_id
        )
        payload = {
            "nick": nickname,
        }
        return self.request(r, json=payload, reason=reason)

    def edit_my_member(
        self,
        guild_id: Snowflake,
        *,
        reason: str | None = None,
        **fields: Any,
    ) -> Response[member.MemberWithUser]:
        r = Route("PATCH", "/guilds/{guild_id}/members/@me", guild_id=guild_id)
        return self.request(r, json=fields, reason=reason)

    def edit_member(
        self,
        guild_id: Snowflake,
        user_id: Snowflake,
        *,
        reason: str | None = None,
        **fields: Any,
    ) -> Response[member.MemberWithUser]:
        r = Route(
            "PATCH", "/guilds/{guild_id}/members/{user_id}", guild_id=guild_id, user_id=user_id
        )
        return self.request(r, json=fields, reason=reason)

    # Thread management

    def start_thread_with_message(
        self,
        channel_id: Snowflake,
        message_id: Snowflake,
        *,
        name: str,
        auto_archive_duration: threads.ThreadArchiveDurationLiteral,
        rate_limit_per_user: int | None = None,
        reason: str | None = None,
    ) -> Response[threads.Thread]:
        payload = {
            "name": name,
            "auto_archive_duration": auto_archive_duration,
        }

        if rate_limit_per_user is not None:
            payload["rate_limit_per_user"] = rate_limit_per_user

        route = Route(
            "POST",
            "/channels/{channel_id}/messages/{message_id}/threads",
            channel_id=channel_id,
            message_id=message_id,
        )
        return self.request(route, json=payload, reason=reason)

    def start_thread_without_message(
        self,
        channel_id: Snowflake,
        *,
        name: str,
        auto_archive_duration: threads.ThreadArchiveDurationLiteral,
        type: threads.ThreadType,
        invitable: bool = True,
        rate_limit_per_user: int | None = None,
        reason: str | None = None,
    ) -> Response[threads.Thread]:
        payload = {
            "name": name,
            "auto_archive_duration": auto_archive_duration,
            "type": type,
            "invitable": invitable,
        }

        if rate_limit_per_user is not None:
            payload["rate_limit_per_user"] = rate_limit_per_user

        route = Route("POST", "/channels/{channel_id}/threads", channel_id=channel_id)
        return self.request(route, json=payload, reason=reason)

    def join_thread(self, channel_id: Snowflake) -> Response[None]:
        return self.request(
            Route("PUT", "/channels/{channel_id}/thread-members/@me", channel_id=channel_id)
        )

    def add_user_to_thread(self, channel_id: Snowflake, user_id: Snowflake) -> Response[None]:
        return self.request(
            Route(
                "PUT",
                "/channels/{channel_id}/thread-members/{user_id}",
                channel_id=channel_id,
                user_id=user_id,
            )
        )

    def leave_thread(self, channel_id: Snowflake) -> Response[None]:
        return self.request(
            Route("DELETE", "/channels/{channel_id}/thread-members/@me", channel_id=channel_id)
        )

    def remove_user_from_thread(self, channel_id: Snowflake, user_id: Snowflake) -> Response[None]:
        route = Route(
            "DELETE",
            "/channels/{channel_id}/thread-members/{user_id}",
            channel_id=channel_id,
            user_id=user_id,
        )
        return self.request(route)

    def get_thread_member(
        self, channel_id: Snowflake, user_id: Snowflake
    ) -> Response[threads.ThreadMember]:
        route = Route(
            "GET",
            "/channels/{channel_id}/thread-members/{user_id}",
            channel_id=channel_id,
            user_id=user_id,
        )
        return self.request(route)

    def get_thread_members(self, channel_id: Snowflake) -> Response[list[threads.ThreadMember]]:
        route = Route("GET", "/channels/{channel_id}/thread-members", channel_id=channel_id)
        return self.request(route)

    def start_thread_in_forum_channel(
        self,
        channel_id: Snowflake,
        files: Sequence[File] | None = None,
        reason: str | None = None,
        **fields: Any,
    ) -> Response[threads.ForumThread]:
        valid_thread_keys = (
            "name",
            "auto_archive_duration",
            "rate_limit_per_user",
            "applied_tags",
            "type",
        )
        valid_message_keys = (
            "content",
            "embeds",
            "allowed_mentions",
            "components",
            "sticker_ids",
            "flags",
            "attachments",
        )
        payload = {k: v for k, v in fields.items() if k in valid_thread_keys}
        payload["message"] = {k: v for k, v in fields.items() if k in valid_message_keys}

        route = Route("POST", "/channels/{channel_id}/threads", channel_id=channel_id)
        query_params = {"use_nested_fields": 1}

        if files:
            # This cannot directly call `to_multipart_with_attachments`,
            # since attachment data needs to be added to the nested `message` object
            set_attachments(payload["message"], files)
            multipart = to_multipart(payload, files)

            return self.request(
                route, form=multipart, params=query_params, files=files, reason=reason
            )

        return self.request(route, json=payload, params=query_params, reason=reason)

    # Webhook management

    def create_webhook(
        self,
        channel_id: Snowflake,
        *,
        name: str,
        avatar: str | None = None,
        reason: str | None = None,
    ) -> Response[webhook.Webhook]:
        payload: dict[str, Any] = {
            "name": name,
        }
        if avatar is not None:
            payload["avatar"] = avatar

        r = Route("POST", "/channels/{channel_id}/webhooks", channel_id=channel_id)
        return self.request(r, json=payload, reason=reason)

    def channel_webhooks(self, channel_id: Snowflake) -> Response[list[webhook.Webhook]]:
        return self.request(Route("GET", "/channels/{channel_id}/webhooks", channel_id=channel_id))

    def guild_webhooks(self, guild_id: Snowflake) -> Response[list[webhook.Webhook]]:
        return self.request(Route("GET", "/guilds/{guild_id}/webhooks", guild_id=guild_id))

    def get_webhook(self, webhook_id: Snowflake) -> Response[webhook.Webhook]:
        return self.request(Route("GET", "/webhooks/{webhook_id}", webhook_id=webhook_id))

    def follow_webhook(
        self,
        channel_id: Snowflake,
        webhook_channel_id: Snowflake,
        reason: str | None = None,
    ) -> Response[None]:
        payload = {
            "webhook_channel_id": str(webhook_channel_id),
        }
        return self.request(
            Route("POST", "/channels/{channel_id}/followers", channel_id=channel_id),
            json=payload,
            reason=reason,
        )

    # Guild management

    def get_guilds(
        self,
        limit: int,
        before: Snowflake | None = None,
        after: Snowflake | None = None,
        with_counts: bool = True,
    ) -> Response[list[guild.Guild]]:
        params: dict[str, Any] = {
            "limit": limit,
            "with_counts": int(with_counts),
        }

        if before:
            params["before"] = before
        if after:
            params["after"] = after

        return self.request(Route("GET", "/users/@me/guilds"), params=params)

    def leave_guild(self, guild_id: Snowflake) -> Response[None]:
        return self.request(Route("DELETE", "/users/@me/guilds/{guild_id}", guild_id=guild_id))

    def get_guild(self, guild_id: Snowflake, *, with_counts: bool = True) -> Response[guild.Guild]:
        params = {"with_counts": int(with_counts)}
        return self.request(Route("GET", "/guilds/{guild_id}", guild_id=guild_id), params=params)

    def get_vanity_code(self, guild_id: Snowflake) -> Response[invite.VanityInvite]:
        return self.request(Route("GET", "/guilds/{guild_id}/vanity-url", guild_id=guild_id))

    def get_all_guild_channels(self, guild_id: Snowflake) -> Response[list[guild.GuildChannel]]:
        return self.request(Route("GET", "/guilds/{guild_id}/channels", guild_id=guild_id))

    def get_members(
        self, guild_id: Snowflake, limit: int, after: Snowflake | None
    ) -> Response[list[member.MemberWithUser]]:
        params: dict[str, Any] = {
            "limit": limit,
        }
        if after:
            params["after"] = after

        r = Route("GET", "/guilds/{guild_id}/members", guild_id=guild_id)
        return self.request(r, params=params)

    def get_member(
        self, guild_id: Snowflake, member_id: Snowflake
    ) -> Response[member.MemberWithUser]:
        return self.request(
            Route(
                "GET",
                "/guilds/{guild_id}/members/{member_id}",
                guild_id=guild_id,
                member_id=member_id,
            )
        )

    def get_all_app_emojis(self, app_id: Snowflake) -> Response[emoji.ListAppEmoji]:
        return self.request(
            Route("GET", "/applications/{application_id}/emojis", application_id=app_id)
        )

    def get_app_emoji(self, app_id: Snowflake, emoji_id: Snowflake) -> Response[emoji.Emoji]:
        return self.request(
            Route(
                "GET",
                "/applications/{application_id}/emojis/{emoji_id}",
                application_id=app_id,
                emoji_id=emoji_id,
            )
        )

    def get_all_custom_emojis(self, guild_id: Snowflake) -> Response[list[emoji.Emoji]]:
        return self.request(Route("GET", "/guilds/{guild_id}/emojis", guild_id=guild_id))

    def get_custom_emoji(self, guild_id: Snowflake, emoji_id: Snowflake) -> Response[emoji.Emoji]:
        return self.request(
            Route(
                "GET", "/guilds/{guild_id}/emojis/{emoji_id}", guild_id=guild_id, emoji_id=emoji_id
            )
        )

    def create_app_emoji(
        self, app_id: Snowflake, *, name: str, image: str
    ) -> Response[emoji.Emoji]:
        payload: dict[str, Any] = {
            "name": name,
            "image": image,
        }

        r = Route("POST", "/applications/{application_id}/emojis", application_id=app_id)
        return self.request(r, json=payload)

    def edit_app_emoji(
        self, app_id: Snowflake, emoji_id: Snowflake, *, name: str
    ) -> Response[emoji.Emoji]:
        payload: dict[str, Any] = {
            "name": name,
        }

        r = Route(
            "PATCH",
            "/applications/{application_id}/emojis/{emoji_id}",
            application_id=app_id,
            emoji_id=emoji_id,
        )
        return self.request(r, json=payload)

    def delete_app_emoji(self, app_id: Snowflake, emoji_id: Snowflake) -> Response[None]:
        return self.request(
            Route(
                "DELETE",
                "/applications/{application_id}/emojis/{emoji_id}",
                application_id=app_id,
                emoji_id=emoji_id,
            )
        )

    # Role management

    def get_role(self, guild_id: Snowflake, role_id: Snowflake) -> Response[role.Role]:
        return self.request(
            Route("GET", "/guilds/{guild_id}/roles/{role_id}", guild_id=guild_id, role_id=role_id)
        )

    def get_roles(self, guild_id: Snowflake) -> Response[list[role.Role]]:
        return self.request(Route("GET", "/guilds/{guild_id}/roles", guild_id=guild_id))

    # SKUs/Entitlements

    def get_skus(self, application_id: Snowflake) -> Response[list[sku.SKU]]:
        return self.request(
            Route("GET", "/applications/{application_id}/skus", application_id=application_id)
        )

    def get_entitlements(
        self,
        application_id: Snowflake,
        *,
        # if both are specified, `after` takes priority and `before` gets ignored
        before: Snowflake | None = None,
        after: Snowflake | None = None,
        limit: int = 100,
        user_id: Snowflake | None = None,
        guild_id: Snowflake | None = None,
        sku_ids: SnowflakeList | None = None,
        exclude_ended: bool = False,
        exclude_deleted: bool = False,
    ) -> Response[list[entitlement.Entitlement]]:
        params: dict[str, Any] = {
            "limit": limit,
            "exclude_ended": int(exclude_ended),
            "exclude_deleted": int(exclude_deleted),
        }
        if before is not None:
            params["before"] = before
        if after is not None:
            params["after"] = after
        if user_id is not None:
            params["user_id"] = user_id
        if guild_id is not None:
            params["guild_id"] = guild_id
        if sku_ids:
            params["sku_ids"] = ",".join(map(str, sku_ids))

        r = Route(
            "GET", "/applications/{application_id}/entitlements", application_id=application_id
        )
        return self.request(r, params=params)

    def get_entitlement(
        self, application_id: Snowflake, entitlement_id: Snowflake
    ) -> Response[entitlement.Entitlement]:
        return self.request(
            Route(
                "GET",
                "/applications/{application_id}/entitlements/{entitlement_id}",
                application_id=application_id,
                entitlement_id=entitlement_id,
            )
        )

    def get_subscriptions(
        self,
        sku_id: Snowflake,
        *,
        before: Snowflake | None = None,
        after: Snowflake | None = None,
        limit: int = 50,
        user_id: Snowflake | None = None,
    ) -> Response[list[subscription.Subscription]]:
        params: dict[str, Any] = {
            "limit": limit,
        }
        if before is not None:
            params["before"] = before
        if after is not None:
            params["after"] = after
        if user_id is not None:
            params["user_id"] = user_id

        return self.request(
            Route(
                "GET",
                "/skus/{sku_id}/subscriptions",
                sku_id=sku_id,
            ),
            params=params,
        )

    def get_subscription(
        self, sku_id: Snowflake, subscription_id: Snowflake
    ) -> Response[subscription.Subscription]:
        return self.request(
            Route(
                "GET",
                "/skus/{sku_id}/subscriptions/{subscription_id}",
                sku_id=sku_id,
                subscription_id=subscription_id,
            )
        )

    def create_test_entitlement(
        self,
        application_id: Snowflake,
        sku_id: Snowflake,
        owner_id: Snowflake,
        *,
        owner_type: Literal[1, 2],  # 1: guild, 2: user
    ) -> Response[entitlement.Entitlement]:
        payload: dict[str, Any] = {
            "sku_id": sku_id,
            "owner_id": owner_id,
            "owner_type": owner_type,
        }
        return self.request(
            Route(
                "POST", "/applications/{application_id}/entitlements", application_id=application_id
            ),
            json=payload,
        )

    def delete_test_entitlement(
        self,
        application_id: Snowflake,
        entitlement_id: Snowflake,
    ) -> Response[None]:
        return self.request(
            Route(
                "DELETE",
                "/applications/{application_id}/entitlements/{entitlement_id}",
                application_id=application_id,
                entitlement_id=entitlement_id,
            )
        )

    def consume_entitlement(
        self,
        application_id: Snowflake,
        entitlement_id: Snowflake,
    ) -> Response[None]:
        return self.request(
            Route(
                "POST",
                "/applications/{application_id}/entitlements/{entitlement_id}/consume",
                application_id=application_id,
                entitlement_id=entitlement_id,
            )
        )

    # Application commands (global)

    def get_global_commands(
        self,
        application_id: Snowflake,
        *,
        with_localizations: bool = True,
    ) -> Response[list[interactions.ApplicationCommand]]:
        params: dict[str, Any] = {}
        # the API currently interprets any non-empty value as truthy
        if with_localizations:
            params["with_localizations"] = int(with_localizations)

        return self.request(
            Route("GET", "/applications/{application_id}/commands", application_id=application_id),
            params=params,
        )

    def get_global_command(
        self, application_id: Snowflake, command_id: Snowflake
    ) -> Response[interactions.ApplicationCommand]:
        r = Route(
            "GET",
            "/applications/{application_id}/commands/{command_id}",
            application_id=application_id,
            command_id=command_id,
        )
        return self.request(r)

    def upsert_global_command(
        self, application_id: Snowflake, payload: interactions.EditApplicationCommand
    ) -> Response[interactions.ApplicationCommand]:
        r = Route("POST", "/applications/{application_id}/commands", application_id=application_id)
        return self.request(r, json=payload)

    def edit_global_command(
        self,
        application_id: Snowflake,
        command_id: Snowflake,
        payload: interactions.EditApplicationCommand,
    ) -> Response[interactions.ApplicationCommand]:
        r = Route(
            "PATCH",
            "/applications/{application_id}/commands/{command_id}",
            application_id=application_id,
            command_id=command_id,
        )
        return self.request(r, json=payload)

    def delete_global_command(
        self, application_id: Snowflake, command_id: Snowflake
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/applications/{application_id}/commands/{command_id}",
            application_id=application_id,
            command_id=command_id,
        )
        return self.request(r)

    def bulk_upsert_global_commands(
        self, application_id: Snowflake, payload: list[interactions.EditApplicationCommand]
    ) -> Response[list[interactions.ApplicationCommand]]:
        r = Route("PUT", "/applications/{application_id}/commands", application_id=application_id)
        return self.request(r, json=payload)

    # Application commands (guild)

    def get_guild_commands(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        *,
        with_localizations: bool = True,
    ) -> Response[list[interactions.ApplicationCommand]]:
        params: dict[str, Any] = {}
        # the API currently interprets any non-empty value as truthy
        if with_localizations:
            params["with_localizations"] = int(with_localizations)

        r = Route(
            "GET",
            "/applications/{application_id}/guilds/{guild_id}/commands",
            application_id=application_id,
            guild_id=guild_id,
        )
        return self.request(r, params=params)

    def get_guild_command(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        command_id: Snowflake,
    ) -> Response[interactions.ApplicationCommand]:
        r = Route(
            "GET",
            "/applications/{application_id}/guilds/{guild_id}/commands/{command_id}",
            application_id=application_id,
            guild_id=guild_id,
            command_id=command_id,
        )
        return self.request(r)

    def upsert_guild_command(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        payload: interactions.EditApplicationCommand,
    ) -> Response[interactions.ApplicationCommand]:
        r = Route(
            "POST",
            "/applications/{application_id}/guilds/{guild_id}/commands",
            application_id=application_id,
            guild_id=guild_id,
        )
        return self.request(r, json=payload)

    def edit_guild_command(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        command_id: Snowflake,
        payload: interactions.EditApplicationCommand,
    ) -> Response[interactions.ApplicationCommand]:
        r = Route(
            "PATCH",
            "/applications/{application_id}/guilds/{guild_id}/commands/{command_id}",
            application_id=application_id,
            guild_id=guild_id,
            command_id=command_id,
        )
        return self.request(r, json=payload)

    def delete_guild_command(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        command_id: Snowflake,
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/applications/{application_id}/guilds/{guild_id}/commands/{command_id}",
            application_id=application_id,
            guild_id=guild_id,
            command_id=command_id,
        )
        return self.request(r)

    def bulk_upsert_guild_commands(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        payload: list[interactions.EditApplicationCommand],
    ) -> Response[list[interactions.ApplicationCommand]]:
        r = Route(
            "PUT",
            "/applications/{application_id}/guilds/{guild_id}/commands",
            application_id=application_id,
            guild_id=guild_id,
        )
        return self.request(r, json=payload)

    # Interaction responses

    def _edit_webhook_helper(
        self,
        route: Route,
        file: File | None = None,
        content: str | None = None,
        embeds: list[embed.Embed] | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
        attachments: list[Attachment] | None = None,
    ) -> Response[message.Message]:
        # TODO: this does not work how it should (e.g. `embeds=[]` is ignored).
        #       This method (or rather its calling methods) is completely unused, and hence likely untested

        payload: dict[str, Any] = {}
        if content:
            payload["content"] = content
        if embeds:
            payload["embeds"] = embeds
        if allowed_mentions:
            payload["allowed_mentions"] = allowed_mentions
        if attachments:
            payload["attachments"] = attachments

        if file:
            multipart = to_multipart_with_attachments(payload, [file])
            return self.request(route, form=multipart, files=[file])
        return self.request(route, json=payload)

    def create_interaction_response(
        self,
        interaction_id: Snowflake,
        token: str,
        *,
        type: InteractionResponseType,
        data: interactions.InteractionResponseData | None = None,
    ) -> Response[None]:
        r = Route(
            "POST",
            "/interactions/{interaction_id}/{interaction_token}/callback",
            interaction_id=interaction_id,
            interaction_token=token,
        )
        payload: dict[str, Any] = {
            "type": type,
        }

        if data is not None:
            payload["data"] = data

        return self.request(r, json=payload)

    def get_original_interaction_response(
        self,
        application_id: Snowflake,
        token: str,
    ) -> Response[message.Message]:
        r = Route(
            "GET",
            "/webhooks/{application_id}/{interaction_token}/messages/@original",
            application_id=application_id,
            interaction_token=token,
        )
        return self.request(r)

    def edit_original_interaction_response(
        self,
        application_id: Snowflake,
        token: str,
        file: File | None = None,
        content: str | None = None,
        embeds: list[embed.Embed] | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
        attachments: list[Attachment] | None = None,
    ) -> Response[message.Message]:
        r = Route(
            "PATCH",
            "/webhooks/{application_id}/{interaction_token}/messages/@original",
            application_id=application_id,
            interaction_token=token,
        )
        return self._edit_webhook_helper(
            r,
            file=file,
            content=content,
            embeds=embeds,
            allowed_mentions=allowed_mentions,
            attachments=attachments,
        )

    def delete_original_interaction_response(
        self, application_id: Snowflake, token: str
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/webhooks/{application_id}/{interaction_token}/messages/@original",
            application_id=application_id,
            interaction_token=token,
        )
        return self.request(r)

    def create_followup_message(
        self,
        application_id: Snowflake,
        token: str,
        files: list[File] | None = None,
        content: str | None = None,
        tts: bool = False,
        embeds: list[embed.Embed] | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
    ) -> Response[message.Message]:
        r = Route(
            "POST",
            "/webhooks/{application_id}/{interaction_token}",
            application_id=application_id,
            interaction_token=token,
        )
        if files is None:
            files = []
        return self.send_multipart_helper(
            r,
            content=content,
            files=files,
            tts=tts,
            embeds=embeds,
            allowed_mentions=allowed_mentions,
        )

    def edit_followup_message(
        self,
        application_id: Snowflake,
        token: str,
        message_id: Snowflake,
        file: File | None = None,
        content: str | None = None,
        embeds: list[embed.Embed] | None = None,
        allowed_mentions: message.AllowedMentions | None = None,
        attachments: list[Attachment] | None = None,
    ) -> Response[message.Message]:
        r = Route(
            "PATCH",
            "/webhooks/{application_id}/{interaction_token}/messages/{message_id}",
            application_id=application_id,
            interaction_token=token,
            message_id=message_id,
        )
        return self._edit_webhook_helper(
            r,
            file=file,
            content=content,
            embeds=embeds,
            allowed_mentions=allowed_mentions,
            attachments=attachments,
        )

    def delete_followup_message(
        self, application_id: Snowflake, token: str, message_id: Snowflake
    ) -> Response[None]:
        r = Route(
            "DELETE",
            "/webhooks/{application_id}/{interaction_token}/messages/{message_id}",
            application_id=application_id,
            interaction_token=token,
            message_id=message_id,
        )
        return self.request(r)

    def get_guild_application_command_permissions(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
    ) -> Response[list[interactions.GuildApplicationCommandPermissions]]:
        r = Route(
            "GET",
            "/applications/{application_id}/guilds/{guild_id}/commands/permissions",
            application_id=application_id,
            guild_id=guild_id,
        )
        return self.request(r)

    def get_application_command_permissions(
        self,
        application_id: Snowflake,
        guild_id: Snowflake,
        command_id: Snowflake,
    ) -> Response[interactions.GuildApplicationCommandPermissions]:
        r = Route(
            "GET",
            "/applications/{application_id}/guilds/{guild_id}/commands/{command_id}/permissions",
            application_id=application_id,
            guild_id=guild_id,
            command_id=command_id,
        )
        return self.request(r)

    # Misc

    def application_info(self) -> Response[appinfo.AppInfo]:
        return self.request(Route("GET", "/oauth2/applications/@me"))

    def edit_application_info(self, **fields: Any) -> Response[appinfo.AppInfo]:
        return self.request(Route("PATCH", "/applications/@me"), json=fields)

    async def get_gateway(self, params: GatewayParams | None = None) -> str:
        try:
            data: gateway.Gateway = await self.request(Route("GET", "/gateway"))
        except HTTPException as exc:
            raise GatewayNotFound from exc

        return self._format_gateway_url(data["url"], params=params)

    async def get_bot_gateway(
        self, params: GatewayParams | None = None
    ) -> tuple[int, str, gateway.SessionStartLimit]:
        try:
            data: gateway.GatewayBot = await self.request(Route("GET", "/gateway/bot"))
        except HTTPException as exc:
            raise GatewayNotFound from exc

        return (
            data["shards"],
            self._format_gateway_url(data["url"], params=params),
            data["session_start_limit"],
        )

    @staticmethod
    def _format_gateway_url(url: str, *, params: GatewayParams | None) -> str:
        params = params or GatewayParams()

        _url = yarl.URL(url)
        query = _url.query.copy()
        query["v"] = str(_API_VERSION)
        query["encoding"] = params.encoding
        if params.compress:
            query["compress"] = params.compress
        else:
            query.popall("compress", None)

        return str(_url.with_query(query))

    def get_user(self, user_id: Snowflake) -> Response[user.User]:
        return self.request(Route("GET", "/users/{user_id}", user_id=user_id))
