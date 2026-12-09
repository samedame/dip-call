# Setup

1. **Create the repo** (`samedame/dip-call`) and push this folder's contents to `main` at the repo root. The `.github/` folder must be at the root.
2. **Settings, Actions, General:** allow Actions; set workflow permissions to **Read and write** (the workflow commits `state/` and `ledger/`).
3. **Secrets** (Settings, Secrets and variables, Actions): `DISCORD_WEBHOOK_URL`; optional `TRADIER_TOKEN`.
4. **Variables:** optional `PROFILE` (`sustainable` or `sprint`), `ACCOUNT_EQUITY` (default 1500), `SPRINT_FRACTION` (default 0.75), `MIN_POINTS_REAL` (default 2; 0 shows real-money sizing for low-tier S1/K2 signals too), `TRADIER_ENV` (`sandbox` only for plumbing tests).
5. **First run:** Actions, dip-bot, Run workflow, mode `ping`. It posts one line to Discord saying which data sources answered, and writes nothing. Avoid `alert` with force before the real 15:50 ET run: it records paper trades and blocks that day's real alert.
6. **Scheduling.** One trigger per job: the open-scheduler Worker starts both runs (jobs `dip-call-alert` 15:50 ET and `dip-call-confirm` 16:25 ET, added 2026-11-13). The workflow keeps one late confirm backup and date-pinned crons for the two early-close days; the daily alert crons were removed because GitHub starts them hours late. The Worker jobs have the same shape as the pair-alert and Grand-Tournament jobs:
   - `dip-bot-alert`: repo `samedame/dip-call`, workflow `dip-bot.yml`, ref `main`, 15:50 ET, grace 8 min, watchdog 3 min, input `mode=alert`.
   - `dip-bot-confirm`: same, 16:25 ET, grace 30 min, watchdog 4 min, input `mode=confirm`.
   The Worker's `GH_PAT` needs Actions read/write on the new repo. Early-close days (27 Nov and 24 Dec 2026) close at 13:00 ET, before the Worker's 15:50 slot: the date-pinned crons are the only automatic cover and GitHub may start them late, so dispatch `alert` by hand at 12:50 on those two days. Update the pinned dates each year.
7. **Calendar:** `bot/nyse.py` lists holidays through 2027 (the 2027 early close is a best estimate). The bot raises a clear error after 31 Dec 2027.

Rollback: delete the two scheduler jobs and disable the workflow. Nothing else depends on this repo.

## Option data: Alpaca (since 2026-12-09)

The Cboe delayed chain stopped answering automated requests around 2026-11-23 (cdn.cboe.com now redirects to a host that
returns a Cloudflare 403), and every exit since then went unpriced. The bot now reads option chains from Alpaca's free
market-data plan first and falls back to Cboe.

1. Create a free Alpaca paper account (no deposit) and generate API keys (Paper Trading view, API Keys box).
2. Add two repository secrets: `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY`.
3. Optional repository variable `ALPACA_OPTIONS_FEED`: `indicative` (default, free) or `opra` (paid plan only).
4. Run the workflow with mode `ping`: the Discord line should read `Alpaca OK: ... calls in the next 10 days`.

Free-plan caveat: indicative bid/ask are derived from OPRA, not actual exchange quotes. Every ledger row records the
source (`alpaca-indicative`, `cboe-delayed` or `tradier`) so the paper results can be split by source later.

Missed exits: a due position is now always handled. With no chain, the bot asks Alpaca for that one contract; if the
contract already expired it settles at Alpaca's historical close on the planned exit date (a trade price, labelled
`late-settle`), or at intrinsic value at expiry if no price exists; otherwise it keeps the position and posts
"EXIT NOT PRICED". The three positions opened on 2026-11-19 (K1, K2, S1) settle this way on the next alert run.
