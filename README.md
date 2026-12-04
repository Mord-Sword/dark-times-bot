# These Are Dark Times — Discord Bot

One Discord bot for the faction, three jobs:

1. **Verification** — members state their Torn name, a Leader confirms it.
   On approval the bot assigns the Verified role **and sets the
   member's server nickname to their Torn name** (their old nickname is
   saved and restored if a Leader later runs `/unlink`).
2. **Giveaways** — start them, members click to enter, random draw at the end.
3. **Bank requests** — verified members ask for money, leadership approves
   or denies in Discord.

## What this bot does NOT do

- **No Torn API.** The bot never calls Torn, never asks anyone for an API
  key, and never checks Torn data. Verification is manual: a member says
  who they are, a Leader confirms it.
- **No money or items.** The bot never moves Torn money or items. Bank
  requests and giveaways are Discord workflows only — the leader hands
  over money/prizes **in-game, by hand**. Every bot message about money
  says so plainly.

## Commands

| Command | Who | What it does |
|---|---|---|
| `/link <torn_name>` | Anyone | State your Torn name; posts it for a Leader to confirm |
| `/verify @member` | Leader / Officer | Approve a pending link directly |
| `/unlink @member` | Leader / Officer | Remove a member's link and Verified role |
| `/whois @member` | Anyone | Look up the Torn name linked to a member |
| `/giveaway start <prize> <duration_minutes> [max_winners]` | Leader / Officer | Start a giveaway with an Enter button |
| `/giveaway list` | Anyone | Recent giveaways and their winners |
| `/giveaway cancel <id>` | Leader / Officer | Cancel a running giveaway |
| `/bank request <amount> <reason>` | Verified members | Ask the faction bank for money |
| `/bank history [member]` | Anyone | Past bank requests, outcomes, and totals approved |

Verification requests also get **Approve / Deny buttons** on the post itself,
and bank requests get **Approve / Deny buttons** too — leaders can just click.

## Setup — what Nate has to do

### 1. Create the bot in Discord (5 minutes)

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications)
   and click **New Application**. Name it e.g. `Dark Times Bot`.
2. Go to **Bot** in the left menu, click **Reset Token**, and copy the token.
   (This is a password — never share it or commit it anywhere.)
3. On the same Bot page, that's it — no privileged intents needed.

### 2. Invite the bot to the server

Open this URL in your browser, replacing `YOUR_CLIENT_ID` with the
**Application ID** from the Developer Portal (General Information page):

```
https://discord.com/oauth2/authorize?client_id=YOUR_CLIENT_ID&permissions=2550221824&scope=bot%20applications.commands
```

Pick your faction server and authorize. The permissions cover: view/send
messages, embeds, read history, use slash commands, manage roles (so
the bot can assign the Verified role), and manage nicknames (so it can
set a verified member's server nickname to their Torn name).

> **Already invited the bot with the old link?** Just open the new link
> above and authorize it again — re-inviting updates the bot's
> permissions, it doesn't create a duplicate. (Or turn on Manage
> Nicknames for the bot's role in Server Settings → Roles instead.)
> The bot's role also needs to sit above a member's highest role for
> nickname changes to work, and Discord never lets a bot rename the
> server owner — so your own nickname stays as-is.

### 3. Create the roles and channels in your server

- **Roles:** `Verified`, `Leader`, `Officer` (names are configurable in
  `.env`). Make sure the bot's own role sits **above** the Verified role
  in Server Settings → Roles, or it can't assign it.
- **Channels:** `verification`, `giveaways`, `bank-requests` (also
  configurable). If a channel is missing, the bot posts where the command
  was run and tells you.

### 4. Configure and run it

```bash
cd discord-bot
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # then edit .env and paste your token
python bot.py
```

Set `GUILD_ID` in `.env` to your server ID and slash commands appear
instantly; leave it blank and they sync globally (can take up to an hour).

## Deploying to a free host

The bot is a background worker — it has no website, so it runs as a
worker, not a web service.

**Render (free tier):** this repo has a `render.yaml`. Create a new
Background Worker in Render from this folder and set the `DISCORD_TOKEN`
environment variable in the Render dashboard. The `render.yaml` handles
the rest.

**Railway:** this repo has a `Procfile`. Create a project from this folder
and set `DISCORD_TOKEN` in the Railway variables.

### ⚠️ Free-tier caveat: the database

The bot stores links, giveaways and bank requests in a SQLite file
(`data/bot.db`). Free tiers usually have an **ephemeral filesystem** —
if the host restarts or redeploys the bot, that file can be wiped and the
bot starts with an empty database (it recreates it automatically, so the
bot keeps working, but links and history would need re-doing).

Options if that bites: attach a persistent disk (a paid add-on on most
hosts), use Fly.io's free tier (it offers a small persistent volume), or
move to a VPS — see below.

## Moving to a VPS later

No code changes needed. On any VPS (about $5/month):

```bash
git clone <this repo>        # or copy the folder over
cd discord-bot
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env         # paste the same token
python bot.py                # or run it under systemd / tmux so it survives logout
```

Copy `data/bot.db` across too and all the links and history come with it.

## How the pieces fit

- `bot.py` — entry point: loads cogs, registers persistent buttons,
  syncs slash commands, re-arms running giveaways on startup.
- `config.py` — all settings from environment variables (`.env`).
- `db.py` — SQLite schema and helpers (links, giveaways, bank requests).
- `utils.py` — staff checks, role/channel lookup by name.
- `cogs/verification.py` — `/link`, `/verify`, `/unlink`, `/whois` + buttons.
- `cogs/giveaways.py` — `/giveaway start/list/cancel` + Enter button + timer.
- `cogs/bank.py` — `/bank request/history` + Approve/Deny buttons.
- `requirements.txt`, `Procfile`, `render.yaml`, `.env.example`.

New features go in as a new file under `cogs/` — the rest of the bot
doesn't need to change.

## Restart behavior

If the bot stops and starts again, it reloads from SQLite and re-arms
the timers for any giveaways that were still running (a giveaway whose
end time passed while the bot was down ends immediately on startup).
The Approve/Deny and Enter buttons keep working after a restart.
