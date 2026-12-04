"""Giveaways cog — Discord-only giveaways, no Torn API.

  /giveaway start <prize> <duration_minutes> [max_winners]
      (Leader/Officer) Posts an embed with an Enter button. When the
      timer ends, the bot draws random winners and announces them.
  /giveaway list — recent giveaways and their winners.
  /giveaway cancel <id> — (Leader/Officer) cancels a running giveaway.

The bot only picks the winner. The prize itself is handed over in-game
by the leader — the bot never moves Torn items or money.
"""

import asyncio
import json
import logging
import random
import time

import discord
from discord import app_commands
from discord.ext import commands

import config
import db
from utils import fmt_money, is_staff, resolve_channel

log = logging.getLogger(__name__)


class GiveawayEnterView(discord.ui.View):
    """Persistent Enter button on a giveaway post.

    Static custom_id, re-registered on startup. The giveaway is found
    from the message the button sits on.
    """

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(label="Enter", style=discord.ButtonStyle.primary,
                       custom_id="giveaway:enter", emoji="🎉")
    async def enter(self, interaction: discord.Interaction,
                    button: discord.ui.Button):
        giveaway = db.get_giveaway_by_message(self.bot.db, str(interaction.message.id))
        if giveaway is None or giveaway["status"] != "running":
            await interaction.response.send_message(
                "This giveaway has ended.", ephemeral=True,
            )
            return
        added = db.add_entry(self.bot.db, giveaway["id"], interaction.user.id)
        if not added:
            await interaction.response.send_message(
                "You're already entered — one entry per person, and you're in. 🎉",
                ephemeral=True,
            )
            return
        count = db.count_entries(self.bot.db, giveaway["id"])
        await interaction.response.send_message(
            f"You're in! Good luck. ({count} entered so far)", ephemeral=True,
        )
        # Keep the live entry count on the post (best effort).
        try:
            embed = interaction.message.embeds[0]
            embed.set_footer(text=f"🎉 {count} entered · Ends <t:{giveaway['ends_at']}:R>")
            await interaction.message.edit(embed=embed, view=self)
        except discord.HTTPException:
            pass


def giveaway_embed(giveaway, entrant_count: int) -> discord.Embed:
    ends = giveaway["ends_at"]
    embed = discord.Embed(
        title=f"🎉 Giveaway: {giveaway['prize']}",
        description=(
            f"Click **Enter** below to join — one entry per person.\n"
            f"Winner{'s' if giveaway['max_winners'] > 1 else ''} drawn when the timer ends.\n\n"
            f"🏆 Prize: **{giveaway['prize']}**\n"
            f"⏰ Ends: <t:{ends}:F> (<t:{ends}:R>)"
        ),
        colour=discord.Colour.blurple(),
    )
    embed.set_footer(text=f"🎉 {entrant_count} entered · Ends <t:{ends}:R>")
    return embed


class Giveaways(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._timers = {}  # giveaway_id -> asyncio.Task

    # -- lifecycle ---------------------------------------------------------
    async def restore_giveaways(self):
        """Re-arm timers for giveaways that were running when the bot
        stopped. Called on startup."""
        for row in db.get_running_giveaways(self.bot.db):
            self._arm_timer(row["id"], row["ends_at"])

    def _arm_timer(self, giveaway_id: int, ends_at: int):
        delay = max(0, ends_at - int(time.time()))
        self._timers[giveaway_id] = asyncio.create_task(
            self._end_after(giveaway_id, delay)
        )

    async def _end_after(self, giveaway_id: int, delay: int):
        try:
            await asyncio.sleep(delay)
            await self.end_giveaway(giveaway_id)
        except asyncio.CancelledError:
            pass

    async def end_giveaway(self, giveaway_id: int):
        giveaway = db.get_giveaway(self.bot.db, giveaway_id)
        if giveaway is None or giveaway["status"] != "running":
            return
        entries = db.get_entries(self.bot.db, giveaway_id)
        entrant_ids = [row["discord_id"] for row in entries]
        winners = random.sample(entrant_ids, min(giveaway["max_winners"], len(entrant_ids)))

        db.finish_giveaway(self.bot.db, giveaway_id, "ended", winners)
        self._timers.pop(giveaway_id, None)

        guild = self.bot.get_guild(config.GUILD_ID) if config.GUILD_ID else None
        channel = None
        if guild is not None:
            channel = guild.get_channel(int(giveaway["channel_id"]))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(giveaway["channel_id"]))
            except Exception:
                log.exception("Could not fetch channel for giveaway %s", giveaway_id)
                channel = None
        if channel is None:
            return

        if winners:
            winner_mentions = ", ".join(f"<@{w}>" for w in winners)
            text = (
                f"🎉 **Giveaway over!** The prize was **{giveaway['prize']}**.\n"
                f"🏆 Winner{'s' if len(winners) > 1 else ''}: {winner_mentions}\n"
                f"({len(entrant_ids)} people entered)\n\n"
                f"The leader will hand the prize over in-game — "
                f"the bot doesn't move items itself."
            )
        else:
            text = (
                f"🎉 Giveaway over — **{giveaway['prize']}** had no entrants, "
                f"so there's no winner this time."
            )

        # Update the original post, then announce.
        try:
            msg = await channel.fetch_message(int(giveaway["message_id"]))
            embed = msg.embeds[0] if msg.embeds else giveaway_embed(giveaway, len(entrant_ids))
            embed.title = f"🎉 Giveaway ended: {giveaway['prize']}"
            embed.colour = discord.Colour.green() if winners else discord.Colour.greyple()
            view = GiveawayEnterView(self.bot)
            for child in view.children:
                child.disabled = True
            await msg.edit(embed=embed, view=view)
        except Exception:
            log.exception("Could not update giveaway message %s", giveaway["message_id"])
        try:
            await channel.send(text)
        except Exception:
            log.exception("Could not announce giveaway %s winner", giveaway_id)

    # -- commands ----------------------------------------------------------
    giveaway = app_commands.Group(name="giveaway", description="Faction giveaways")

    @giveaway.command(name="start", description="Start a giveaway (Leader/Officer)")
    @app_commands.describe(
        prize="What the winner gets (e.g. Erotic DVD)",
        duration_minutes="How long entries stay open, in minutes",
        max_winners="How many winners to draw (default 1)",
    )
    async def start(self, interaction: discord.Interaction, prize: str,
                    duration_minutes: int, max_winners: int = 1):
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "Only a Leader or Officer can start giveaways.", ephemeral=True,
            )
            return
        if duration_minutes < 1 or duration_minutes > 60 * 24 * 7:
            await interaction.response.send_message(
                "Duration must be between 1 minute and 7 days.", ephemeral=True,
            )
            return
        if max_winners < 1 or max_winners > 10:
            await interaction.response.send_message(
                "Winners must be between 1 and 10.", ephemeral=True,
            )
            return

        ends_at = int(time.time()) + duration_minutes * 60
        giveaway_id = db.create_giveaway(
            self.bot.db, prize, ends_at, max_winners,
            interaction.channel_id, interaction.user.id,
        )
        channel, note = resolve_channel(
            interaction.guild, config.GIVEAWAYS_CHANNEL_NAME, interaction.channel,
        )
        # Re-record the real channel if we fell back.
        self.bot.db.execute(
            "UPDATE giveaways SET channel_id = ? WHERE id = ?",
            (str(channel.id), giveaway_id),
        )
        self.bot.db.commit()

        giveaway = db.get_giveaway(self.bot.db, giveaway_id)
        msg = await channel.send(
            embed=giveaway_embed(giveaway, 0), view=GiveawayEnterView(self.bot),
        )
        db.set_giveaway_message(self.bot.db, giveaway_id, msg.id)
        self._arm_timer(giveaway_id, ends_at)

        await interaction.response.send_message(
            f"Giveaway **#{giveaway_id}** started in {channel.mention} — "
            f"**{prize}**, running for {duration_minutes} minutes, "
            f"{max_winners} winner{'s' if max_winners > 1 else ''}."
            + (f"\n{note}" if note else ""),
            ephemeral=True,
        )

    @giveaway.command(name="list", description="Show recent giveaways and their winners")
    async def list_giveaways(self, interaction: discord.Interaction):
        running = db.get_running_giveaways(self.bot.db)
        recent = db.get_recent_giveaways(self.bot.db, limit=10)
        lines = []
        for g in running:
            lines.append(
                f"🟢 **#{g['id']}** — {g['prize']} — "
                f"ends <t:{g['ends_at']}:R> "
                f"({db.count_entries(self.bot.db, g['id'])} entered)"
            )
        for g in recent:
            winners = json.loads(g["winner_ids"])
            if g["status"] == "cancelled":
                result = "cancelled"
            elif winners:
                result = "won by " + ", ".join(f"<@{w}>" for w in winners)
            else:
                result = "no entrants"
            lines.append(f"⚪ **#{g['id']}** — {g['prize']} — {result}")
        text = "\n".join(lines) if lines else "No giveaways yet."
        await interaction.response.send_message(text, ephemeral=True)

    @giveaway.command(name="cancel", description="Cancel a running giveaway (Leader/Officer)")
    @app_commands.describe(giveaway_id="The giveaway number from /giveaway list")
    async def cancel(self, interaction: discord.Interaction, giveaway_id: int):
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "Only a Leader or Officer can cancel giveaways.", ephemeral=True,
            )
            return
        giveaway = db.get_giveaway(self.bot.db, giveaway_id)
        if giveaway is None or giveaway["status"] != "running":
            await interaction.response.send_message(
                f"Giveaway #{giveaway_id} isn't running.", ephemeral=True,
            )
            return
        task = self._timers.pop(giveaway_id, None)
        if task is not None:
            task.cancel()
        db.finish_giveaway(self.bot.db, giveaway_id, "cancelled", [])
        channel = interaction.guild.get_channel(int(giveaway["channel_id"]))
        if channel is not None and giveaway["message_id"]:
            try:
                msg = await channel.fetch_message(int(giveaway["message_id"]))
                embed = msg.embeds[0] if msg.embeds else None
                if embed is not None:
                    embed.title = f"Giveaway cancelled: {giveaway['prize']}"
                    embed.colour = discord.Colour.red()
                    view = GiveawayEnterView(self.bot)
                    for child in view.children:
                        child.disabled = True
                    await msg.edit(embed=embed, view=view)
            except discord.HTTPException:
                pass
        await interaction.response.send_message(
            f"Giveaway #{giveaway_id} (**{giveaway['prize']}**) cancelled."
        )


async def setup(bot):
    await bot.add_cog(Giveaways(bot))
