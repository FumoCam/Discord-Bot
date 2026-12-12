import os
from traceback import format_exc
from typing import Optional, Union

import discord
from discord.ext import commands  # type: ignore

from utils import BotClass, do_log, log_error

EMBED_DESCRIPTION_LIMIT = 4096
EMBED_FIELD_LIMIT = 1024

# TODO: AI-generated, probably overkill stuff in here


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


class MentionAlert(commands.Cog):
    """
    Watches every server the bot is in and, when the configured user is pinged (an explicit
    @mention, or a reply with ping turned on), posts an alert to a webhook.
    """

    def __init__(self, bot: BotClass):
        self.bot = bot
        self.disabled = True
        self.webhook: Optional[discord.Webhook] = None

        self.user_id = int(
            self.bot.CFG.get(
                "mention_alert_user_id", self.bot.CFG.get("discord_bot_owner_id", 0)
            )
        )
        # Server the webhook should post into; only used to sanity-check the webhook at startup
        alert_guild_id = self.bot.CFG.get("mention_alert_guild_id")
        self.alert_guild_id = int(alert_guild_id) if alert_guild_id else None
        # Role (in the alert server) to ping with each alert; unset/0 means no ping
        ping_role_id = self.bot.CFG.get("mention_alert_ping_role_id")
        self.ping_role_id = int(ping_role_id) if ping_role_id else None

        webhook_url = os.getenv("MENTION_ALERT_WEBHOOK_URL", "").strip()
        if not webhook_url:
            print(
                "[MENTION_ALERT_WEBHOOK_URL not set in .env, disabling mention alert subroutine]"
            )
            return
        if not self.user_id:
            print(
                "[No 'mention_alert_user_id' or 'discord_bot_owner_id' in config, disabling mention alert "
                "subroutine]"
            )
            return

        try:
            self.webhook = discord.Webhook.from_url(webhook_url, client=self.bot.client)
        except ValueError:
            print(
                "[MENTION_ALERT_WEBHOOK_URL is not a valid webhook URL, disabling mention alert subroutine]"
            )
            return
        self.disabled = False

    async def cog_load(self):
        if self.disabled or self.webhook is None:
            return
        # Check the webhook still exists and points at the server we expect. Uses the webhook's own
        # token, so the bot does not need to be in (or have permissions on) the alert server.
        try:
            fetched = await self.webhook.fetch(prefer_auth=False)
        except discord.NotFound:
            log_error(
                "[Mention Alert] Webhook not found (deleted or wrong URL), disabling mention alerts\n"
            )
            self.disabled = True
            return
        except Exception:
            log_error(
                "[Mention Alert] Could not verify webhook, will still try to use it\n"
                + format_exc()
            )
            return

        if self.alert_guild_id is not None and fetched.guild_id != self.alert_guild_id:
            do_log(
                f"[Mention Alert] WARNING: webhook belongs to server {fetched.guild_id}, "
                f"expected {self.alert_guild_id} ('mention_alert_guild_id')"
            )
        do_log(
            f"[Mention Alert] Watching for pings to user {self.user_id}, "
            f"alerts go to webhook '{fetched.name}' in server {fetched.guild_id}, "
            + (
                f"pinging role {self.ping_role_id}"
                if self.ping_role_id is not None
                else "no role ping ('mention_alert_ping_role_id' not set)"
            )
        )

    def get_ping_kind(self, message: discord.Message) -> Optional[str]:
        """
        Returns why this message pinged the watched user, or None if it did not.
        """
        if self.user_id in message.raw_mentions:
            return "Mentioned"
        # Discord only puts the replied-to author in `mentions` when the reply has ping turned on
        if message.reference is not None and any(
            user.id == self.user_id for user in message.mentions
        ):
            return "Replied to (with ping)"
        return None

    @staticmethod
    def get_channel_label(
        channel: Union[
            discord.abc.GuildChannel, discord.Thread, discord.abc.Messageable
        ],
    ) -> str:
        name = getattr(channel, "name", None) or "unknown-channel"
        if isinstance(channel, discord.Thread) and channel.parent is not None:
            return f"#{channel.parent.name} > {name}"
        return f"#{name}"

    def build_embed(self, message: discord.Message, ping_kind: str) -> discord.Embed:
        guild_name = (
            message.guild.name if message.guild is not None else "Unknown server"
        )
        content = message.clean_content.strip() or "*(no text)*"

        embed = discord.Embed(
            title=f"{ping_kind} in {guild_name}",
            url=message.jump_url,
            description=truncate(content, EMBED_DESCRIPTION_LIMIT),
            color=discord.Color.orange(),
            timestamp=message.created_at,
        )
        embed.set_author(
            name=f"{message.author.display_name} (@{message.author.name})",
            icon_url=message.author.display_avatar.url,
        )
        embed.add_field(
            name="Channel", value=self.get_channel_label(message.channel), inline=True
        )
        embed.add_field(
            name="Link", value=f"[Jump to message]({message.jump_url})", inline=True
        )

        if message.reference is not None:
            replied = message.reference.resolved
            if isinstance(replied, discord.Message):
                replied_text = replied.clean_content.strip() or "*(no text)*"
                embed.add_field(
                    name=f"Replying to {replied.author.display_name}",
                    value=truncate(replied_text, EMBED_FIELD_LIMIT),
                    inline=False,
                )
            elif isinstance(replied, discord.DeletedReferencedMessage):
                embed.add_field(
                    name="Replying to", value="*(deleted message)*", inline=False
                )

        if message.attachments:
            attachment_lines = "\n".join(
                f"[{attachment.filename}]({attachment.url})"
                for attachment in message.attachments
            )
            embed.add_field(
                name="Attachments",
                value=truncate(attachment_lines, EMBED_FIELD_LIMIT),
                inline=False,
            )
        return embed

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if self.disabled or self.webhook is None:
            return
        if message.guild is None:
            return  # DMs
        if message.author.bot or message.author.id == self.user_id:
            return  # Bots, webhooks (including our own alerts), and the user pinging themselves

        ping_kind = self.get_ping_kind(message)
        if ping_kind is None:
            return

        # Only ever allow the configured role to be pinged, never anything from the message itself
        if self.ping_role_id is not None:
            content: str = f"<@&{self.ping_role_id}>"
            allowed_mentions = discord.AllowedMentions(
                everyone=False,
                users=False,
                roles=[discord.Object(id=self.ping_role_id)],
            )
        else:
            content = discord.utils.MISSING  # omit the field entirely
            allowed_mentions = discord.AllowedMentions.none()

        try:
            await self.webhook.send(
                content=content,
                embed=self.build_embed(message, ping_kind),
                allowed_mentions=allowed_mentions,
            )
        except Exception:
            log_error("[Mention Alert] Failed to send alert\n" + format_exc())
