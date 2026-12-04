"""Shared helpers for the These Are Dark Times Discord bot."""

import discord

import config


def is_staff(member: discord.Member) -> bool:
    """True if the member is a Leader/Officer or has manage-server rights.

    Roles are matched by name so no role IDs need to be configured.
    """
    if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return True
    names = {role.name for role in member.roles}
    return config.LEADER_ROLE_NAME in names or config.OFFICER_ROLE_NAME in names


def get_role(guild: discord.Guild, name: str):
    return discord.utils.get(guild.roles, name=name)


def get_text_channel(guild: discord.Guild, name: str):
    return discord.utils.get(guild.text_channels, name=name)


def resolve_channel(guild: discord.Guild, configured_name: str,
                    fallback: discord.abc.Messageable):
    """Find a channel by its configured name, or fall back to where the
    command was run (with a note, so a missing channel is obvious)."""
    channel = get_text_channel(guild, configured_name)
    if channel is not None:
        return channel, None
    note = (
        f"Couldn't find a channel named #{configured_name}, so I posted here "
        f"instead. Create that channel or change the name in the bot config."
    )
    return fallback, note


def mention_role(guild: discord.Guild, name: str) -> str:
    role = get_role(guild, name)
    return role.mention if role else f"@{name}"


def fmt_money(amount: int) -> str:
    return f"${amount:,}"
