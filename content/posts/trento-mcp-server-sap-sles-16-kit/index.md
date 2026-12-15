---
title: "Ask Trento about your SAP landscape in plain English: the Trento MCP server with kit on SLES 16"
date: 2026-12-15T14:00:00Z
draft: false
tags: ["trento", "sap", "sles", "sles-for-sap", "mcp", "ai", "hana"]
summary: "Step by step: install the Trento MCP server as a systemd service on SLES, connect the kit AI agent to it from SLES 16.1 or a Mac, and ask Trento about HANA system replication, saptune, security updates and checks in plain English. Includes the two settings kit needs, what the agent can and cannot change, and how its answers compared with the Trento console."
images: ["og.jpg"]
---

![Illustration: "Ask Trento about your SAP landscape in plain English", the Trento MCP server with kit on SLES 16. The SUSE chameleon types a question into kit, mcp-server-trento offers 35 MCP tools, and Trento connects to SAP systems, HANA databases, Pacemaker clusters, saptune and security checks, hosts and the activity log](hero.jpg)

**TL;DR**

- Trento, the SUSE web console for SAP landscapes, has an MCP server (`mcp-server-trento`). It turns the parts of the Trento API that Trento marks for AI use into 35 tools an AI agent can call: hosts, Pacemaker clusters, SAP systems, HANA databases, checks, the activity log and software updates.
- `mcp-server-trento` is an RPM with a systemd service. SLES for SAP 16.0 and 16.1 ship it (version 1.2.0), and kit, the AI agent in the terminal, is in SLES 16.1. Nothing else is needed: no container platform, no extra web server.
- kit needs two settings: `STATELESS=true` on the MCP server and `noOAuth: true` in kit. With both, kit loads all 35 Trento tools (details in [Step 3](#step-3-configure-it) and [Step 5](#step-5-connect-kit)).
- With those settings, kit 0.107 from SLES 16.1 answered real questions against the public Trento demo: which SAP systems need attention, why HANA system replication fails for one SID, which hosts are not saptune compliant, and which security updates one host is missing. It also started a checks run, but only after I confirmed.
- kit works with the permissions of your Trento token. Of 123 Trento API operations, only the 34 that Trento tags for MCP become tools, and none of them can start or stop SAP systems, stop databases or reboot hosts.
- kit also runs on macOS. It can use the MCP server on SLES, or a local copy of SUSE's `mcp-server-trento` container image. On a Mac, do not use port 5000: AirPlay Receiver already listens there (see [Use kit on a Mac](#use-kit-on-a-mac)).
- I compared every answer with the Trento console and the API. Trento's data was correct every time. In three places the language model's summary needed a correction, and the Trento console showed the right value right away (see [Step 7](#step-7-compare-the-answers-with-the-trento-console)).

In the [earlier post about MCP servers on SLES 16.1](/posts/mcp-servers-sles-16-1-kit/) I connected kit to systemd, snapper, the SUSE documentation, Rancher and Multi-Linux Manager. This post adds Trento, step by step, for people who look after SAP systems on SLES every day. You need root on one SLES server and a login to a Trento Server; everything else is a package and two small text files.

I used the public Trento demo at [demo.trento-project.io](https://demo.trento-project.io/) (user `demo`, password `demopass`), so you can repeat every step without your own SAP landscape.

![Trento web console, "At a glance" page: global health shows 0 passing, 1 warning and 5 critical, with six SAP systems NW1, NW2, NWD, NWJ, NWP and NWQ and a health icon for their application instances, cluster, database and hosts](trento-dashboard.jpg)

## What you need

| Item | Used here |
|---|---|
| A Trento Server, version 3.x, that you can log in to | Public Trento demo, Trento 3.2.1 |
| A SLES for SAP 16.x or SLES 16.1 server for the MCP server and kit | SLES 16.1 VM, 2 vCPU, 6 GiB RAM, registered |
| An AI model with tool calling, through an OpenAI-compatible endpoint | GLM-5.3-flash behind a LiteLLM gateway in my lab |

| Component | Version |
|---|---|
| mcp-server-trento | 1.2.0 (`1.2.0+git.9.1796648744.6b5df49`) |
| kit | 0.107.0 (SLES 16.1 package) |
| Trento Server (demo) | 3.2.1, checks 1.4.0, Wanda 2.2.1 |

Two words that appear in every step:

- **MCP** (Model Context Protocol) is an open standard that lets an AI agent call "tools" on other systems. A tool is one action, for example "list the Pacemaker clusters".
- **MCP server** is the small program that offers those tools. `mcp-server-trento` reads the Trento API description and offers each tagged API call as a tool.

## How the pieces connect

![Diagram: on the SLES server, kit talks MCP to mcp-server-trento (a systemd service on port 5000, started with --stateless) and sends the Trento token; mcp-server-trento calls the Trento Server REST API over HTTPS; the language model only reads the question and the tool results and never connects to Trento](trento-mcp-flow.svg)

- You type a question into kit.
- kit sends the question and the list of Trento tools to the model, which picks the tools to call.
- kit calls those tools on `mcp-server-trento`, and sends your Trento personal access token with each call.
- `mcp-server-trento` calls the Trento API with your token, so Trento applies your user's permissions.
- kit gives the results back to the model, which writes the answer.

The Trento agents on your SAP hosts are not involved and nothing changes on them.

## Step 1: Create a Trento personal access token

The MCP server does not log in with a user name and password. Each request carries a personal access token (PAT) instead.

1. Log in to the Trento web console.
2. Open the user menu (top right) and select **Profile**.
3. Scroll to **Personal Access Tokens** and click **Generate Token**.
4. Enter a name that says where the token is used, and pick an expiration date.

![Trento "Generate Personal Access Token" dialog: name kit-sles-mcp, Never Expires switched off, key expiration 1 month, "Key will expire 15 Jan 2027"](trento-generate-token.jpg)

5. Copy the token now. Trento shows it only once.

![Trento "Generated Token" dialog with the warning "Copy this token. This will not be shown again." and the token value blurred](trento-token-created.jpg)

Store the token in a file that only your user can read. I used the same user as in the earlier post, `demo-admin`:

```console
umask 077
mkdir -p ~/.config
vi ~/.config/trento-pat        # paste the token, save
```

> [!IMPORTANT] Token = your permissions
> A personal access token can do everything the user who created it can do in Trento. For an AI agent, create a separate Trento user with only the abilities it needs, and create the token as that user. See [What the agent can change](#what-the-agent-can-change).

## Step 2: Install the Trento MCP server

On SLES for SAP 16.0 or 16.1, the package comes from the SLES for SAP product repositories:

```console
sudo zypper install mcp-server-trento
```

My lab VM runs plain SLES 16.1, which does not include the SAP packages. I installed the same build (`1.2.0+git.9`) from the Trento project on the openSUSE Build Service instead. Use this only for a test system:

```console
R=https://download.opensuse.org/repositories/devel:/sap:/trento:/factory
sudo zypper addrepo -f $R/SLES16-Main/devel:sap:trento:factory.repo
sudo zypper --gpg-auto-import-keys \
  refresh devel_sap_trento_factory
sudo zypper install mcp-server-trento
```

`zypper` installs one program, one systemd unit and an example configuration file:

```console
$ rpm -ql mcp-server-trento | grep -v -E "/docs/|licenses"
/etc/trento
/etc/trento/mcp-server-trento.example
/usr/bin/mcp-server-trento
/usr/lib/systemd/system/mcp-server-trento.service
/usr/sbin/rcmcp-server-trento
/usr/share/doc/packages/mcp-server-trento
/usr/share/doc/packages/mcp-server-trento/README.adoc
/usr/share/doc/packages/mcp-server-trento/docs
```

In this package, the example configuration file is `/etc/trento/mcp-server-trento.example`.

`mcp-server-trento --help` lists every option. Every option except `--config` can also be set in the configuration file, as `NAME=value` with the long option name in capitals and `_` instead of `-` (for example `--trento-url` becomes `TRENTO_URL`):

| Option | Default | What it does |
|---|---|---|
| `-u`, `--trento-url` | empty | Web address of the Trento Server |
| `-P`, `--oas-path` | empty | Files or URLs of the Trento API description. Empty means: find them from `--trento-url` |
| `-A`, `--autodiscovery-paths` | `/api/all/openapi`, `/wanda/api/all/openapi` | Where to look for the API description on the Trento Server |
| `-f`, `--tag-filter` | `MCP` | Turn only API operations with one of these tags into tools |
| `-s`, `--stateless` | off | MCP protocol mode without sessions. Cannot be used with `--transport sse` |
| `-t`, `--transport` | `streamable` | `streamable` (HTTP) or `sse` |
| `-p`, `--port` | `5000` | Port for MCP clients |
| `-H`, `--header-name` | `Authorization` | HTTP header that carries the Trento token |
| `-d`, `--enable-health-check` | off | Start the health check web server |
| `-z`, `--health-port` | `8080` | Port of the health check web server |
| `-a`, `--health-api-path` | `/api/healthz` | Trento address that the health check calls |
| `-i`, `--insecure-skip-tls-verify` | off | Do not check the TLS certificate of the Trento Server |
| `-c`, `--config` | `/etc/trento/mcp-server-trento`, then `/usr/etc/trento/mcp-server-trento` | Configuration file |
| `-v`, `--verbosity` | `info` | Log level: `debug`, `info`, `warning` or `error` |

In the example file you find every setting except `STATELESS`; add that one yourself.

## Step 3: Configure it

`mcp-server-trento` reads `/etc/trento/mcp-server-trento`, one `KEY=value` per line. Do not copy the example file as it is: it sets `OAS_PATH` to two `localhost` addresses, which turns off the automatic discovery of the Trento API. Write a short file instead:

```console
sudo tee /etc/trento/mcp-server-trento >/dev/null <<'EOF'
# Trento Server that this MCP server reads (its web address)
TRENTO_URL=https://demo.trento-project.io
# Empty: find the API description from TRENTO_URL
OAS_PATH=
# Port for MCP clients (kit)
PORT=5000
# MCP protocol 2026-07-28 without sessions (needed by kit)
STATELESS=true
TRANSPORT=streamable
# Expose only the API operations that Trento tags for MCP
TAG_FILTER=MCP
# /livez and /readyz on 8081 (8080 is already used on this VM)
ENABLE_HEALTH_CHECK=true
HEALTH_PORT=8081
VERBOSITY=info
EOF
sudo chmod 600 /etc/trento/mcp-server-trento
```

| Setting | What it does |
|---|---|
| `TRENTO_URL` | Web address of your Trento Server, the same one you open in the browser |
| `OAS_PATH=` | Left empty, the server downloads the API description from `TRENTO_URL` (`/api/all/openapi` and `/wanda/api/all/openapi`) |
| `STATELESS=true` | Every request stands alone, with no session. **kit needs this.** |
| `TAG_FILTER=MCP` | Only API operations that Trento tags `MCP` become tools. Do not leave it empty: empty means every operation, including stop and reboot |
| `ENABLE_HEALTH_CHECK`, `HEALTH_PORT` | Small status web server for monitoring. Port 8080, the default, was already used on my VM |

> [!IMPORTANT] Set STATELESS=true for kit
> kit 0.107 (SLES 16.1), kit 0.148.1 and kit 0.149.0 (on my Mac) all work with `mcp-server-trento` in stateless mode and load all the tools. [Troubleshooting](#troubleshooting) lists the messages you see without it.

## Step 4: Start the service and check it

```console
sudo systemctl enable --now mcp-server-trento
systemctl --no-pager status mcp-server-trento
```

![Terminal: systemctl enable --now creates the symlink for mcp-server-trento.service; systemctl status shows the service loaded, enabled and active (running), main process /usr/bin/mcp-server-trento](mcp-start-status.svg)

In the journal, the server reports that it found both Trento APIs and created its tools:

```console
sudo journalctl -u mcp-server-trento --no-pager -o cat | tail -8
```

![Terminal: the journal of mcp-server-trento shows autodiscovery of the API descriptions on demo.trento-project.io, "has 36 registered tools", health checks for web-api, wanda-api and the MCP server, "the MCP server is listening server.address=:5000 server.transport=streamable" and the health check server on :8081](mcp-journal.svg)

Of the 36 registered tools in the log, kit loads 35.

Then ask the health endpoints. `python3 -m json.tool` only makes the reply easier to read:

```console
curl -s localhost:8081/livez | python3 -m json.tool
curl -s localhost:8081/readyz | python3 -m json.tool
```

![Terminal: /livez returns status up with version 1.2.0+git.9.1796648744.6b5df49; /readyz returns status down because the mcp-server check fails with "missing or invalid _meta field io.modelcontextprotocol/protocolVersion", while wanda-api and web-api are up](mcp-health.svg)

> [!NOTE] /readyz says "down" in stateless mode
> In stateless mode, `/readyz` of version 1.2.0 shows `mcp-server: down` even though the MCP server works normally, as the kit sessions below show. Its internal test message does not include a field that stateless mode expects. For monitoring, use `/livez`, and the `web-api` and `wanda-api` lines of `/readyz`, which test the connection to Trento.

`mcp-server-trento` listens on port 5000 on all network interfaces and uses plain HTTP. In this setup kit runs on the same server, so allow port 5000 in your firewall only for the hosts that need it. From other computers, connect through SSH, as in [Use kit on a Mac](#use-kit-on-a-mac).

## Step 5: Connect kit

kit is in the SLES 16.1 product repository (`sudo zypper install kit`). As `demo-admin`, create `~/.kit-trento.yml`:

```yaml
# I used openai/glm-5.3-flash; any OpenAI-compatible endpoint works
model: openai/<model-name>
provider-url: http://<llm-gateway>/v1
provider-api-key: "${env://LLM_KEY}"
# MCP tools only: no shell, no file editing
no-core-tools: true
no-skills: true
system-prompt: /home/demo-admin/.kit-trento-system.txt
mcpServers:
  trento:
    type: remote
    url: http://localhost:5000/mcp
    # the token below is the login; do not start OAuth
    noOAuth: true
    headers:
      - "Authorization: Bearer ${env://TRENTO_PAT}"
```

- `${env://NAME}` makes kit read the value from an environment variable, so no secret is written in the file.
- `noOAuth: true` is required. Without it, kit first tries to register itself with OAuth, and gets `dynamic client registration failed` before it ever sends the token.
- `no-core-tools: true` keeps the agent away from the shell. It can only use the Trento tools.

A system prompt tells the model how to behave. `~/.kit-trento-system.txt`:

```text
You are an assistant for SAP Basis and Linux administrators.
Use only the trento MCP tools: they read the Trento Server that
monitors the SAP landscape.
Always call the tools before you answer; never guess host names,
SIDs or check results.
Answer in plain English: start with the direct answer, then a short
table or list. Name the SID, host or cluster for every finding.
Tools that start a checks execution or send a test message change
things: describe what you will run and wait for the user to confirm
first.
```

Load the two secrets into the environment and ask a question:

```console
export LLM_KEY=$(cat ~/.config/llm-key)
export TRENTO_PAT=$(cat ~/.config/trento-pat)
kit --config ~/.kit-trento.yml --no-session \
  "What is the health of my SAP landscape?"
```

`--no-session` asks one question without saving a chat. Leave it out when you want to answer the agent afterwards with `kit -c`.

### What the 35 tools cover

| Area | Tools |
|---|---|
| Landscape | `HealthOverview_overview`, `SapSystem_list`, `Database_list_databases`, `Cluster_list`, `Host_list` |
| Host details | `Host_query_metrics` (Prometheus query for one host), `Prometheus_targets`, `Prometheus_exporters_status` |
| Checks | `Catalog_catalog`, `Catalog_selectable_checks`, `Execution_index`, `Execution_last`, `Execution_show`, `Cluster_request_checks_execution`, `Host_request_checks_execution` |
| Software updates (through SUSE Multi-Linux Manager) | `Smlm_software_updates`, `Smlm_patches_for_packages`, `Smlm_errata_details` |
| Activity and operations | `ActivityLog_get_activity_log`, `Operation_index`, `Operation_show` |
| Settings (read) | `Settings_get_activity_log_settings`, `Settings_get_alerting_settings`, `Settings_get_api_key_settings`, `Settings_get_checks_frequency_settings`, `Settings_get_public_keys`, `Settings_get_smlm_settings` |
| Settings (tests) | `Settings_test_alerting_settings` (sends a test email), `Settings_test_smlm_settings` |
| Users and platform | `Users_index`, `Users_show`, `Profile_show`, `Ability_index`, `About_info`, `info` |

## Step 6: Ask questions

Below are real kit 0.107 sessions on the SLES 16.1 VM. To keep the images readable, I shortened the raw API replies that kit prints after each tool call (they end with "…"); every other line is as kit printed it. On the VM each answer took between 67 seconds and 7 minutes; several runs shared one model server in my lab, which made them slower.

### Which SAP systems need attention?

![Terminal output of kit on SLES 16.1: kit calls HealthOverview_overview, SapSystem_list, Cluster_list and Host_list, then answers that all six SAP systems are running but none is fully healthy, ranks NWD first because HANA system replication for its database HDD is in SFAIL with site NBG failed, then NWP, NW1/NW2, NWQ and NWJ for saptune and check problems, lists other clusters (TG5, H3S, HDC, HN9) and recommends next steps, and offers to start a checks run after confirmation](kit-trento-landscape.svg)

Four tool calls replaced a tour through the dashboard, the cluster pages and the host pages. kit's answer names the systems and the reason for each, and it ends by offering to start checks instead of starting them.

### Why does HANA system replication fail?

![Terminal output of kit on SLES 16.1: for SID HDD, kit finds cluster hana_cluster_1, reads the last checks execution, and explains that site NBG (vmhdbdev01) is Failed with secondary sync state SFAIL while site WDF (vmhdbdev02) is the primary, that the cluster is in S_TRANSITION_ENGINE, that the last execution had 31 critical, 16 passing and 1 warning](kit-trento-replication.svg)

Same facts in the Trento console:

![Trento cluster page for hana_cluster_1: state Transition Engine, SID HDD, HANA secondary sync state SFAIL, check results 16 passing, 1 warning, 31 critical; site NBG marked FAILED with host vmhdbdev01, site WDF marked PRIMARY with host vmhdbdev02](trento-cluster-hdd.jpg)

### Which hosts are not saptune compliant?

I asked this one from my Mac, with the wrapper from the [kit-lab post](/posts/kit-lab-one-command-for-mcp-servers/) and the same MCP server on the VM. kit listed nine hosts as "not compliant" (hana1 and hana2 for TG5, vmhdbcost02 for HDC/QAS, vmnwhso01 and vmnwhso02 for NW1/NW2, vmnwprd01 to vmnwprd04 for NWP), the "not tuned" hosts, and the hosts that report no saptune data. Trento's API returns exactly the same nine and the same twelve compliant hosts.

![Trento host page for vmnwprd01: agent and node exporter reporting; the Saptune Summary card, highlighted, shows package 3.1.0, configured version 3 and tuning "Not compliant"](trento-host-saptune.jpg)

### Which security updates is a host missing?

![Terminal output of kit on SLES 16.1: kit looks up host vmhdbdev01, calls Smlm_software_updates and Smlm_errata_details, and reports one pending security advisory SUSE-15-SP4-2024-619 (java-1_8_0-ibm, CVE-2023-2137), one bugfix advisory and two upgradable packages](kit-trento-updates.svg)

Software updates come from SUSE Multi-Linux Manager through Trento. In a real landscape the same three tool calls give you the advisory and CVE list for any host without opening Multi-Linux Manager.

### Run the checks, after a confirmation

My system prompt says that tools which start something must wait for a "yes". kit found the cluster, described what it would run and stopped:

![Terminal output of kit on SLES 16.1: asked to run the selected checks on the HANA cluster of SID HDD, kit finds hana_cluster_1 with 48 selected checks on vmhdbdev01 and vmhdbdev02, explains what the checks execution will do, warns that the cluster is in transition and replication is in SFAIL, and asks "Shall I go ahead and start the checks execution?"](kit-trento-run-checks-plan.svg)

`kit -c` continues the last chat in the current folder, so the answer goes to the same conversation:

![Terminal output of kit -c "Yes, start it.": kit calls Cluster_request_checks_execution (HTTP 202), then Execution_last, and reports that the run finished at 15:04:32 UTC with result critical: 16 passing, 1 warning, 31 critical and lists the critical checks by ID, among them 553B8A, AE0C6C, 481552 and C620DC](kit-trento-run-checks-yes.svg)

Same run in the Trento console, with the corosync `expected_votes` check that kit called out:

![Trento "Checks Results for cluster hana_cluster_1" page, Corosync section: check C620DC "Corosync expected_votes is set to expected value" is highlighted with a critical result, the other corosync checks pass](trento-check-results.jpg)

> [!TIP] Instructions are not permissions
> My system prompt asks the model to wait for a confirmation, and it did. A prompt is still only an instruction. What really limits the agent is the token's Trento permissions and `TAG_FILTER=MCP`.

## Step 7: Compare the answers with the Trento console

Trento gives the agent exact data; the language model then writes the summary. Like a summary from a colleague, it is a good idea to compare it with the source before you act on it. I compared each answer with the Trento console and the API:

| What kit said | Compared with | Result |
|---|---|---|
| HDD replication `SFAIL`, site NBG failed, WDF primary | Cluster page, `/api/v2/clusters` | Correct |
| 9 hosts not saptune compliant, 12 compliant | `/api/v1/hosts` | Correct, same host names |
| Trento 3.2.1, 8 HANA clusters (kit on the Mac, below) | About page, `/api/v2/clusters` | Correct |
| "TG5 data is stale since 2026-12-13" | `/api/v2/clusters` | Correct |
| "four of which are currently in critical health" (kit on the Mac) | `/api/v2/clusters` | Model's count needed a fix: Trento shows six critical clusters, and the table in the same answer lists all six correctly |
| "vmhdbdev01 has an active subscription until Oct 2026, so patching is supported" | `/api/v1/hosts` | Model's conclusion needed a fix: Trento shows the subscription as `ACTIVE` with an expiry date of 2026-10-18, which has passed |
| Activity log: "newest entries are from October and November" | Activity log page and API | Model's conclusion needed a fix: the newest entries were from 2026-12-13. kit asked for `last=20`, which returns the oldest entries; `first=20` returns the newest. Its main answer, "nothing in the last 24 hours", was correct |

![Terminal output of kit on SLES 16.1 for "Summarize the Trento activity log for the last 24 hours": kit makes four activity log and settings calls, answers that the last 24 hours are empty and that the most recent entries are from October and November 2026](kit-trento-activity.svg)

In every case, Trento's own data was right, and one click in the console confirmed or corrected the summary. A precise question also helps: name the SID, host or time range, and the model makes fewer assumptions.

## What the agent can change

With `TAG_FILTER=MCP`, kit gets only the operations that Trento marks for AI use. I counted them in the demo's API description:

| | Count |
|---|---|
| Trento API operations (web + Wanda) | 123 |
| Tagged `MCP`, offered as tools | 34 (+ `info`) |
| Write operations without the `MCP` tag, never offered | 72 |

Not offered, among others: `sap_system_start`/`sap_system_stop`, `database_start`/`database_stop`, `sap_instance_start`/`sap_instance_stop`, host `reboot`, `saptune_solution_apply`/`saptune_solution_change`, `cluster_maintenance_change` and `pacemaker_enable`/`pacemaker_disable`.

Tools that do something:

- `Cluster_request_checks_execution` and `Host_request_checks_execution`: start a checks run.
- `Settings_test_alerting_settings`: sends a test email.
- `Settings_test_smlm_settings`: tests the connection to Multi-Linux Manager.

Trento records these actions under the token's user. In my test, the checks run that kit started appears in the activity log as `cluster_checks_execution_request` by user `demo` at 15:04:29 UTC, the same as a click in the console.

Other points from the test:

- `Settings_get_smlm_settings` returns the Multi-Linux Manager URL and user name, not the password.
- `mcp-server-trento` marks every tool, even the read-only list calls, as "not read-only" (`readOnlyHint: false`), so control what the agent can do with Trento user abilities and `TAG_FILTER`, not with an MCP client's read-only filter.
- On the Trento side, each user has a set of abilities. On the demo, user `demo` has five: `all:cluster_checks_execution`, `all:host_checks_execution`, `all:cluster_checks_selection`, `all:host_checks_selection` and `all:checks_customization`. A dedicated Trento user for the agent with only the abilities you want, and a token with an expiration date, is the simplest way to limit it.

## Troubleshooting

| What you see | Cause and fix |
|---|---|
| `OAuth authorization failed: oauth flow: dynamic client registration failed: registration request failed with status 500` | kit tried OAuth before sending your token. Add `noOAuth: true` to the server in the kit file |
| kit 0.107: `failed to list tools: unsupported protocol version: "2026-07-28"` | The MCP server runs in the default (session) mode. Set `STATELESS=true` and restart the service |
| kit 0.148.1: `server/discover result lists no modern version this client supports: [2025-11-25 2025-06-18 2025-03-26 2024-11-05]` | Same cause from the other side: newer kit asks for the 2026-07-28 protocol, the server in session mode does not offer it, and kit does not fall back. Set `STATELESS=true` |
| Answer sounds made up, or kit says it has no Trento tools | A tool server did not load. Run the same command with `--debug` and look for `Failed to load MCP server` |
| `/readyz` reports `mcp-server: down` | Expected with 1.2.0 in stateless mode (see Step 4). Check `web-api` and `wanda-api`, or use `/livez` |
| You copied the example file and the server does not find the Trento API | Its `OAS_PATH` points at two `localhost` addresses, and the server only uses autodiscovery when `OAS_PATH` is empty. Leave it empty so the server reads the API description from `TRENTO_URL` |
| On a Mac: `server returned 4xx for initialize POST, likely a legacy SSE server` | Something else answers on that port, usually AirPlay Receiver on port 5000. Use another port (see [Use kit on a Mac](#use-kit-on-a-mac)) |
| Health check port 8080 is already taken by another service (nginx on my VM) | Set `HEALTH_PORT` to a free port |

> [!CAUTION] --debug prints your token
> `kit --debug` prints the headers of every MCP server, including `Authorization: Bearer trento_pat_…`, in clear text. Never paste that output into a ticket or a chat.

## Use kit on a Mac

kit also has release builds for macOS (Apple silicon and Intel), Linux and Windows. On a Mac there are two ways to reach Trento:

| Setup | Runs on the Mac | Good for |
|---|---|---|
| Mac to the SLES server | kit | Daily use, with the MCP server from Steps 2 to 4 |
| Everything on the Mac | kit and SUSE's `mcp-server-trento` container image | Trying it out before you change a server |

### Install kit

kit's install script downloads the release for your Mac, checks its checksum and copies `kit` into a folder of your choice:

```console
curl -fsSL -o /tmp/kit-install.sh \
  https://raw.githubusercontent.com/mark3labs/kit/master/install.sh
bash /tmp/kit-install.sh --bin-dir ~/.local/bin --version v0.149.0
export PATH="$HOME/.local/bin:$PATH"     # add this line to ~/.zshrc
kit --version
```

```text
kit version 0.149.0
```

Without `--version`, the script asks the GitHub API for the newest release. GitHub allows 60 of these calls per hour from one address without a login; after that the script stops with `Could not determine latest release`. Give the version and it works.

Create the kit file and the system prompt the same way as in [Step 5](#step-5-connect-kit). Only two lines change on the Mac: `system-prompt:` points to the file in your Mac home folder, and `url:` points to the MCP server.

### Mac to the SLES server

`mcp-server-trento` sends nothing encrypted, and the Trento token travels in every request. Use an SSH tunnel so that the token never crosses the network in clear text:

```console
ssh -f -N -L 5101:localhost:5000 <you>@<sles-server>
```

`ssh` now forwards port 5101 on the Mac to port 5000 on the SLES server. In the kit file, set:

```yaml
    url: http://localhost:5101/mcp
```

I tested this with kit 0.149.0 on the Mac, and kit 0.148.1 without the tunnel through [kit-lab](/posts/kit-lab-one-command-for-mcp-servers/) (the saptune question above). kit-lab is my small wrapper that keeps one kit profile per system and loads the secrets, so the question becomes:

```console
kit-lab trento "Which hosts are not saptune compliant?"
```

### Everything on the Mac

SUSE publishes `mcp-server-trento` as a container image on `registry.suse.com`. You need a container engine on the Mac; I used Rancher Desktop, which provides the `docker` command:

```console
docker run -d --name mcp-server-trento \
  -p 127.0.0.1:5100:5000 \
  registry.suse.com/trento/mcp-server-trento:1.2.0 \
  --trento-url https://demo.trento-project.io --stateless
docker logs mcp-server-trento
```

- `--stateless` is the same setting as `STATELESS=true` in Step 3.
- `-p 127.0.0.1:5100:5000` makes the server reachable from the Mac only, on port 5100.
- SUSE builds this image only for x86-64 (`linux/amd64`). On a Mac with Apple silicon, `docker` prints a platform warning and runs it emulated. It worked without problems in my test; the log showed `36 registered tools`, as on SLES.

In the kit file, set:

```yaml
    url: http://localhost:5100/mcp
```

> [!CAUTION] Do not use port 5000 on a Mac
> macOS AirPlay Receiver listens on port 5000 and answers `403 Forbidden` (`Server: AirTunes`). kit then says `Failed to load MCP server 'trento' … server returned 4xx for initialize POST, likely a legacy SSE server`, and the model answers anyway, without tools: in my test it made up a Trento version and two clusters that do not exist. Publish the container on another port, or turn off **AirPlay Receiver** in System Settings, General, AirDrop & Handoff.

A real answer from kit 0.149.0 on the Mac, with the container on port 5100. It took 97 seconds:

![Terminal output of kit 0.149.0 on macOS: kit calls Trento About_info and the cluster list, answers that Trento runs version 3.2.1 and monitors 8 HANA clusters, and shows a table: hacluster (TG5, stale data), hana_angi (HN9), hana_cluster_1 (HDD, replication SFAIL), hana_cluster_2 (HDQ), hana_cost_opt (HDC) and hana_diskless_sbd (H3S) critical, hana_cluster_3 (HDP) and hana_scale_out_cluster (H4P) passing; the first sentence says four are critical](kit-mac-clusters.svg)

Its table matches Trento exactly. Only the first sentence counts four critical clusters instead of the six in the table, a small slip of the model that [Step 7](#step-7-compare-the-answers-with-the-trento-console) shows how to catch.

## Takeaways

- The Trento MCP server is a plain RPM and systemd service on SLES for SAP 16. For an SAP Basis or Linux team, it fits the way they already run software: `zypper`, `/etc`, `systemctl`, `journalctl`.
- kit needs `STATELESS=true` on the server and `noOAuth: true` in its file. With both, the kit package in SLES 16.1 works without changes.
- Speed is the useful part: one question collects what normally takes a dozen pages in the console. kit found the HANA replication failure and the saptune problems on its own.
- Trento's data was right in every comparison. Read the model's summary as a first draft: in three places one click in the Trento console gave the exact value.
- `TAG_FILTER=MCP` keeps start, stop and reboot operations away from the agent. Keep it, and give the agent its own Trento user and an expiring token.

Related posts:

- [Set up SUSE MCP servers with kit on SLES 16.1](/posts/mcp-servers-sles-16-1-kit/): systemd, snapper, SUSEConnect, SUSE documentation, Rancher, Multi-Linux Manager and Observability on the same VM.
- [kit-lab: one command for all my MCP servers](/posts/kit-lab-one-command-for-mcp-servers/): the wrapper I use to run every profile, including `trento`, from a Mac.
