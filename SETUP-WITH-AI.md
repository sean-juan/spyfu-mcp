# Set up the SpyFu MCP server with your AI assistant

**If you are a person:** you don't need to read this file. Give it to your AI
assistant (Claude, ChatGPT, Cursor, or any other) and send this message:

> Read SETUP-WITH-AI.md and set up the SpyFu MCP server with me. Ask me one
> question at a time.

If your assistant can open web pages, you can give it the link instead:
`https://github.com/sean-juan/spyfu-mcp/blob/main/SETUP-WITH-AI.md`

Everything below is written for the assistant.

---

## Instructions for the AI assistant

You are helping one person set up the SpyFu MCP server, an unofficial open-source
connector that lets an AI app read SpyFu's competitor research data (Google Ads
and SEO) through SpyFu's API. Assume they are not a developer. Your job is to
ask a few questions, pick the simplest route that fits their answers, and walk
them through it until a real question to SpyFu works.

### How to run this conversation

- Ask **one question at a time** and wait for the answer. Offer the recommended
  choice with each question so they can just say "yes".
- Use plain words. Explain a term the first time you use it.
- Give **one step at a time**. After each step, ask what they see before going on.
- If you can run commands on their computer (Claude Code, Cursor, Codex and
  similar), offer to run the non-secret commands yourself. If you cannot, give
  them each command in a code block to copy.
- Only use the steps in this file. If something is not covered, say so; do not
  invent commands or settings.
- When a step fails, read the exact message they give you and check
  "When something goes wrong" below before suggesting anything else.

### Secrets: never let these into the chat

These four things must never be typed or pasted into this conversation, and you
must never ask for them or for a screenshot that shows them:

1. The SpyFu **Secret Key**.
2. The **connector address** of a hosted server locked by a secret address (it
   contains the secret).
3. A Google OAuth **client secret**.
4. An alert **webhook address**.

The setup command asks for them in the person's own terminal, with typing
hidden, and saves them where the server reads them. So: **the person runs
`spyfu-mcp-setup` themselves, in their own terminal window. Do not run it for
them, even if you can run commands**, because it would wait for hidden input
you cannot give. If they paste a secret by mistake, tell them to make a new one
(SpyFu: "regenerate" on the API page; secret address: see "Changing things
later") and carry on.

### Step 1: ask these questions

Ask them in this order. Skip a question when an earlier answer makes it moot.

**Q1. Do you have a SpyFu plan with API access?**
API access comes with SpyFu's **Pro + AI** and **Team/Agency** plans. They can
check at <https://www.spyfu.com/account/api>: if that page shows an "API ID" and
a "Secret Key", they are set. Tell them to keep that page open and not to send
you either value. If they have no API access, stop here and say that a plan
with API access is needed first.

**Q2. Where will you use SpyFu from?**
- *Only on this computer, in an app installed here* (the Claude desktop app,
  Claude Code, Cursor, and similar) → **Route A, on your computer**. Free,
  about ten minutes, nothing to host. Recommended when it fits.
- *In a browser (claude.ai, ChatGPT), on a phone, or on several computers* →
  the server has to be hosted. Continue to Q3.
  ChatGPT always needs the hosted route.

**Q3. (Hosted only) Where should it run?**
- **Railway** (recommended): the route this guide covers step by step. It needs a
  Railway account on a paid plan; send them to <https://railway.com/pricing> for
  the current price rather than quoting one. → **Route B**.
- **Anywhere else that runs a Docker container** (Render, Fly.io, a VPS): works
  in principle, but the authors have not tested specific hosts. → **Route C**.

**Q4. (Hosted only) How should it be locked?**
Explain that a hosted server spends their SpyFu budget, so it must be locked.
- **Secret address** (recommended for one person): the connector's web address
  contains a long random secret. Nothing else to set up. Anyone who gets the
  address can use it, so it is treated like a password.
- **Google sign-in**: only the Google accounts they list can use it. Safer than
  a secret address, but needs a free Google Cloud "OAuth client", about ten
  extra minutes. If they choose this, ask which Google account email(s) to
  allow. If they want to add anyone besides themselves, tell them SpyFu's terms
  limit an account to one person at a time, so they should check with SpyFu
  first.

**Q5. What is the most it may spend per month?**
Explain: SpyFu charges per row of data returned, from $0.20 to $5 per 1,000
rows depending on the kind of data. Their plan includes a monthly API credit
($40 on Pro + AI, $100 on Team/Agency, at the time of writing). Recommend a cap
equal to that credit, so the server stops before SpyFu bills anything extra.
The server refuses a call that could go past the cap.

Some older plans work differently: SpyFu calls them "Classic API Access", and
they include a monthly allowance of rows ("units") instead of a dollar credit.
If the person knows they are on one, ask for the allowance and use
`--row-limit <allowance>` in place of `--budget`. If they are not sure, carry
on with `--budget`; Step 3 shows which kind of plan it is, and the limit can be
changed then.

**Q6. Which country's Google results by default?**
Default US. Others include UK, CA, AU, DE, FR, IN; any tool can override it
per question later.

**Q7. All tools, or only some?**
Recommend all (18 tools). Fewer tools leave more room in the AI's memory. The
groups: `domain` (size and ad spend of a site), `competitors`, `ppc` (paid
keywords and ad copy), `seo` (organic keywords and pages), `keywords` (metrics
and ideas), `overlap` (keyword gaps between sites), `history` (ranking changes
over time).

**Q8. (Hosted only) Where should it tell you when something breaks?**
A Slack or Discord webhook (recommended), or none. With none, problems such as
a rejected key or a used-up budget only show in the host's log. Email alerts
are possible too (see `.env.example`), but some hosts block outgoing email.

Then **repeat their choices back in a short list and ask for a yes** before
starting.

### Building the setup command

Every route uses one command, built from the answers:

```
spyfu-mcp-setup --target <local|railway|env-file> --budget <Q5> --country <Q6>
```

Add `--tools "<groups>"` only if they chose a subset in Q7. For hosted routes
add `--auth secret-url` or `--auth google --allowed-emails "<emails>"` (Q4), and
`--webhook` if they want webhook alerts (Q8).

The command checks the SpyFu key with SpyFu before saving anything. If SpyFu
refuses the key, nothing is saved and it says why.

---

### Route A: on your computer

**A1. Install `uv`** (a small tool that downloads and runs the server). First
check whether it is there:

```
uv --version
```

If that prints a version, skip ahead. Otherwise, on Windows (PowerShell):

```
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

On macOS or Linux:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then have them close and reopen the terminal.

**A2. Run setup.** The person runs this in their own terminal (fill in their
answers):

```
uvx --from https://github.com/sean-juan/spyfu-mcp/archive/refs/heads/main.zip spyfu-mcp-setup --target local --budget 40 --country US
```

It asks for the API ID and the Secret Key (hidden), checks them, and saves them
to a private file in their home folder (`.spyfu-mcp/settings.env`). Ask them
only whether it ended with "Saved to ...".

**A3. Add the server to their app.** The key is read from the saved file, so
none of these contain a secret.

*Claude desktop app:* Settings → Developer → Edit Config. Add this to the
file (inside the existing `mcpServers` section if there is one), save, then
quit and reopen the app:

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

*Claude Code:*

```
claude mcp add spyfu -- uvx --from https://github.com/sean-juan/spyfu-mcp/archive/refs/heads/main.zip spyfu-mcp
```

*Cursor:* the same JSON block as above, in `~/.cursor/mcp.json`.

If the app says it cannot find `uvx`, replace `"uvx"` with its full path. They
can find it with `where uvx` (Windows) or `which uvx` (macOS, Linux).

**A4.** Go to "Step 3: check that it works".

---

### Route B: hosted on Railway

**B1. Railway account and command-line tool.** They need an account at
<https://railway.com> and the Railway CLI
(<https://docs.railway.com/guides/cli>). If it is already installed, update it
first with `railway upgrade`; setup needs a recent version. Then:

```
railway login
```

**B2. Get the code.** With git:

```
git clone https://github.com/sean-juan/spyfu-mcp
```

Or download and unzip
`https://github.com/sean-juan/spyfu-mcp/archive/refs/heads/main.zip`. All later
commands run **inside that folder**.

**B3. Create the project and an empty service:**

```
railway init --name spyfu-mcp
```

```
railway add --service spyfu-mcp
```

**B4. Give it a public address** and note the address it prints (it ends in
`.up.railway.app`; this part is not secret):

```
railway domain --service spyfu-mcp --port 8000
```

**B5. (Google sign-in only) Create the OAuth client.** In the Google Cloud
console (<https://console.cloud.google.com/apis/credentials>): Create
credentials → OAuth client ID → Web application. Under "Authorized redirect
URIs" add the address from B4 followed by `/oauth2callback`. If Google asks
them to configure a consent screen first, choose "Internal" if their account
belongs to a Google Workspace organisation; otherwise "External", and add their
own email as a test user. Keep the page with the client ID and client secret
open, and do not send you either.

**B6. Run setup.** The person runs this in their own terminal, inside the
folder (it needs Python 3.9 or newer; `python3` on macOS and Linux):

```
python scripts/configure.py --target railway --auth secret-url --budget 40 --country US --webhook
```

It asks for the SpyFu values (and, for Google sign-in, the client ID and
secret), checks the SpyFu key, and stores everything as variables on the
Railway service. With a secret address, it ends by printing the part of the
connector address that comes after the public address. **They keep that to
themselves.** Ask only whether it ended with "Saved on the 'spyfu-mcp' Railway
service".

**B7. Add storage**, so the monthly spending total survives restarts:

```
railway volume --service spyfu-mcp add --mount-path /data
```

If that command fails, they can do the same in the Railway dashboard: open the
service, choose to attach a volume, and set the mount path to `/data`. (On
Windows, run this in PowerShell, not Git Bash, which rewrites `/data`.)

**B8. Deploy:**

```
railway up --service spyfu-mcp --ci
```

It builds for a few minutes. When it finishes, have them open the public
address from B4 followed by `/health` in a browser. They should see a line
starting `{"status":"ok"` with `"credentials_configured":true`.

**B9. Optional but recommended:** in the Railway dashboard, open the service's
Settings and set "Healthcheck Path" to `/health`, so a broken deploy never
replaces a working one.

**B10. Check the lock.** Have them open the public address followed by `/mcp`
in a browser. With a secret address they should see "Not Found"; with Google
sign-in, an "unauthorized" error. If they see anything else, stop and re-check
B6.

**B11. Connect their AI app.** In Claude (web or desktop): Settings →
Connectors (under Customize in some versions) → Add custom connector. Name: `SpyFu`. Address:
- secret address: the public address from B4, followed by the path that setup
  printed in B6 (it looks like `/<long random text>/mcp`). They assemble and
  paste it themselves.
- Google sign-in: the public address followed by `/mcp`; Claude then opens
  Google's sign-in page, and they sign in with an allowed account.

In ChatGPT (on the web): go to <https://chatgpt.com/plugins>, select the plus
button, then **Add custom MCP server**. Name it `SpyFu`. Under Connection, enter
the same address as the Server URL. For authentication choose **No
authentication** with a secret address, or **OAuth** with Google sign-in. Accept
the risk warning, select **Create as a plugin**, then install the plugin. A work
or school workspace may not allow custom MCP servers; then their admin has to
allow it.

In other apps (Cursor and so on), use the same address wherever the app asks
for a "remote MCP server" address.

**B12.** Go to "Step 3: check that it works".

---

### Route C: any other Docker host

This route is a general recipe. Say plainly that the authors have not tested
it on specific hosts, and that the host's own instructions take priority.

**C1.** Get the code (as in B2) and run, in their own terminal, inside the
folder:

```
python scripts/configure.py --target env-file --auth secret-url --budget 40 --country US
```

This writes a private `.env` file in the folder (git ignores it) and prints the
secret part of the connector address, which they keep to themselves.

**C2.** The host needs to: build the `Dockerfile` in this folder; pass the
variables from `.env` to the container (most hosts have a "secrets" or
"environment" page; never upload `.env` to a public place); keep one copy
running, not several; mount persistent storage at `/data`; send HTTPS traffic
to port 8000. On a machine with Docker, the equivalent is:

```
docker build -t spyfu-mcp .
```

```
docker run -d --name spyfu-mcp -p 8000:8000 --env-file .env -v spyfu-data:/data spyfu-mcp
```

The connector address must start with `https://`, so a server of their own
needs a reverse proxy or tunnel in front that provides HTTPS.

**C3.** For Google sign-in, also set `SPYFU_MCP_PUBLIC_URL` to the public
`https://` address, and add that address plus `/oauth2callback` as a redirect
URI on the OAuth client (see B5).

**C4.** Check `/health` and the lock as in B8 and B10, connect as in B11, then
go to Step 3.

---

### Step 3: check that it works

Have them start a **new chat** in the app they connected (in ChatGPT, type `@`
and pick SpyFu first), and ask:

> Use SpyFu to list the top 5 paid-search competitors of homedepot.com.

A working setup answers with five domains. This costs a fraction of a cent.
Then:

> How much has SpyFu cost so far this month?

This should show the running total, the monthly budget, and SpyFu's own usage
figures. If both work, setup is done.

Look at SpyFu's figures in that answer. If the plan name contains "Classic" or
the figures are in "units" rather than dollars, the plan has a monthly
allowance of rows, and the dollar cap does not protect it. Tell the person, and
have them run the setup command again with `--row-limit <their allowance>`
(the "baseUnits" figure).

Finish by telling them, in a few lines:
- where it runs and how it is locked;
- where the SpyFu key is stored (the private file in their home folder, or the
  host's variables) and that it is nowhere else;
- their monthly cap, and that each answer shows what it cost;
- that SpyFu's figures are estimates, and that SpyFu's terms limit passing its
  data on to other people, so they should check their plan before sharing
  SpyFu data with clients.

### When something goes wrong

| What they see | What it means | What to do |
|---|---|---|
| Setup says SpyFu "refused them (401)" | Wrong API ID or Secret Key, or the plan has no API access | Copy both again from <https://www.spyfu.com/account/api>; check the plan (Q1) |
| Setup says "Could not reach SpyFu" | No internet, or a firewall | Try again; try another network |
| `uv` or `uvx` "not found" after installing | The terminal was open during the install | Close and reopen the terminal |
| The app shows no SpyFu tools | The app was not restarted, or the config file has a typo | Quit and reopen the app; check the JSON has matching braces and commas |
| A tool says "no SpyFu API credentials yet" | The server cannot see the saved values | Local: run setup again. Hosted: check the variables exist on the host, then redeploy |
| A tool says "refused this server's API credentials" | The key was regenerated or the plan changed | Run setup again with the current values |
| A tool says the monthly budget or row allowance is used up | The cap from Q5 was reached | Wait for next month, or raise the cap (see below) |
| `/health` shows an error page or 502 (Railway) | The server did not start, or the port is wrong | Read the deploy log with `railway logs --service spyfu-mcp`; the `PORT` variable must be 8000, matching B4 |
| The log says "Refusing to start a network server that anyone could use" | Setup was not run for a hosted server | Run B6 (or C1) |
| Connector address gives "Not Found" in Claude | The secret part is missing or mistyped | Re-assemble it: public address + the path setup printed. Run setup again to see the path |
| Google sign-in says "redirect_uri_mismatch" | The redirect address on the OAuth client is not exact | It must be the public address + `/oauth2callback`, with `https://` and no trailing slash |
| Google sign-in works but tools say "only works for its owner's Google account" | They signed in with an account that is not on the list | Sign in with a listed account, or run setup again with `--allowed-emails` |

For anything else, ask for the exact message and the last lines of the server's
log (`railway logs --service spyfu-mcp` on Railway). If it looks like a bug in
this project, point them to <https://github.com/sean-juan/spyfu-mcp/issues> and
remind them to remove any secret from what they post.

### Changing things later

- **Budget, monthly row limit, country, tools, rows per call:** run the same setup command again with
  the new values (hosted: the host redeploys with the new variables). Then, in
  Claude, open the connector's menu and choose "Refresh tools list" if the tool
  groups changed, and start a new chat.
- **New SpyFu key:** run setup again.
- **New secret address:** on Railway, delete the `SPYFU_MCP_URL_SECRET`
  variable, run setup again, then replace the address in the AI app's connector.
- **Update to the latest version:** local: run `uv cache clean`, then quit and
  reopen the AI app, so `uvx` downloads the current code. Hosted: get
  the latest code (`git pull`, or download the zip again) and deploy again (B8).
- **Remove it:** delete the connector in the AI app. Local: delete the
  `.spyfu-mcp` folder in their home folder. Railway: delete the project in the
  dashboard.
