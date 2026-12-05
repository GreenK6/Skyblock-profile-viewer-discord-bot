# SkyBlock Co-op Profile Viewer

A free, non-commercial Discord bot for a private SkyBlock co-op and a small group of friends. It is not affiliated with or endorsed by Hypixel.

## Commands

| Command | Result |
| --- | --- |
| `/skyblock username [profile]` | SkyBlock level, XP to next threshold, skill levels, strongest and weakest collections |
| `/missingxp username [profile]` | Estimated unearned SkyBlock XP from skill and collection milestones and suggestions for the next milestones |
| `/skills username [profile]` | Skill levels, evaluated caps, and XP required to reach the next level |
| `/collections username [profile]` | Strongest and weakest collections, using co-op contribution totals |
| `/election` | Current mayor and minister, perks, candidates, reported votes, and provisional leader |

The optional profile argument accepts a fruit name, such as Apple. If omitted, the selected profile is used. If the API returns multiple profiles without a selected one, the bot asks which profile to use.

## Setup

1. Install Python 3.11 or later.
2. Create a Discord application at https://discord.com/developers/applications and create its bot. On the Bot page, turn off Public Bot if appropriate. No privileged intents are needed.
3. Install the bot to your private Discord server using the Guild Install scopes `bot` and `applications.commands`. Give it only the permissions it needs: View Channels, Send Messages, and Embed Links. Do not grant Administrator. You can restrict slash command access further using Discord server integration settings.
4. Enable Discord Developer Mode (User Settings > Advanced), right-click your private server, and select Copy Server ID.
5. Obtain a Hypixel API key for this project through https://developer.hypixel.net/. Use a temporary development key for testing and an approved Personal API Key for regular operation.
6. From the project directory, install dependencies into a virtual environment:

   Windows (PowerShell):
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   Copy-Item .env.example .env
   ```

   macOS/Linux:
   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   cp .env.example .env
   ```

7. Edit the private `.env` file and replace all three placeholders:

   ```env
   DISCORD_TOKEN=REPLACE-ME
   HYPIXEL_API_KEY=REPLACE-ME
   DISCORD_GUILD_ID=REPLACE-ME
   ```

8. Run ` .\.venv\Scripts\python.exe bot.py` on Windows or `.venv/bin/python bot.py` on macOS/Linux. Keep the process running to use the bot. Commands are synchronized to the specified guild at startup. Try `/election` and `/skyblock username:YourMinecraftName`.

Never commit `.env`, tokens, or actual keys. The included `.gitignore` excludes `.env`. Publish `.env.example` with its placeholders instead. Rotate a token or key immediately if you accidentally publish it, even in Git history.

## Code flow

1. `bot.py` receives a slash command and checks the configured server ID.
2. `api.py` resolves the Minecraft username to its UUID using the Minecraft Services API.
3. `api.py` checks the shared cache (`cache.py`) and fetches fresh data only if necessary. It sends the Hypixel key in the API-Key header for the authenticated profile endpoint only.
4. `progression.py` selects the requested profile and computes progression using the public skill and collection definitions.
5. `bot.py` sends a Discord embed with results, a cache-age label and the independent-project disclaimer. Errors also contain the disclaimer.

## API usage and caching

| Endpoint | API key | Cache duration |
| --- | --- | --- |
| `GET /v2/skyblock/profiles?uuid=...` | Yes | 5 minutes per player UUID |
| `GET /v2/resources/skyblock/skills` | No | 24 hours |
| `GET /v2/resources/skyblock/collections` | No | 24 hours |
| `GET /v2/resources/skyblock/election` | No | 5 minutes |
| Minecraft Services username lookup | No | 24 hours |

All network requests are triggered by a slash command. No background player polling, session tracking, bulk collection, API proxy, or historical database is implemented. The in-memory profile cache is shared between all users and commands, regardless of profile selection or username casing. Concurrent requests for the same player share a result. Cache expiry does not trigger a request; the next command does. Run one instance only: a restart clears the cache and rate-limit counters.

The bot has its own conservative limit of 15 authenticated requests per rolling 5 minutes, paces Hypixel requests, and honors HTTP 429 and relevant rate-limit headers. The local limit is a design choice, not an official Hypixel rate limit. Requests are not retried automatically. The bot sends no authenticated requests to other services.

## Accuracy and limitations

- SkyBlock levels are calculated from `member.leveling.experience` at 100 XP per level. XP to next level means XP to the next 100-XP threshold, not proof that the game has an attainable next level at the maximum.
- Skills use the live skill resource's cumulative XP thresholds and the profile's visible experience fields. XP-derived skill levels may differ from in-game levels where rank or special unlocks affect caps. Farming considers the reported purchased cap; taming is evaluated only through its base cap of 50. Foraging cap unlocks and runecrafting rank restrictions are not verified. Missing or hidden individual skill data is not assumed to be zero.
- Collection milestones are estimated from the co-op's combined visible collection amounts. Rankings compare tier completion fractions. If a member's collection data is missing, the bot labels visible progress as a lower bound and does not claim weakest collections or remaining collection XP. Collection thresholds and currently unlocked milestones can differ due to game updates or special collection rules.
- Missing XP is an estimate for skill and collection milestones only. It is not an exhaustive in-game SkyBlock XP checklist. Other sources (museum, slayer, minions, etc.) are not calculated. The reward rules are in `progression.py` and should be revisited after game updates.
- The election overview shows the current term, ongoing election and reported leading candidate, not a guaranteed winner. No predictions are made when votes are unavailable; unpublished future candidates are not invented. The bot does not calculate election opening/closing times.
- No real credentials are included. The included offline tests use synthetic fixtures; live Discord connection and authenticated Hypixel responses must be verified with your own keys and server.

## Tests

From the project directory, run `python -m unittest discover -s tests -v` in your virtual environment. The offline tests do not make network requests or require a Discord token.

## References

- Hypixel API docs: https://api.hypixel.net/
- Hypixel API policy: https://developer.hypixel.net/policies/
- SkyBlock XP rules: https://hypixelskyblock.minecraft.wiki/w/SkyBlock_Levels
- Skill progression: https://hypixelskyblock.minecraft.wiki/w/Skills
- Minecraft username lookup: https://minecraft.wiki/w/Mojang_API
- Discord library: https://discordpy.readthedocs.io/en/stable/

Review the current API policy before deployment and keep your application description aligned with actual features and use. This project does not guarantee API key approval.
