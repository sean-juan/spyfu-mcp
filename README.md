# SpyFu MCP server

An unofficial [MCP](https://modelcontextprotocol.io) server for the
[SpyFu API](https://developer.spyfu.com). It lets Claude, ChatGPT, Cursor and
other AI apps answer competitor-research questions from SpyFu's data:

- "How much does this competitor spend on Google Ads, and on which keywords?"
- "Show me the ad copy they have kept running the longest."
- "Which keywords do my three competitors rank for that I don't?"
- "What did this site gain and lose in organic search between January and June?"

Built by Sean Juan of [Smek Digital Consulting](https://smekdigital.com). Not
affiliated with or endorsed by SpyFu. You need your own SpyFu plan with API
access.

## Why I built this

I'm Sean Juan, an independent technical marketing advisor. I work with
companies that run their marketing across a lot of platforms, each with its own
reports, its own API and its own gaps.

I built this server for my own work. I wanted to ask an AI a question about a
competitor and get an answer from SpyFu's data, without exporting spreadsheets
and without a surprise bill. I'm publishing it so you can use it too. It's free,
and the guide below walks you through setting it up yourself.

Connecting an AI to paid marketing data raises practical questions: what it can
spend, where the keys live, who can reach it, and how you find out when it
breaks. Most of the code here is about those questions. They're the same ones I
work through with clients when the job is bigger than one tool.

If that's the kind of work you need, you can reach me through
[smekdigital.com](https://smekdigital.com).

## Why this one

SpyFu bills its API **per row returned**, so an AI that asks for too much can
run up a bill. This server is built around that:

- **A monthly cap.** Set a dollar limit; a call that could pass it is refused
  before it is sent.
- **Small by default.** Tools return 20 rows unless asked for more, and never
  more than a ceiling you choose (100 by default).
- **Every answer shows its cost**, and one tool reports the month's total next
  to SpyFu's own usage figures.
- **Your key stays out of sight.** It is sent in a request header, never in an
  address, and never appears in a log or in the AI app's settings.
- **Locked when hosted.** A hosted server refuses to start unless it is locked
  by a secret address or by Google sign-in.
- **Checked against SpyFu's own API description.** A weekly check fails if
  SpyFu renames an endpoint or parameter this server uses.

## Which apps it works with

The server is not installed inside the app. It runs on your computer or on a
host, with your own SpyFu key, and the app connects to it.

| App | Server on your computer | Hosted server |
|---|---|---|
| Claude desktop app | Yes | Yes, as a custom connector |
| Claude on the web or phone | No | Yes, as a custom connector |
| Claude Code, Cursor | Yes | Yes, by its address |
| ChatGPT on the web | No | Yes, as a custom MCP server |

Any other app that speaks MCP should connect the same way.

## Set it up with your AI (easiest)

Give your AI assistant the file [SETUP-WITH-AI.md](SETUP-WITH-AI.md) (upload it,
or paste its link) and send:

> Read SETUP-WITH-AI.md and set up the SpyFu MCP server with me. Ask me one
> question at a time.

It asks where you want to use SpyFu, where to host it, how to lock it and how
much it may spend, then walks you through only the steps your answers need.
Your SpyFu key is typed into your own terminal, never into the chat.

## Set it up by hand

You need a SpyFu plan with API access (Pro + AI or Team/Agency). Your API ID
and Secret Key are on <https://www.spyfu.com/account/api>.

### Option 1: on your computer

For apps installed on one computer: the Claude desktop app, Claude Code, Cursor.
Nothing to host. Needs [uv](https://docs.astral.sh/uv/getting-started/installation/).

1. Save your SpyFu credentials and settings (asks for the key with typing hidden,
   and checks it with SpyFu first):

   ```
   uvx --from https://github.com/sean-juan/spyfu-mcp/archive/refs/heads/main.zip spyfu-mcp-setup --target local --budget 40
   ```

2. Add the server to your app. For the Claude desktop app (Settings → Developer
   → Edit Config) or Cursor (`~/.cursor/mcp.json`):

   ```json
   {
     "mcpServers": {
       "spyfu": {
         "command": "uvx",
         "args": ["--from", "https://github.com/sean-juan/spyfu-mcp/archive/refs/heads/main.zip", "spyfu-mcp"]
       }
     }
   }
   ```

   For Claude Code:

   ```
   claude mcp add spyfu -- uvx --from https://github.com/sean-juan/spyfu-mcp/archive/refs/heads/main.zip spyfu-mcp
   ```

3. Restart the app and ask: *"Use SpyFu to list the top 5 paid-search
   competitors of homedepot.com."*

### Option 2: hosted on Railway

For claude.ai in a browser, ChatGPT, phones or several computers. From a copy of
this repository, with the [Railway CLI](https://docs.railway.com/guides/cli)
signed in:

```
railway init --name spyfu-mcp
railway add --service spyfu-mcp
railway domain --service spyfu-mcp --port 8000
python scripts/configure.py --target railway --auth secret-url --budget 40
railway volume --service spyfu-mcp add --mount-path /data
railway up --service spyfu-mcp --ci
```

`configure.py` prints the secret part of your connector address. Add
`https://<your railway domain>/<that secret>/mcp` as a custom connector in your
AI app. Then check that `https://<your railway domain>/health` answers and that
`https://<your railway domain>/mcp` says "Not Found".

For Google sign-in instead of a secret address, see Route B in
[SETUP-WITH-AI.md](SETUP-WITH-AI.md).

### Option 3: any Docker host

```
python scripts/configure.py --target env-file --auth secret-url --budget 40
docker build -t spyfu-mcp .
docker run -d -p 8000:8000 --env-file .env -v spyfu-data:/data spyfu-mcp
```

Put HTTPS in front of it, run a single copy, and keep `/data` on persistent
storage. This is a general recipe, not tested on specific hosts.

## Tools

All 18 tools only read. Prices are SpyFu's, per 1,000 rows returned.

| Group | Tool | What it answers | Price |
|---|---|---|---|
| `domain` | `spyfu_domain_stats` | A site's ad budget, paid and organic clicks, keyword counts, by month | $0.50 |
| | `spyfu_bulk_domain_stats` | The same for several sites at once | $0.40 |
| `competitors` | `spyfu_competitors` | Who competes with a site in paid search, organic search or both | $0.20 |
| `ppc` | `spyfu_ppc_keywords` | The keywords a site buys ads on: most successful, or newly added | $2.00 |
| | `spyfu_domain_ads` | The ads a site is running now, by keyword | $2.00 |
| | `spyfu_ad_history` | A site's ad copy over time | $3.00 |
| | `spyfu_keyword_advertisers` | Who has advertised on a keyword, and their ads | $3.00 |
| `seo` | `spyfu_seo_keywords` | The keywords a site ranks for; gainers, losers, new rankings | $0.50 |
| | `spyfu_outranking_keywords` | Keywords where a competitor ranks above you | $2.00 |
| | `spyfu_top_pages` | A site's pages with the most organic traffic | $5.00 |
| | `spyfu_serp_analysis` | Who ranks for a keyword, in order | $0.50 |
| | `spyfu_live_seo_stats` | Current organic totals for a site, folder or page | $1.00 |
| `keywords` | `spyfu_keyword_metrics` | Volume, difficulty and cost per click for keywords you already have | $0.20 |
| | `spyfu_keyword_ideas` | New keywords from a seed: phrase match, questions, buying intent, related | $1.00–2.50 |
| `overlap` | `spyfu_keyword_overlap` | Keywords sites share, or that competitors have and you don't | $1.00 |
| `history` | `spyfu_ranking_history` | How a site's rankings changed between two months | $3.00 |
| | `spyfu_rank_timeline` | Month-by-month rank for chosen keywords and sites | $3.00 |
| always on | `spyfu_usage` | What has been spent, what budget is left, SpyFu's own usage figures | free |

At the default of 20 rows, a typical question costs between $0.004 and $0.10.

## Settings

`spyfu-mcp-setup` sets these for you; [.env.example](.env.example) lists them all.

| Setting | Default | What it does |
|---|---|---|
| `SPYFU_MONTHLY_BUDGET_USD` | no cap | Most to spend through this server per calendar month |
| `SPYFU_MONTHLY_ROW_LIMIT` | no cap | Most rows per calendar month, for plans with a monthly allowance of rows |
| `SPYFU_MAX_ROWS` | `100` | Most rows one call may return |
| `SPYFU_DEFAULT_ROWS` | `20` | Rows returned when the AI does not ask for a number |
| `SPYFU_MAX_LIST_ITEMS` | `15` | Longest list kept inside one row (a keyword row can list 150 competing domains); `0` keeps everything |
| `SPYFU_COUNTRY` | `US` | Default country; any tool call can override it |
| `SPYFU_TOOLS` | all groups | Tool groups to load; fewer tools leave the AI more room |
| `SPYFU_MCP_AUTH` | `local` | `secret-url` or `google` for a hosted server |

After changing tool groups, refresh the connector's tool list in your AI app
and start a new chat.

## How it is locked

| Mode | Where | Who can use it |
|---|---|---|
| `local` | On your computer, started by your AI app | Only programs on your computer |
| `secret-url` | Hosted | Anyone with the address, which contains a random secret of 32+ characters. Treat it like a password |
| `google` | Hosted | Only the Google accounts in `SPYFU_MCP_ALLOWED_EMAILS`. Google is asked for the email address and nothing else |

`spyfu-mcp --http` refuses to start in `local` mode, with a short or missing
secret, or with an empty account list. `/health` is public and shows only the
version, tool counts and whether credentials are set.

## Spending cap: what it does and does not cover

- There are two caps, and you can set either or both. Plans priced per 1,000
  rows suit the dollar cap (`SPYFU_MONTHLY_BUDGET_USD`). Older plans, shown by
  SpyFu as "Classic API Access", come with a monthly allowance of rows ("units")
  instead; for those, set the row cap (`SPYFU_MONTHLY_ROW_LIMIT`) to the
  allowance. `spyfu_usage` shows which kind of plan the account is on.
- The caps count calls made **through this server**. The dollar figure uses
  SpyFu's published prices. Neither sees other tools that use the same SpyFu
  key, and SpyFu's own record is the final word. `spyfu_usage` shows both side
  by side.
- Rows are counted the way SpyFu counts them. In live testing, SpyFu's usage
  report matched this server's row total exactly.
- The total is kept in a small file (`spend.json`) in the data folder. On a
  host, mount persistent storage at `/data`, or the total resets on each deploy.
- The month runs on UTC, as SpyFu's billing does.

## Alerts

A hosted server can tell you when something needs attention, through a Slack or
Discord webhook (`SPYFU_ALERT_WEBHOOK_URL`) or by email (`SPYFU_ALERT_SMTP_*`):

- SpyFu stops accepting the credentials.
- 80% of the monthly budget is used, and again when it is used up.
- The server logged errors (a SpyFu outage, a rate limit that did not clear, a
  crash inside a tool), as a digest at most once a day.
- Another server you list in `SPYFU_PEER_URLS` stops answering `/health`.

A problem is reported after two failed checks in a row, again every 24 hours
while it lasts, and once when it clears. A mistyped domain or a bad filter is
not an alert; the AI sees that error directly.

Not covered: the server itself being down (nothing is left to send the alert;
list it in another server's peer list, or use an uptime monitor on `/health`).
With no alert channel set, problems appear only in the log, and the server says
so when it starts.

## Using SpyFu's data

This project is code only; it contains no SpyFu data. What you do with the data
is governed by your agreement with SpyFu, whose terms restrict publishing or
redistributing it, including to your own customers, without their consent.
They also limit an account to one person at a time, so check with SpyFu before
letting colleagues use a server that runs on your key, and before sharing
SpyFu data with clients. All figures are SpyFu's
estimates, not measurements from the sites' own accounts.

## Status

- Written against SpyFu's published API description
  ([spyfu/spyfu_api_docs](https://github.com/spyfu/spyfu_api_docs)), and checked
  against it by `scripts/check_spec.py`.
- 118 automated tests run against a stand-in for the SpyFu API.
- **Verified against the live SpyFu API** in December 2026, on a real account:
  every option of all 18 tools, paging, 100-row pulls, four countries, unknown
  domains and odd keywords, and both monthly caps. Row counts were compared with
  SpyFu's own usage report, and a sample of answers with SpyFu's website.
- **What live testing changed.** SpyFu's API does not always match its
  published description, so this server now: leaves out three sort options and
  the word filters on `spyfu_domain_ads` (SpyFu returns an error or ignores
  them); refuses a wrong sort column with the list of valid ones; never repeats
  a request that timed out, because SpyFu bills it anyway, and counts it; treats
  an empty reply as "nothing found"; and trims two very long replies.
- **Known limits.** `spyfu_ad_history` can be too slow for the largest
  advertisers (over 90 seconds). `spyfu_seo_keywords` returns one row per
  ranking page, so a big site's top rows repeat a few keywords. Not tested live:
  a plan priced per 1,000 rows, so dollar estimates follow SpyFu's price list.
- **Not yet deployed to a host, and not yet connected from the Claude or ChatGPT
  apps.** The server was run on a computer in both local and hosted modes and
  exercised with an MCP client library. This note will be updated as each is
  confirmed.

## Development

```
uv venv .venv --python 3.13
uv pip install --python .venv -r requirements.txt pytest -e .
.venv/bin/python -m pytest tests -q        # Windows: .venv\Scripts\python.exe
python scripts/check_spec.py               # compare with SpyFu's API description
```

- [spyfu_mcp/endpoints.py](spyfu_mcp/endpoints.py) is the single list of SpyFu
  endpoints, prices and parameters. Add an endpoint there first.
- [spyfu_mcp/tools.py](spyfu_mcp/tools.py) holds the tools. Each new tool needs a
  row in the table at the top of `tests/test_tools.py`; a test fails if one is
  missing.
- `tests/test_upstream.py` fails if a pinned dependency renames something the
  server relies on. After changing `requirements.in`:

  ```
  uv pip compile requirements.in -o requirements.txt --python-version 3.13 --python-platform linux
  ```

- SpyFu's description files are downloaded to `.spyfu-spec/` for checking and
  are never committed.

Issues and pull requests are welcome. Please remove keys and connector
addresses from anything you post.

## License

[MIT](LICENSE). "SpyFu" is a trademark of its owner; this project is an
independent client for its public API.
