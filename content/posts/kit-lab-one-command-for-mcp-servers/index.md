---
title: "kit-lab: one command for all my MCP servers"
date: 2026-12-15T13:00:00Z
draft: false
tags: ["mcp", "kit", "ai", "sles", "trento", "rancher", "zsh"]
summary: "kit-lab is a small zsh wrapper around the kit AI agent: one named profile per MCP setup, secrets loaded only when a profile needs them, one chat history per profile, a health check, and a tool lister that needs no model. Why I wrote it, what each command does, real output, and the files to download."
images: ["og.jpg"]
---

![Illustration: "kit-lab, one command for all my MCP servers". On the left, --config paths and export lines are crossed out; in the middle, the SUSE chameleon plugs one kit-lab command into MCP servers for Trento, Rancher, Liz, Multi-Linux Manager, SUSE documentation, systemd and snapper, SUSEConnect and Observability, on a Mac or SLES 16.1](hero.jpg)

**TL;DR**

- [kit](https://github.com/mark3labs/kit) is a command-line AI agent that calls MCP tools. It is in SLES 16.1, and I use it on SLES and on my Mac with nine profiles: systemd/snapper/SUSEConnect, SUSE documentation, Rancher, Rancher's AI assistant Liz, Multi-Linux Manager, Observability and [Trento](/posts/trento-mcp-server-sap-sles-16-kit/), some of them with a second, limited account.
- Plain kit needs a long command for each of them: `--config` with a full path, two to four secrets exported from files, and the right folder so that `kit -c` continues the right chat. I made mistakes with all three.
- `kit-lab <profile> "question"` does all of that. `kit-lab trento "Which hosts are not saptune compliant?"` is the whole command.
- Version 2 adds `kit-lab tools <profile>` (list the tools of any MCP server without a model), `kit-lab check` (exit code 1 when something is down), `kit-lab new`, zsh completion, and one settings file instead of addresses copied into every profile.
- It is one zsh script of about 200 lines plus a small Python tool lister. Download links are at the end of this post; no repository needed.

In the [SLES 16.1 MCP post](/posts/mcp-servers-sles-16-1-kit/) I set up one kit configuration file per MCP server. After a few days of demos I had nine of them, and running them by hand had become the slowest part. kit-lab is the wrapper I wrote for that, and this post explains how it works, so you can copy the idea or the script.

## Why a wrapper

This is what one question to Trento looks like with plain kit:

```console
export LLM_KEY=$(cat ~/.config/kit-lab/llm-key.txt)
export TRENTO_PAT=$(cat ~/.config/kit-lab/trento-pat.txt)
mkdir -p ~/kit-lab/sessions/trento && cd ~/kit-lab/sessions/trento
kit --config ~/kit-lab/profiles/trento.yml \
  "Which hosts are not saptune compliant?"
```

And with kit-lab:

```console
kit-lab trento "Which hosts are not saptune compliant?"
```

Problems the wrapper solves:

| Problem with plain kit | What kit-lab does |
|---|---|
| Every question needs `--config <full path to the profile>`. kit reads `~/.kit.yml` by default, and one default file cannot hold nine setups with different accounts | First word = profile name. `kit-lab list` shows the names |
| Secrets must be in environment variables before kit starts (`${env://NAME}` in the file). Exporting all of them for every run leaks tokens to servers that do not need them; forgetting one gives `required environment variable TRENTO_PAT not set` | Reads the profile, finds the `${env://NAME}` values it uses, and loads only those from their files. A missing file gives a clear message |
| `kit -c` continues "the most recent session for the current directory". Run Rancher and Trento from the same folder, and `-c "Yes, apply it."` can answer the wrong agent | Each profile runs in its own folder under `sessions/`, so `-c` always continues the same topic |
| Model name and gateway address are copied into every file. Changing the model means editing nine files | `kit-lab.conf` holds them once; profiles use `${env://KIT_LAB_MODEL}` and `${env://KIT_LAB_LLM_URL}` |
| Before a demo there is no quick way to see if the model, the VM, the containers and the tokens are fine | `kit-lab check` tests each one and exits with 1 when something is down |
| kit has no command to show which tools a server offers | `kit-lab tools <profile>` connects to each MCP server of the profile and lists its tools, without a model |
| Rancher's Liz works for minutes and kit shows nothing meanwhile | For the `liz` profiles, kit-lab prints Liz's progress lines while it works |

## What it looks like

`kit-lab --help` lists every command. At the end, it lists the profiles, taken from the profile files themselves:

![Terminal output of kit-lab --help: version 2.1.1 with the model name, usage lines for asking, chatting, continuing with -c and picking an older chat, the commands list, help, tools, check, new, renew-token, completion and version, kit options such as --no-session, --json, --debug and -m, tips, and the nine profiles docs, liz, liz-demo, mlm, obs, rancher, rancher-demo, sles and trento with one-line descriptions](kit-lab-help.svg)

`kit-lab help <profile>` shows example questions for one profile:

![Terminal output of kit-lab help trento: the profile description "Trento (SAP landscape): hosts, clusters, SAP systems, checks" and five example commands, from "Which SAP systems need attention?" to running checks and confirming with -c](kit-lab-help-trento.svg)

### Ask a question

Below is a real run from my Mac against the Trento MCP server on a SLES 16.1 VM. I shortened the raw API replies that kit prints after each tool call (they end with "…"); everything else is as printed:

![Terminal output of kit-lab trento on a Mac: kit calls Host_list, SapSystem_list, Database_list_databases and Cluster_list, then answers that nine hosts are not saptune compliant and groups them by SAP system (TG5, HDC/QAS, NW1, NW2, NWP), lists the "not tuned" hosts and the hosts without saptune data, names the compliant hosts, and offers to start a checks run after confirmation](kit-lab-trento-saptune.svg)

`--no-session` asked one question without saving the chat. Without it, kit saves the chat in the profile's folder, and you answer the agent with `-c`:

```console
kit-lab trento "Run the selected checks on the HANA cluster of SID HDD."
kit-lab trento -c "Yes, run them."
```

### Check everything before a demo

![Terminal output of kit-lab check: model gateway up, model up (glm-5.3-flash), SLES VM (ssh) up, docker up, your token valid, demo token valid, Trento token valid, Trento MCP up](kit-lab-check.svg)

When something is down, the line says what to do and the exit code is 1, so a script can stop. For this run I pointed the Trento MCP address at a port where nothing listens:

![Terminal output of kit-lab check with KIT_LAB_TRENTO_MCP set to an unused port: all lines up except "Trento MCP: DOWN (HTTP 000; systemctl status mcp-server-trento)", followed by "exit code: 1"](kit-lab-check-down.svg)

Two lines are built in (model gateway and model); the others come from small scripts in `check.d/`, one per service, each printing `label|status`. The Trento one:

```zsh
#!/bin/zsh
# Trento token and the Trento MCP server (profile trento)
bad=0; f=${KIT_LAB_SECRETS[TRENTO_PAT]}
url=$KIT_LAB_TRENTO_URL/api/v1/profile
if [ -s "$f" ]; then
  code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' \
    -H "Authorization: Bearer $(<$f)" "$url")
  if [ "$code" = 200 ]; then echo "Trento token|valid"
  else
    echo "Trento token|HTTP $code (Trento > Profile > Access Tokens)"
    bad=1
  fi
else echo "Trento token|none ($f)"; bad=1; fi

ping='{"jsonrpc":"2.0","id":1,"method":"ping"}'
code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -X POST \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d "$ping" $KIT_LAB_TRENTO_MCP)
if [[ $code == (200|400) ]]; then echo "Trento MCP|up ($KIT_LAB_TRENTO_MCP)"
else
  echo "Trento MCP|DOWN (HTTP $code; systemctl status mcp-server-trento)"
  bad=1
fi
exit $bad
```

### See which tools a profile offers

`kit-lab tools` starts or connects to every MCP server in the profile, lists its tools and stops. It works with local servers, servers started over SSH and remote HTTP servers, and it does not need the model:

![Terminal output of kit-lab tools trento: mcp-server-trento 1.2.0, 35 tools, from Ability_index and About_info to Users_show, each marked with an asterisk because the server does not mark any tool as read-only](kit-lab-tools-trento.svg)

![Terminal output of kit-lab tools sles: systemd, snapper and suseconnect servers started over SSH on the SLES 16.1 VM, each with its tool list, for example list_loaded_units, list_snapshots and RegistrationStatus](kit-lab-tools-sles.svg)

An asterisk means the server does not mark the tool as read-only. For Trento that is every tool, even the list calls, which is useful to know before you rely on an MCP client's "read-only" filter.

### Errors that say what to fix

```console
$ kit-lab trento "Which SAP systems need attention?"
kit-lab: profile 'trento' needs TRENTO_PAT
but ~/.config/kit-lab/trento-pat.txt is missing or empty
$ kit-lab nope
kit-lab: unknown profile 'nope'
profiles: docs liz liz-demo mlm obs rancher rancher-demo sles trento
```

### Add a profile

```console
$ kit-lab new sap-prod
created ~/claude/kit/profiles/sap-prod.yml and ~/claude/kit/prompts/sap-prod.txt
next: edit mcpServers in the profile, then run: kit-lab tools sap-prod
```

New profiles start with safe defaults: `no-core-tools: true` (MCP tools only, no shell), `no-skills: true`, the model settings from `kit-lab.conf`, and a commented example for a remote server with a token.

## How it is built

```text
~/kit-lab/                KIT_LAB_HOME: the folder above bin/
├── bin/kit-lab           the wrapper (linked into ~/.local/bin)
├── bin/mcp-tools.py      lists MCP tools for "kit-lab tools"
├── kit-lab.conf          model, gateway, URLs, files of the secrets
├── profiles/<name>.yml   one kit config per setup
├── prompts/<name>.txt    the system prompt of each profile
├── check.d/*             one health check per service
└── sessions/<name>/      chat history of each profile
```

kit-lab finds `KIT_LAB_HOME` from the path of its own script, so the link in `~/.local/bin` is enough.

A profile is a normal kit file with two kinds of comment lines on top. kit ignores comments; kit-lab reads them for `list` and `help`:

```yaml
# kit-lab: Trento (SAP landscape): hosts, clusters, SAP systems, checks
# example: kit-lab trento "Which SAP systems need attention?"
# example: kit-lab trento "Why is HANA system replication failing for SID HDD?"
system-prompt: /home/<you>/kit-lab/prompts/trento.txt
model: "${env://KIT_LAB_MODEL}"
provider-url: "${env://KIT_LAB_LLM_URL}"
provider-api-key: "${env://LLM_KEY}"
no-core-tools: true
no-skills: true
mcpServers:
  trento:
    type: remote
    url: "${env://KIT_LAB_TRENTO_MCP}"
    # the token below is the login; without noOAuth, kit tries OAuth and fails
    noOAuth: true
    headers:
      - "Authorization: Bearer ${env://TRENTO_PAT}"
```

`kit-lab.conf` is sourced by the script. Every value can be changed for one command from the environment, for example `KIT_LAB_MODEL=openai/gpt-oss-120b kit-lab docs "..."`:

```zsh
# provider/model, and the OpenAI-compatible endpoint
KIT_LAB_MODEL=${KIT_LAB_MODEL:-openai/<model-name>}
KIT_LAB_LLM_URL=${KIT_LAB_LLM_URL:-http://<llm-gateway>/v1}
# Trento web console / API, and mcp-server-trento with STATELESS=true
KIT_LAB_TRENTO_URL=${KIT_LAB_TRENTO_URL:-https://trento.example.com}
KIT_LAB_TRENTO_MCP=${KIT_LAB_TRENTO_MCP:-http://<sles-server>:5000/mcp}

# Secrets: environment variable -> file (mode 600).
# kit-lab exports only the ones a profile uses.
typeset -gA KIT_LAB_SECRETS=(
  LLM_KEY     ~/.config/kit-lab/llm-key.txt
  TRENTO_PAT  ~/.config/kit-lab/trento-pat.txt
)
```

Secret loading is the part I would copy into any wrapper. It reads the profile, skips comment lines, and exports only the variables the profile names:

```zsh
load_secrets() {
  local yml=$K/profiles/$1.yml name file
  local names=$(grep -v '^[[:space:]]*#' $yml | grep -o 'env://[A-Za-z0-9_]*')
  for name in ${(u)${(f)names//env:\/\//}}; do
    [[ $name == (KIT_LAB_*|LIZ_MCP_*) ]] && continue
    file=${KIT_LAB_SECRETS[$name]}
    if [ -z "$file" ]; then
      echo "kit-lab: profile '$1' uses \${env://$name}" >&2
      echo "but kit-lab.conf has no file for it" >&2; exit 1
    fi
    if [ ! -s "$file" ]; then
      echo "kit-lab: profile '$1' needs $name" >&2
      echo "but $file is missing or empty" >&2; exit 1
    fi
    export $name="$(<$file)"
  done
}
```

After that, the script changes to `sessions/<profile>/` and replaces itself with kit (`exec kit --config profiles/<profile>.yml "$@"`), so every kit option still works after the profile name.

## What changed in version 2

I rewrote version 1 after adding the Trento profile, because each new profile needed edits in three places.

| Version 1 | Version 2 |
|---|---|
| Descriptions and example questions in a `case` block inside the script | `# kit-lab:` and `# example:` lines in each profile |
| Gateway address and model copied into every profile | `kit-lab.conf`, used as `${env://KIT_LAB_...}` |
| All secrets exported for every profile | Only the secrets the profile uses; clear error if one is missing |
| `check` with fixed lines, exit code always 0 | Built-in model checks + `check.d/` scripts, exit code 1 when something is down |
| No way to list tools | `kit-lab tools <profile>` |
| Copy and edit an existing profile | `kit-lab new <name>` |
| — | `kit-lab completion` (zsh) and `kit-lab version` |

Testing the first draft of version 2 found two bugs, both mine and both fixed: the profile list failed when kit-lab ran outside its own folder, and the commented example in the `new` template counted as a required secret.

## Install it

1. Install kit. On SLES 16.1: `sudo zypper install kit`. On macOS or other Linux systems, use the install script from the [kit repository](https://github.com/mark3labs/kit).
2. Create the folders and download the files from this post:

```console
mkdir -p ~/kit-lab/{bin,profiles,prompts,check.d} ~/.config/kit-lab
cd ~/kit-lab
U=https://blog.5glinux.com/posts/kit-lab-one-command-for-mcp-servers
curl -fsSL -o bin/kit-lab $U/kit-lab
curl -fsSL -o bin/mcp-tools.py $U/mcp-tools.py
curl -fsSL -o kit-lab.conf $U/kit-lab.conf
curl -fsSL -o profiles/trento.yml $U/trento.yml
curl -fsSL -o prompts/trento.txt $U/trento.txt
curl -fsSL -o check.d/40-trento $U/check-trento
chmod +x bin/kit-lab check.d/40-trento
ln -s ~/kit-lab/bin/kit-lab ~/.local/bin/kit-lab
```

3. Edit `kit-lab.conf` (model, gateway, Trento addresses) and the `system-prompt:` path in `profiles/trento.yml`.
4. Put each secret in its file with mode 600, for example `~/.config/kit-lab/trento-pat.txt`.
5. Run `kit-lab check`, then `kit-lab tools trento`, then your first question.

Requirements: zsh, curl, Python 3, and [uv](https://docs.astral.sh/uv/) for `kit-lab tools` (it runs `mcp-tools.py` with PyYAML). Files to download:

- [kit-lab](kit-lab): the wrapper (zsh)
- [mcp-tools.py](mcp-tools.py): the tool lister
- [kit-lab.conf](kit-lab.conf): settings template
- [trento.yml](trento.yml) and [trento.txt](trento.txt): the Trento profile and its system prompt
- [check-trento](check-trento): the Trento health check for `check.d/`

> [!NOTE] Why not a repository
> kit-lab is one script that you will change for your own servers. Downloading six files is simpler than cloning, forking and keeping a fork in sync. If the script grows beyond that, it will get a repository.

## Takeaways

- A wrapper earns its place when the same three steps come before every command. For kit those were: pick the config file, load the secrets, go to the right folder.
- Load only the secrets a profile needs. It is two lines of zsh, and it keeps a Rancher token away from the Trento server.
- Keep one chat history per profile. `kit -c` is useful only when it continues the conversation you think it continues.
- A tool lister that needs no model is the fastest way to find out why an agent "has no tools": connect to the server, list the tools, see the error.

Related posts:

- [Ask Trento about your SAP landscape in plain English](/posts/trento-mcp-server-sap-sles-16-kit/): the Trento MCP server on SLES and the questions behind the `trento` profile.
- [Set up SUSE MCP servers with kit on SLES 16.1](/posts/mcp-servers-sles-16-1-kit/): the systemd, snapper, documentation, Rancher, Liz, Multi-Linux Manager and Observability setups behind the other profiles.
