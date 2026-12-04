"""Bank requests cog — Discord-only money requests, no Torn API.

  /bank request <amount> <reason>  (verified members only)
      Posts the request in the bank channel with Approve / Deny buttons
      and pings leadership. Leadership decides with the buttons.
  /bank history [member] — past requests and outcomes, plus the total
      approved for that member.

The bot only tracks the request and the decision. The money itself is
transferred in-game by the leader — the bot never moves Torn money.
Every request and confirmation says so plainly.
"""

import discord
from discord import app_commands
from discord.ext import commands

import config
import db
from utils import fmt_money, is_staff, mention_role, resolve_channel

TRANSFER_NOTE = (
    "⚠️ The money is transferred **in-game by the leader**, not by the bot — "
    "the bot only tracks the request."
)


class BankReviewView(discord.ui.View):
    """Persistent Approve / Deny buttons on a bank request post.

    Static custom_ids, re-registered on startup. The request is found
    from the message the buttons sit on.
    """

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def _get_request(self, interaction):
        return db.get_bank_request_by_message(
            self.bot.db, str(interaction.message.id)
        )

    async def _decide(self, interaction, status: str):
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "Only a Leader or Officer can decide bank requests.",
                ephemeral=True,
            )
            return
        req = await self._get_request(interaction)
        if req is None:
            await interaction.response.send_message(
                "This bank request is no longer in the system.", ephemeral=True,
            )
            return
        if req["status"] != "pending":
            await interaction.response.send_message(
                f"This request was already {req['status']}.", ephemeral=True,
            )
            return

        db.decide_bank_request(self.bot.db, req["id"], status, interaction.user.id)
        approved = status == "approved"
        embed = interaction.message.embeds[0]
        embed.title = (
            f"{'✅ Approved' if approved else '❌ Denied'} — "
            f"{fmt_money(req['amount'])} for <@{req['requester_id']}>"
        )
        embed.colour = discord.Colour.green() if approved else discord.Colour.red()
        embed.description = (
            f"**Amount:** {fmt_money(req['amount'])}\n"
            f"**Reason:** {req['reason']}\n"
            f"**Requested by:** <@{req['requester_id']}>\n"
            f"**Decided by:** {interaction.user.mention}\n\n"
            + (f"{TRANSFER_NOTE} The leader will send it in-game."
               if approved else "")
        )
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)
        if approved:
            await interaction.followup.send(
                f"Approved. <@{req['requester_id']}>, the leader will send "
                f"{fmt_money(req['amount'])} in-game — the bot doesn't move money.",
                ephemeral=True,
            )

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.green,
                       custom_id="bank:approve", emoji="✅")
    async def approve(self, interaction: discord.Interaction,
                      button: discord.ui.Button):
        await self._decide(interaction, "approved")

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.red,
                       custom_id="bank:deny", emoji="❌")
    async def deny(self, interaction: discord.Interaction,
                   button: discord.ui.Button):
        await self._decide(interaction, "denied")


class Bank(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    bank = app_commands.Group(name="bank", description="Faction bank requests")

    @bank.command(name="request", description="Request money from the faction bank (verified members)")
    @app_commands.describe(
        amount="Amount in dollars (numbers only, e.g. 5000000)",
        reason="What the money is for",
    )
    async def request(self, interaction: discord.Interaction, amount: int, reason: str):
        if not db.is_verified(self.bot.db, interaction.user.id):
            await interaction.response.send_message(
                "Bank requests are for verified members only. Run /link first "
                "and get confirmed by a Leader.",
                ephemeral=True,
            )
            return
        if amount <= 0:
            await interaction.response.send_message(
                "Amount has to be more than $0.", ephemeral=True,
            )
            return
        reason = reason.strip()
        if not reason:
            await interaction.response.send_message(
                "Say what the money is for.", ephemeral=True,
            )
            return

        channel, note = resolve_channel(
            interaction.guild, config.BANK_CHANNEL_NAME, interaction.channel,
        )
        request_id = db.create_bank_request(
            self.bot.db, interaction.user.id, amount, reason, channel.id,
        )
        embed = discord.Embed(
            title=f"💰 Bank request #{request_id} — {fmt_money(amount)}",
            description=(
                f"**Requested by:** {interaction.user.mention}\n"
                f"**Amount:** {fmt_money(amount)}\n"
                f"**Reason:** {reason}\n\n"
                f"{TRANSFER_NOTE}"
            ),
            colour=discord.Colour.gold(),
        )
        ping = mention_role(interaction.guild, config.BANK_PING_ROLE_NAME)
        msg = await channel.send(
            content=f"{ping} — new bank request to review:",
            embed=embed, view=BankReviewView(self.bot),
        )
        db.set_bank_request_message(self.bot.db, request_id, msg.id)
        await interaction.response.send_message(
            f"Bank request **#{request_id}** for {fmt_money(amount)} posted in "
            f"{channel.mention}. A Leader will review it — and if it's approved, "
            f"they'll send the money in-game."
            + (f"\n{note}" if note else ""),
            ephemeral=True,
        )

    @bank.command(name="history", description="Show past bank requests and their outcomes")
    @app_commands.describe(member="Show requests from one member (leave blank for recent requests)")
    async def history(self, interaction: discord.Interaction,
                      member: discord.Member = None):
        rows = db.get_bank_history(self.bot.db, member.id if member else None, limit=10)
        if not rows:
            who = f" for {member.mention}" if member else ""
            await interaction.response.send_message(
                f"No bank requests{who} yet.", ephemeral=True,
            )
            return
        lines = []
        for r in rows:
            icon = {"pending": "⏳", "approved": "✅", "denied": "❌"}.get(r["status"], "•")
            line = (
                f"{icon} **#{r['id']}** — {fmt_money(r['amount'])} — "
                f"<@{r['requester_id']}> — {r['reason'][:60]} — {r['status']}"
            )
            if r["decided_by"]:
                line += f" (by <@{r['decided_by']}>)"
            lines.append(line)
        if member is not None:
            total = db.total_approved_for(self.bot.db, member.id)
            lines.append(f"\n💰 Total approved for {member.mention}: **{fmt_money(total)}**")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Bank(bot))
