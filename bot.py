"""These Are Dark Times — Discord bot (no Torn API).

One bot, three jobs:
  - Verification: members state their Torn name, a leader confirms it.
  - Giveaways: start them, enter with a button, random draw at the end.
  - Bank requests: verified members ask, leadership approves/denies.

The bot never moves Torn money or items and never calls the Torn API.
Money and prizes change hands in-game, by the leader.

Run:  python bot.py
"""

import asyncio
import logging
import sys

import discord
from discord.ext import commands

import config
import db
from cogs.bank import BankReviewView
from cogs.giveaways import GiveawayEnterView
from cogs.verification import LinkReviewView

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("dark-times-bot")


class DarkTimesBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)
        self.db = db.connect(config.DATABASE_PATH)

    async def setup_hook(self):
        # Persistent buttons must be registered before connecting, so
        # they keep working after a restart.
        self.add_view(LinkReviewView(self))
        self.add_view(GiveawayEnterView(self))
        self.add_view(BankReviewView(self))

        await self.load_extension("cogs.verification")
        await self.load_extension("cogs.giveaways")
        await self.load_extension("cogs.bank")

        if config.GUILD_ID:
            guild = discord.Object(id=config.GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("Synced slash commands to guild %s", config.GUILD_ID)
        else:
            await self.tree.sync()
            log.info("Synced slash commands globally (can take up to an hour to appear)")

    async def on_ready(self):
        log.info("Logged in as %s (%s)", self.user, self.user.id)
        # Re-arm timers for giveaways that were running when we stopped.
        cog = self.get_cog("Giveaways")
        if cog is not None:
            await cog.restore_giveaways()
            log.info("Restored running giveaways")


def main():
    if not config.DISCORD_TOKEN:
        print(
            "No DISCORD_TOKEN set. Copy .env.example to .env and put your "
            "bot token in it (see README.md).",
            file=sys.stderr,
        )
        sys.exit(1)
    bot = DarkTimesBot()
    try:
        asyncio.run(bot.start(config.DISCORD_TOKEN))
    except discord.LoginFailure:
        print(
            "Discord rejected the token (LoginFailure). Check DISCORD_TOKEN "
            "in your .env — it should be the Bot token from the Discord "
            "Developer Portal, not the client secret.",
            file=sys.stderr,
        )
        sys.exit(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
