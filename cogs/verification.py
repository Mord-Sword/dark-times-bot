"""Verification cog — manual Torn linking, no Torn API.

Flow:
  1. A member runs ``/link <torn_name>`` to state their Torn name.
  2. The bot records the claim and posts it in the verification channel
     with Approve / Deny buttons for leadership.
  3. A leader approves (button or ``/verify``) and the bot gives the
     member the Verified role AND sets their server nickname to their
     Torn name. Deny removes the claim.
  4. ``/whois`` looks a link up; ``/unlink`` (leader only) removes one
     and restores the member's previous nickname.
  5. Nickname changes need the bot to have the Manage Nicknames
     permission and a role above the member's highest role. Discord
     never lets a bot change the server owner's nickname.

One Discord user = one Torn name, and one Torn name = one Discord user.
"""

import discord
from discord import app_commands
from discord.ext import commands

import config
import db
from utils import get_role, is_staff, resolve_channel


async def _apply_nickname(member: discord.Member, torn_name: str):
    """Set a member's server nickname to their Torn name.

    Returns (prev_nick, note): the nickname they had before (None when
    they used their Discord username), and a short note for the reply
    ('' when the change worked).
    """
    prev_nick = member.nick
    try:
        await member.edit(nick=torn_name, reason="Torn verification approved")
        return prev_nick, ""
    except discord.Forbidden:
        return prev_nick, (
            "\n⚠️ I couldn't change their nickname — I need the "
            "'Manage Nicknames' permission and a role above theirs. "
            "(Discord also never lets a bot rename the server owner.)"
        )
    except discord.HTTPException:
        return prev_nick, "\n⚠️ I couldn't change their nickname (Discord error)."


class LinkReviewView(discord.ui.View):
    """Persistent Approve / Deny buttons on a verification post.

    The view is static (fixed custom_ids) and re-registered on startup,
    so the buttons keep working after a restart. The claim is found from
    the message the buttons sit on.
    """

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def _get_claim(self, interaction):
        return db.get_link_by_message(self.bot.db, str(interaction.message.id))

    async def _staff_check(self, interaction) -> bool:
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "Only a Leader or Officer can review verification requests.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.green,
                       custom_id="link:approve", emoji="✅")
    async def approve(self, interaction: discord.Interaction,
                      button: discord.ui.Button):
        if not await self._staff_check(interaction):
            return
        claim = await self._get_claim(interaction)
        if claim is None:
            await interaction.response.send_message(
                "This verification request is no longer in the system.",
                ephemeral=True,
            )
            return
        if claim["status"] == "verified":
            await interaction.response.send_message(
                "This one was already approved.", ephemeral=True,
            )
            return

        guild = interaction.guild
        member = await guild.fetch_member(int(claim["discord_id"]))
        db.verify_link(self.bot.db, claim["discord_id"], interaction.user.id)

        role = get_role(guild, config.VERIFIED_ROLE_NAME)
        role_note = ""
        if role is not None:
            try:
                await member.add_roles(role, reason="Torn verification approved")
            except discord.Forbidden:
                role_note = (
                    f"\n⚠️ I couldn't assign the {config.VERIFIED_ROLE_NAME} role — "
                    f"check my permissions."
                )
        else:
            role_note = (
                f"\n⚠️ No role named '{config.VERIFIED_ROLE_NAME}' exists yet — "
                f"create it and I can assign it automatically next time."
            )

        prev_nick, nick_note = await _apply_nickname(member, claim["torn_name"])
        db.set_link_prev_nick(self.bot.db, claim["discord_id"], prev_nick)

        embed = interaction.message.embeds[0]
        embed.title = f"✅ Verified — {claim['torn_name']}"
        embed.colour = discord.Colour.green()
        embed.description = (
            f"<@{claim['discord_id']}> is now verified as **{claim['torn_name']}**.\n"
            f"Approved by {interaction.user.mention}.{role_note}{nick_note}"
        )
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)
        await interaction.followup.send(
            f"{member.mention} is now verified as **{claim['torn_name']}**.",
            ephemeral=True,
        )

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.red,
                       custom_id="link:deny", emoji="❌")
    async def deny(self, interaction: discord.Interaction,
                   button: discord.ui.Button):
        if not await self._staff_check(interaction):
            return
        claim = await self._get_claim(interaction)
        if claim is None:
            await interaction.response.send_message(
                "This verification request is no longer in the system.",
                ephemeral=True,
            )
            return
        if claim["status"] == "verified":
            await interaction.response.send_message(
                "This one was already approved — use /unlink to remove it.",
                ephemeral=True,
            )
            return

        db.delete_link(self.bot.db, claim["discord_id"])
        embed = interaction.message.embeds[0]
        embed.title = f"❌ Denied — {claim['torn_name']}"
        embed.colour = discord.Colour.red()
        embed.description = (
            f"Verification for <@{claim['discord_id']}> "
            f"(**{claim['torn_name']}**) was denied by {interaction.user.mention}."
        )
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)


class Verification(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="link", description="Link your Torn name to your Discord account")
    @app_commands.describe(torn_name="Your Torn player name, exactly as it appears in Torn")
    async def link(self, interaction: discord.Interaction, torn_name: str):
        torn_name = torn_name.strip()
        if not torn_name:
            await interaction.response.send_message(
                "Give me your Torn name, e.g. `/link Mugg1e`.", ephemeral=True,
            )
            return

        existing = db.get_link(self.bot.db, interaction.user.id)
        if existing is not None:
            if existing["status"] == "verified":
                await interaction.response.send_message(
                    f"You're already verified as **{existing['torn_name']}**. "
                    f"If that's wrong, ask a Leader to /unlink you first.",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"You already have a pending request for "
                    f"**{existing['torn_name']}**. A Leader will review it.",
                    ephemeral=True,
                )
            return

        taken = db.get_link_by_torn_name(self.bot.db, torn_name)
        if taken is not None:
            await interaction.response.send_message(
                f"The Torn name **{torn_name}** is already linked to another "
                f"Discord account. If that's you, contact a Leader.",
                ephemeral=True,
            )
            return

        # Record the claim first (message_id filled in after posting).
        db.create_link(self.bot.db, interaction.user.id, torn_name)

        channel, note = resolve_channel(
            interaction.guild, config.VERIFICATION_CHANNEL_NAME,
            interaction.channel,
        )
        embed = discord.Embed(
            title=f"🔗 Verification request — {torn_name}",
            description=(
                f"{interaction.user.mention} says they are **{torn_name}** in Torn.\n"
                f"A Leader or Officer can Approve or Deny below.\n\n"
                f"*No API keys involved — this is a manual check.*"
            ),
            colour=discord.Colour.gold(),
        )
        embed.add_field(name="Discord user", value=interaction.user.mention)
        embed.add_field(name="Torn name", value=torn_name)
        msg = await channel.send(embed=embed, view=LinkReviewView(self.bot))
        db.set_link_message(self.bot.db, interaction.user.id, msg.id)

        await interaction.response.send_message(
            f"Got it — I've posted your claim for **{torn_name}** in "
            f"{channel.mention} for a Leader to confirm."
            + (f"\n{note}" if note else ""),
            ephemeral=True,
        )

    @app_commands.command(name="verify", description="Approve a member's pending Torn link (Leader/Officer)")
    @app_commands.describe(member="The member whose link to approve")
    async def verify(self, interaction: discord.Interaction, member: discord.Member):
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "Only a Leader or Officer can verify members.", ephemeral=True,
            )
            return
        claim = db.get_link(self.bot.db, member.id)
        if claim is None:
            await interaction.response.send_message(
                f"{member.mention} hasn't run /link yet.", ephemeral=True,
            )
            return
        if claim["status"] == "verified":
            await interaction.response.send_message(
                f"{member.mention} is already verified as **{claim['torn_name']}**.",
                ephemeral=True,
            )
            return

        db.verify_link(self.bot.db, member.id, interaction.user.id)
        role = get_role(interaction.guild, config.VERIFIED_ROLE_NAME)
        role_note = ""
        if role is not None:
            try:
                await member.add_roles(role, reason="Torn verification approved")
            except discord.Forbidden:
                role_note = " (but I couldn't assign the Verified role — check my permissions)"
        else:
            role_note = f" (no role named '{config.VERIFIED_ROLE_NAME}' exists yet)"
        prev_nick, nick_note = await _apply_nickname(member, claim["torn_name"])
        db.set_link_prev_nick(self.bot.db, member.id, prev_nick)
        await interaction.response.send_message(
            f"✅ {member.mention} is now verified as **{claim['torn_name']}**.{role_note}{nick_note}"
        )

    @app_commands.command(name="unlink", description="Remove a member's Torn link and Verified role (Leader/Officer)")
    @app_commands.describe(member="The member to unlink")
    async def unlink(self, interaction: discord.Interaction, member: discord.Member):
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "Only a Leader or Officer can unlink members.", ephemeral=True,
            )
            return
        claim = db.get_link(self.bot.db, member.id)
        if claim is None:
            await interaction.response.send_message(
                f"{member.mention} has no Torn link to remove.", ephemeral=True,
            )
            return
        # Capture their pre-verification nickname before the row is gone.
        try:
            prev_nick = claim["prev_nick"]
        except (IndexError, KeyError):
            prev_nick = None
        db.delete_link(self.bot.db, member.id)
        role = get_role(interaction.guild, config.VERIFIED_ROLE_NAME)
        if role is not None and role in member.roles:
            try:
                await member.remove_roles(role, reason="Torn link removed")
            except discord.Forbidden:
                pass
        # Restore their previous nickname (None = back to their username).
        try:
            await member.edit(nick=prev_nick, reason="Torn link removed")
        except (discord.Forbidden, discord.HTTPException):
            pass
        await interaction.response.send_message(
            f"Removed the Torn link for {member.mention} "
            f"(was **{claim['torn_name']}**)."
        )

    @app_commands.command(name="whois", description="Look up the Torn name linked to a member")
    @app_commands.describe(member="The member to look up")
    async def whois(self, interaction: discord.Interaction, member: discord.Member):
        claim = db.get_link(self.bot.db, member.id)
        if claim is None:
            await interaction.response.send_message(
                f"{member.mention} has no Torn name linked. They can run /link.",
                ephemeral=True,
            )
            return
        status = "✅ verified" if claim["status"] == "verified" else "⏳ pending review"
        await interaction.response.send_message(
            f"{member.mention} is linked to **{claim['torn_name']}** ({status}).",
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(Verification(bot))
