---
title: "Set up SUSE MCP servers with kit on SLES 16.1: systemd, snapper, docs, Rancher, Multi-Linux Manager and Observability"
date: 2026-12-11
draft: false
tags: ["mcp", "sles", "rancher", "multi-linux-manager", "suse-observability", "ai", "selinux"]
summary: "Step-by-step commands to run kit, the MCP host in SLES 16.1, with the systemd, snapper, SUSEConnect, SUSE documentation, Rancher and Multi-Linux Manager MCP servers on one VM, each limited by polkit or RBAC. Adds a small MCP bridge to Rancher's AI assistant (Liz). Includes the SELinux fixes and a known issue with the Observability MCP server."
images: ["og.jpg"]
---

![SUSE MCP servers with kit on SLES 16.1: a SLES 16.1 VM runs kit with gpt-oss-120b, polkit and snapper, connected to the systemd, snapper, SUSEConnect, SUSE documentation, Rancher, Multi-Linux Manager and Observability MCP servers; Harvey the mascot in his miner's hard hat and safety gear stands next to the SUSE chameleon](hero.jpg)

**TL;DR**

- SLES 16.1 ships `kit` (an MCP host CLI) and MCP servers for systemd, snapper and SUSEConnect in the base product repository. Its journal helper (`gatekeeper`) is in SUSE Package Hub.
- I rebuilt the MCP demos from the [SUSE AI Factory video series](https://suse-ai-factory-videos.5glinux.com/) on a fresh SLES 16.1 VM: systemd + snapper + SUSEConnect, SUSE documentation, Rancher and Multi-Linux Manager all work with a local gpt-oss-120b model.
- Every change goes through the permissions of a real account: polkit for systemd, snapper's `ALLOW_USERS`, Rancher RBAC for the Rancher token, and a Multi-Linux Manager user limited to one system group. All three "not allowed" tests were refused.
- SELinux stays enforcing. Two fixes were needed, both for snapper: a mislabeled `/etc/sysconfig/snapper` in the Minimal VM image and a file context for `.snapshots` under `/srv`. Podman volume mounts need `:Z`.
- Rancher's AI assistant (Liz) has no MCP endpoint, so I wrote a small MCP bridge for its WebSocket API ([liz-mcp.py](liz-mcp.py)). kit can ask Liz's agents and approve Liz's planned changes from the terminal; the `liz-user` role and the user's normal RBAC limit what Liz may do.
- kit also runs on macOS. On a Mac, the documentation, Rancher, Liz and Multi-Linux Manager servers run locally, and kit starts the systemd, snapper and SUSEConnect servers on the SLES server over SSH (step 10).
- kit 0.107 cannot connect to the current SUSE Observability MCP server (`unsupported protocol version: "2026-07-28"`). Its setup is below; kit 0.148.1, the newest release, fails too. Use a different MCP client for that one until kit catches up.

> [!IMPORTANT] Update, 2026-12-15: Trento and kit-lab
> This post does not cover the Trento MCP server for SAP landscapes. It now has its own step-by-step post: [Ask Trento about your SAP landscape in plain English](/posts/trento-mcp-server-sap-sles-16-kit/). It includes the two settings kit needs for it (`STATELESS=true` on the server, `noOAuth: true` in kit). To run all of these setups with one short command, see [kit-lab: one command for all my MCP servers](/posts/kit-lab-one-command-for-mcp-servers/).

This post is a command reference. Each section adds one MCP server to the same VM, with the exact files I used and the output of a real run. Replace the `<placeholders>` with your own values.

## What you need

| Item | Used here |
|---|---|
| SLES 16.1 server or VM, registered | SLES 16.1 Minimal VM image, 2 vCPU, 6 GiB RAM, 30 GiB disk + 5 GiB disk for snapper |
| An OpenAI-compatible model endpoint with tool calling | gpt-oss-120b on llama.cpp behind a LiteLLM gateway (64k context) |
| Rancher (for the Rancher section) | Rancher v2.15 |
| SUSE Multi-Linux Manager (for the MLM section) | Multi-Linux Manager 5.2.1 with two SLES 16.1 clients |
| Rancher AI Assistant (for the Liz section) | `rancher-ai-agent` v1.1.0; GLM-5.3-flash as kit's model |
| SUSE Observability with the MCP server enabled (for the Observability section) | SUSE Observability SaaS tenant |

| Component | Version |
|---|---|
| kit | 0.107.0 (SLES 16.1 package) |
| mcp-server-systemd / gatekeeper | 0.3.4 |
| mcp-server-snapper | 0.3.0 |
| mcp-server-suseconnect | 1.23.0 |
| mcp-server-susedoc | 0.1.6 (GitHub release) |
| rancher-ai-mcp | built from `main`, 71 tools |
| Multi-Linux Manager MCP image | 0.6.3 (server 3.4.11) |

## Step 1: Register the system and install the packages

```console
sudo SUSEConnect -r <REGISTRATION_CODE>
sudo SUSEConnect -p PackageHub/16.1/x86_64
sudo zypper -n in kit kit-bash-completion \
  mcp-server-systemd mcp-server-systemd-gatekeeper \
  mcp-server-snapper mcp-server-suseconnect \
  podman polkit snapper nginx policycoreutils-python-utils git-core
sudo systemctl enable --now gatekeeper.socket
```

- `kit`, `mcp-server-systemd`, `mcp-server-snapper` and `mcp-server-suseconnect` come from `SLE-Product-SLES-16.1`.
- `mcp-server-systemd-gatekeeper` comes from Package Hub (`Backports-16.1`). It lets the systemd MCP server read the journal through polkit instead of adding the user to `systemd-journal`.
- Minimal VM images do not include `polkit`. Without it, the systemd MCP server cannot ask for authorization.

If your systems are managed by Multi-Linux Manager, you can register through it instead: the `SLE-Product-SLES-16.1` channel carries the same packages.

## Step 2: Create the user that runs the agent

kit and every stdio MCP server run as this user, never as root.

```console
sudo useradd -m -s /bin/bash demo-admin
```

## Step 3: Connect kit to a model

kit reads `~/.kit.yml` by default; `--config <file>` selects another file. I use one file per scenario so each agent only sees the tools it needs.

Every file in this post shares these settings:

```yaml
model: openai/<model-name>          # I used openai/gpt-oss-120b
provider-url: http://<llm-gateway>/v1    # any OpenAI-compatible endpoint
provider-api-key: <key>
no-core-tools: true                 # MCP tools only: no shell or file tools
system-prompt: /home/demo-admin/<prompt-file>.txt
```

`no-core-tools: true` matters: without it, kit also gives the model a shell and file editing, which would bypass every MCP permission in this post.

Useful flags:

| Flag | Use |
|---|---|
| `--config <file>` | Pick the config file |
| `--json` | Print the whole session (tool calls, results, answer) as JSON |
| `--no-session` | Do not save the session |
| `-c` | Continue the last session in this directory |

> [!NOTE] One prompt per request with gpt-oss on llama.cpp
> Continuing a session with `kit -c` failed with `Cannot determine type of 'item'` from llama.cpp, which rejected the previous turn's reasoning items. I sent each request as a complete prompt instead. Models with a larger context window and a different chat template may not have this problem.

### Helper: list a server's tools

This short script starts any stdio MCP server, lists its tools and exits. I used it to check each server before adding it to kit. Save it as `/usr/local/bin/mcp-list-tools` (mode 755):

```python
#!/usr/bin/env python3
"""List tools of a stdio MCP server: mcp-list-tools <cmd> [args...]"""
import json, subprocess, sys
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.DEVNULL, text=True)
def send(o): p.stdin.write(json.dumps(o) + "\n"); p.stdin.flush()
def recv(i):
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == i: return m
send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
      "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                 "clientInfo": {"name": "probe", "version": "1"}}})
print("server:", recv(1)["result"].get("serverInfo"))
send({"jsonrpc": "2.0", "method": "notifications/initialized"})
send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
for t in recv(2)["result"]["tools"]:
    desc = (t.get("description") or "").strip().splitlines()[0]
    print(f"{t['name']}: {desc[:100]}")
p.kill()
```

## Step 4: systemd, snapper and SUSEConnect MCP servers

Goal (from video 223): ask the agent why a service is down, let it fix it after a snapshot, and watch polkit refuse a change outside its rights.

### 4.1 Give snapper a Btrfs volume

snapper needs Btrfs. A default install from the SLES 16.1 ISO creates a Btrfs root with a `root` snapper config, so you can skip this step there. My Minimal VM image uses XFS for `/`, so I added a 5 GiB disk:

```console
sudo mkfs.btrfs -f -L srv /dev/vdc
echo 'LABEL=srv /srv btrfs defaults 0 0' | sudo tee -a /etc/fstab
sudo systemctl daemon-reload && sudo mount /srv && sudo restorecon -R /srv

# SELinux fix 1: the image labels this file etc_t; snapperd needs snapperd_conf_t
sudo restorecon -F /etc/sysconfig/snapper

# SELinux fix 2: policy labels .snapshots under / /home /opt /var /mnt, not /srv
sudo semanage fcontext -a -t snapperd_data_t '/srv/\.snapshots(/.*)?'

sudo snapper -c srv create-config /srv
sudo restorecon -R /srv/.snapshots
sudo snapper -c srv set-config ALLOW_USERS=demo-admin SYNC_ACL=yes
```

Without fix 1, `create-config` fails with `fopen '/etc/sysconfig/snapper' for writing failed, errno:13`. Without fix 2, every snapshot fails with `mkdir failed errno:13 (Permission denied)`. Both show up as `snapperd` denials in `/var/log/audit/audit.log`.

`ALLOW_USERS` lets `demo-admin` create snapshots through `snapperd` without root.

### 4.2 Stage a broken service

`demo-web` (nginx on port 8080) cannot start because a leftover test server, `demo-legacy`, already holds the port.

```console
sudo mkdir -p /etc/demo-web /srv/demo-web
sudo tee /etc/demo-web/nginx.conf >/dev/null <<'EOF'
worker_processes 1;
pid /run/demo-web.pid;
error_log stderr;
events { worker_connections 64; }
http {
  access_log off;
  server { listen 8080; root /srv/demo-web; }
}
EOF
echo '<h1>Store price board</h1>' | sudo tee /srv/demo-web/index.html
sudo semanage fcontext -a -t httpd_sys_content_t '/srv/demo-web(/.*)?'
sudo restorecon -R /etc/demo-web /srv/demo-web

sudo tee /etc/systemd/system/demo-web.service >/dev/null <<'EOF'
[Unit]
Description=Store price board web service (nginx)
After=network-online.target
[Service]
Type=forking
PIDFile=/run/demo-web.pid
ExecStartPre=/usr/sbin/nginx -t -q -c /etc/demo-web/nginx.conf
ExecStart=/usr/sbin/nginx -c /etc/demo-web/nginx.conf
ExecReload=/usr/sbin/nginx -s reload -c /etc/demo-web/nginx.conf
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/demo-legacy.service >/dev/null <<'EOF'
[Unit]
Description=Old price board test server (python http.server)
[Service]
ExecStart=/usr/bin/python3 -m http.server 8080 --directory /srv/demo-web
DynamicUser=yes
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now demo-legacy
sudo systemctl enable demo-web
sudo systemctl start demo-web     # fails: port 8080 is in use
```

### 4.3 Write the polkit rule

Running as `demo-admin`, the systemd MCP server asks polkit for every change. This rule allows journal reads and start/stop/restart of the two demo units only, and logs each decision:

```console
sudo tee /etc/polkit-1/rules.d/50-demo-admin-units.rules >/dev/null <<'EOF'
// demo-admin: read the journal, manage only the two demo units, log decisions.
polkit.addRule(function(action, subject) {
    if (subject.user != "demo-admin") return polkit.Result.NOT_HANDLED;
    if (action.id == "com.suse.gatekeeper.readlog") return polkit.Result.YES;
    if (action.id != "org.freedesktop.systemd1.manage-units" &&
        action.id != "org.freedesktop.systemd1.manage-unit-files")
        return polkit.Result.NOT_HANDLED;
    var unit = action.lookup("unit") || "";
    var verb = action.lookup("verb") || "";
    // empty unit = MCP server pre-check; systemd then checks the real unit
    if (unit == "") return polkit.Result.YES;
    var ok = (unit == "demo-web.service" || unit == "demo-legacy.service");
    try {
        var msg = (ok ? "allowed" : "denied") +
                  ": user=demo-admin action=" + verb + " unit=" + unit;
        polkit.spawn(["/usr/bin/logger", "-t", "polkit-audit", msg]);
    } catch (e) {}
    return ok ? polkit.Result.YES : polkit.Result.NO;
});
EOF
```

### 4.4 Allow the SUSEConnect MCP server through sudo

`suseconnect-mcp` needs root. Allow only that binary:

```console
echo 'demo-admin ALL=(root) NOPASSWD: /usr/bin/suseconnect-mcp' \
  | sudo tee /etc/sudoers.d/50-demo-admin-mcp
sudo chmod 440 /etc/sudoers.d/50-demo-admin-mcp
sudo visudo -cf /etc/sudoers.d/50-demo-admin-mcp
```

> [!WARNING] SUSEConnect tools include deregistration
> SUSEConnect's MCP server exposes `RegisterSystem`, `DeregisterSystem`, `ActivateProduct` and `DeactivateProduct` next to the read-only `RegistrationStatus`, and it runs as root here. Its status output also includes the registration code, which the model then sees. Leave this server out of the config if the agent only needs systemd and snapper.

### 4.5 Configure kit

`/home/demo-admin/.kit-system.txt`:

```text
You are an operations assistant for this SLES 16.1 server.
You have no shell: use only the MCP tools.
Keep going until you can answer, then end with a short, plain answer.
When you list units, always pass patterns (for example demo-*.service) or the
state failed; never list every unit.
Before any change that writes to the system, take one snapper snapshot (config
srv, type single, cleanup_algorithm number, a short description).
If a change is denied by policy, do not retry it: report the denial.
Never print registration codes, keys or passwords.
```

I added the second line because an unfiltered `list_loaded_units` returned more than 100k tokens and overflowed the 64k context of the model.

`/home/demo-admin/.kit.yml` (mode 600):

```yaml
system-prompt: /home/demo-admin/.kit-system.txt
model: openai/gpt-oss-120b
provider-url: http://<llm-gateway>/v1
provider-api-key: <key>
no-core-tools: true
mcpServers:
  systemd:
    type: local
    command: ["mcp-server-systemd"]
  snapper:
    type: local
    command: ["mcp-server-snapper"]
  suseconnect:
    type: local
    command: ["sudo", "-n", "suseconnect-mcp"]
```

Check the servers:

![Terminal: mcp-list-tools output for mcp-server-systemd 0.3.4 (6 tools), mcp-server-snapper 0.3.0 (7 tools) and suseconnect-mcp (6 tools)](tools-systemd-snapper.svg)

### 4.6 Run it

Run every command as `demo-admin` (`sudo -iu demo-admin`). I rendered the terminal images in this post from `kit --json`: each `→` line is a tool call (server·tool and its arguments, long values shortened), each `←` line is the start of the result, and the model's answer follows.

![Terminal: kit diagnoses demo-web with systemd tools (list_loaded_units, list_log, get_file on /proc/net/tcp and the unit files) and reports that demo-legacy holds port 8080](run-223-diagnose.svg)

![Terminal: kit takes snapper snapshot 1, stops and disables demo-legacy, starts demo-web; a request to restart sshd is then refused with Permission denied](run-223-fix.svg)

Check what happened, as root:

![Terminal: snapper list shows snapshots by demo-admin; the polkit-audit journal shows two allowed actions on the demo units and one denied sshd restart](run-223-audit.svg)

![Terminal: kit calls suseconnect RegistrationStatus and reports SLES 16.1 registered with Package Hub active; the registration code is redacted](run-223-registration.svg)

## Step 5: SUSE documentation MCP server

Goal (from video 225): answers that cite the real SUSE guides instead of commands from memory.

`mcp-server-susedoc` reads DocBook sources and can export them to JSON, so the server starts fast and does not need the sources at run time.

```console
V=0.1.6
cd /tmp
URL=https://github.com/openSUSE/mcp-server-susedoc/releases/download/v$V
curl -sSLO $URL/mcp-server-susedoc_${V}_linux_amd64.tar.gz
curl -sSLO $URL/checksums.txt
sha256sum --ignore-missing -c checksums.txt
tar xzf mcp-server-susedoc_${V}_linux_amd64.tar.gz
sudo install -m 755 \
  mcp-server-susedoc_${V}_linux_amd64/mcp-server-susedoc /usr/local/bin/

# Sources: SUSE/doc-modular. Keep the SLES and SLE guides only.
sudo mkdir -p /opt/susedoc && cd /opt/susedoc
sudo git clone -q --depth 1 https://github.com/SUSE/doc-modular.git
sudo mkdir sles
for d in articles common concepts glues references snippets tasks; do
  sudo ln -s ../doc-modular/en/$d sles/$d
done
sudo cp doc-modular/en/DC-SLES-* doc-modular/en/DC-SLE-* sles/
sudo /usr/local/bin/mcp-server-susedoc \
  -d /opt/susedoc/sles -export /opt/susedoc/export
ls /opt/susedoc/export | wc -l     # 89 guides
```

`sudo` does not search `/usr/local/bin`, so use the full path when you run it as root.

Add it to `~/.kit.yml`:

```yaml
  susedoc:
    type: local
    command: ["/usr/local/bin/mcp-server-susedoc",
              "-import", "/opt/susedoc/export"]
```

![Terminal: mcp-server-susedoc 0.1.6 tools: define_term, find_command, list_documents, list_glossary, read_document, search_docs](tools-susedoc.svg)

![Terminal: kit searches the glossary and calls define_term for KSM, then answers with the definition and the three virtualization guides that use the term](run-225-ksm.svg)

Without this server, the same model answered a snapper question by naming a guide section from memory. With it, the model searches, reads a chapter and names the real guide and chapter ID. Runs vary, so check the result:

- For a snapper rollback question, it picked the transactional-update guide, which is meant for immutable systems.
- In one run of a journal question, it made 15 tool calls (several with an invalid `product` filter) before it answered with the right command, `sudo journalctl -u <service-name> -b`.

To browse the same index in a web page, run the server with `-web 0.0.0.0:8090`.

## Step 6: Rancher MCP server

Goal (from video 220): use the 71 Rancher tools from the terminal, with the permissions of one Rancher user.

### 6.1 Build rancher-ai-mcp

stdio mode is in `main`, and the project has no release binaries. Its module needs Go 1.27.5; Go's toolchain switch downloads it automatically.

```console
sudo zypper -n in go git-core
git clone --depth 1 https://github.com/rancher/rancher-ai-mcp
cd rancher-ai-mcp
GOTOOLCHAIN=auto CGO_ENABLED=0 go build -o rancher-ai-mcp .
sudo install -m 755 rancher-ai-mcp /usr/local/bin/
rancher-ai-mcp serve --help | grep -E 'stdio|rancher-(url|token)'
```

### 6.2 Create a limited Rancher user

In the Rancher UI, as an administrator:

1. **Users & Authentication → Users → Create**: username `demo-agent`, global permission **User-Base**.
2. On each cluster it should see: **Cluster → Cluster and Project Members → Add**, role **View All Projects**.
3. On the one project it may change (here `mcp-demo` on `<cluster-a>`, with namespace `mcp-demo`): **Projects/Namespaces → Edit Config → Members → Add**, role **Project Member**.

Cluster tools such as `listClusters` and `analyzeCluster` list `management.cattle.io` clusters through the local cluster's Kubernetes API. Cluster and project roles do not grant that, so `listClusters` failed with an empty error until I added this GlobalRole. Get the user ID with `kubectl get users.management.cattle.io` against the Rancher local cluster:

```yaml
apiVersion: management.cattle.io/v3
kind: GlobalRole
metadata:
  name: mcp-cluster-viewer
displayName: MCP cluster viewer
description: List and read Rancher clusters (needed by the MCP cluster tools)
rules:
- apiGroups: ["management.cattle.io", "provisioning.cattle.io"]
  resources: ["clusters"]
  verbs: ["get", "list", "watch"]
---
apiVersion: management.cattle.io/v3
kind: GlobalRoleBinding
metadata:
  name: demo-agent-mcp-cluster-viewer
globalRoleName: mcp-cluster-viewer
userName: <demo-agent-user-id>     # for example u-abcde
```

```console
kubectl --kubeconfig <rancher-local.yaml> apply -f rancher-rbac.yaml
```

### 6.3 Create the token

Log in as `demo-agent` → avatar → **Account & API Keys → Create API Key**, no scope, with an expiry. Or from a script: log in, use the login token to create a 7-day API key, then log the session out. Rancher limits a login token to the session lifetime (`auth-user-session-ttl-minutes`, 16 hours by default) whatever `ttl` you ask for, so do not use the login token itself.

```console
R=https://<rancher>
S=$(curl -s "$R/v3-public/localProviders/local?action=login" \
  -H 'Content-Type: application/json' \
  -d '{"username": "demo-agent", "password": "<password>",
       "responseType": "token"}' \
  | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
curl -s "$R/v3/tokens" -H "Authorization: Bearer $S" \
  -H 'Content-Type: application/json' \
  -d '{"type": "token", "description": "kit MCP", "ttl": 604800000}' \
  | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])'
curl -s -o /dev/null -X POST "$R/v3/tokens?action=logout" \
  -H "Authorization: Bearer $S"
```

### 6.4 Configure kit

`/home/demo-admin/.kit-rancher-system.txt`:

```text
You are a platform operations assistant.
Use only the rancher MCP tools; you act with the permissions of the Rancher
token you were given.
For any change, first call the matching *Plan tool, show the planned manifest
briefly, and wait for the user to confirm before applying it.
If Rancher refuses a request, report the refusal plainly and do not try
workarounds.
Keep answers short.
```

`/home/demo-admin/.kit-rancher.yml` (mode 600):

```yaml
system-prompt: /home/demo-admin/.kit-rancher-system.txt
model: openai/gpt-oss-120b
provider-url: http://<llm-gateway>/v1
provider-api-key: <key>
no-core-tools: true
mcpServers:
  rancher:
    type: local
    command: ["/usr/local/bin/rancher-ai-mcp", "serve", "--stdio",
              "--rancher-url", "https://<rancher>"]
    environment:
      RANCHER_TOKEN: <token>
```

`rancher-ai-mcp` checks Rancher's certificate against the system trust store. For a private CA, copy the CA to `/etc/pki/trust/anchors/` and run `sudo update-ca-certificates`.

![Terminal: rancher-ai-mcp in stdio mode lists 71 tools, starting with analyzeCluster, analyzeClusterMachines and analyzeFleetResources](tools-rancher.svg)

### 6.5 Run it

![Terminal: kit calls rancher getCurrentUser (demo-agent, local user) and listClusters](run-220-who.svg)

Its answer listed each cluster with its `Ready` condition. gpt-oss-120b mixed up some cluster IDs in the table, so read the tool results, not only the summary.

![Terminal: kit calls createKubernetesResourcePlan, then after approval createKubernetesResource and getDeployment; kubectl shows demo-agent-web 2/2 running](run-220-plan-apply.svg)

![Terminal: createKubernetesResource on cluster-b namespace default fails: deployments.apps is forbidden for the demo-agent user, and the agent reports the refusal](run-220-deny.svg)

## Step 7: Multi-Linux Manager MCP server

Goal (from video 222): find the systems affected by a CVE and schedule the fix after a confirmation.

### 7.1 Create a limited Multi-Linux Manager user

Pick a user that only sees the systems the agent may patch, not `admin`. In the Multi-Linux Manager UI: **Users → Create User**, then give it the **System Group Administrator** role and assign the group (here `demo-dev`, with two SLES 16.1 clients). To do the same through the XML-RPC API:

```python
import xmlrpc.client
c = xmlrpc.client.ServerProxy("https://<mlm-server>/rpc/api")
k = c.auth.login("admin", "<admin-password>")
c.user.create(k, "mcp-agent", "<password>", "MCP", "Agent",
              "mcp-agent@example.com")
c.user.addRole(k, "mcp-agent", "system_group_admin")
c.user.addAssignedSystemGroup(k, "mcp-agent", "demo-dev", False)
```

### 7.2 Env file and CA

Run these as `demo-admin`:

```console
mkdir -p ~/.config/mlm && chmod 700 ~/.config/mlm
curl -sk https://<mlm-server>/pub/RHN-ORG-TRUSTED-SSL-CERT -o ~/.config/mlm/ca.pem
umask 077; cat > ~/.config/mlm/mlm-mcp.env <<'EOF'
UYUNI_SERVER=https://<mlm-server>
UYUNI_USER=mcp-agent
UYUNI_PASS=<password>
UYUNI_MCP_SSL_VERIFY=true
UYUNI_MCP_WRITE_TOOLS_ENABLED=true
UYUNI_MCP_TRANSPORT=stdio
SSL_CERT_FILE=/certs/ca.pem
REQUESTS_CA_BUNDLE=/certs/ca.pem
EOF
# rootless podman without a login session:
sudo loginctl enable-linger demo-admin
podman pull registry.suse.com/suse/agentic/mcp/multi-linux-manager:latest
```

`UYUNI_MCP_WRITE_TOOLS_ENABLED=true` enables scheduling, reboots, `add_system` and `remove_system`. Leave it `false` for a read-only agent.

### 7.3 Configure kit

`/home/demo-admin/.kit-mlm-system.txt`:

```text
You are a Linux fleet operations assistant.
Use only the mlm MCP tools (Multi-Linux Manager).
Base every statement on tool results.
Before you schedule anything, list exactly what you will schedule on which
systems and wait for the user to confirm.
To find the advisory that fixes a CVE, call query_system_updates on one
affected system with include_cves true, advisory_types ["Security Advisory"]
and limit 10.
Keep answers short: a one-line summary, then a small table.
```

`/home/demo-admin/.kit-mlm.yml` (mode 600):

```yaml
system-prompt: /home/demo-admin/.kit-mlm-system.txt
model: openai/gpt-oss-120b
provider-url: http://<llm-gateway>/v1
provider-api-key: <key>
no-core-tools: true
mcpServers:
  mlm:
    type: local
    command: ["podman", "run", "-i", "--rm",
              "--env-file", "/home/demo-admin/.config/mlm/mlm-mcp.env",
              "-v", "/home/demo-admin/.config/mlm/ca.pem:/certs/ca.pem:ro,Z",
              "registry.suse.com/suse/agentic/mcp/multi-linux-manager:latest"]
```

- `:Z` relabels the CA file so the container can read it with SELinux enforcing.
- A `query_system_updates` hint in the prompt keeps the model from pulling every pending update, which overflowed the 64k context.

![Terminal: the Multi-Linux Manager MCP container (mcp-server-uyuni 3.4.11) lists 27 tools for systems, updates, CVEs, actions and groups](tools-mlm.svg)

### 7.4 Run it

![Terminal: kit calls list_systems_needing_update_for_cve and query_system_updates and answers that demo-mlm-01 and demo-mlm-02 need advisory SUSE-SLES-16.1-121 (update ID 87)](run-222-cve.svg)

![Terminal: kit schedules errata 87 on both systems with schedule_specific_update and lists the scheduled actions, created by mcp-agent](run-222-schedule.svg)

Both actions completed on the clients a few minutes later, and Multi-Linux Manager shows `mcp-agent` as the scheduler.

A system outside the `demo-dev` group does not exist for this user:

![Terminal: find_systems_by_name returns no match for demo-store-0201 because the mcp-agent user only sees the demo-dev group](run-222-deny.svg)

## Step 8: SUSE Observability MCP server

Goal (from video 221): ask topology, health and metrics questions from a terminal agent.

The MCP server is part of SUSE Observability (it must be enabled with `ai.mcp.enabled=true` on self-hosted installs) at `https://<observability-host>/mcp`. It offers 39 read-mostly tools and an `investigate` prompt. Authenticate with one of these:

- a user API token from the **CLI** page of the UI, in the header `X-API-Token`
- a service token, `sts service-token create --name mcp-agent --roles stackstate-k8s-troubleshooter`, in the header `X-API-Key`

Keep the token out of the config file and let kit read it from the environment:

```console
umask 077; echo '<api-token>' > ~/.config/so-token
```

`/home/demo-admin/.kit-obs-system.txt`:

```text
You are an SRE assistant.
Use only the observability MCP tools and base every statement on tool results.
Keep answers short.
```

`/home/demo-admin/.kit-obs.yml`:

```yaml
system-prompt: /home/demo-admin/.kit-obs-system.txt
model: openai/<model>
provider-url: http://<llm-gateway>/v1
provider-api-key: <key>
no-core-tools: true
mcpServers:
  observability:
    type: remote
    url: "https://<observability-host>/mcp"
    noOAuth: true
    headers:
      - "X-API-Token: ${env://SO_TOKEN}"
```

```console
SO_TOKEN=$(cat ~/.config/so-token) \
  kit --config ~/.kit-obs.yml "Which components are unhealthy right now?"
```

> [!CAUTION] kit 0.107 cannot load this server yet
> Against the current SUSE Observability MCP server, kit 0.107 prints `Failed to load MCP server 'observability': failed to list tools: unsupported protocol version: "2026-07-28" (supported: [2025-11-25 2025-06-18 2025-03-26 2024-11-05])` and continues **without any tools**. Your model then answers anyway: mine invented three clusters that do not exist. Run kit with `--debug` and check for this warning before you trust an answer. A plain MCP handshake with protocol `2025-11-25` works, so the server itself is reachable.

Until kit supports the newer protocol, connect this server with another MCP client. Video 221 used Codex CLI with this block in `config.toml`:

```toml
[mcp_servers.observability]
url = "https://<observability-host>/mcp"
env_http_headers = { "X-API-Token" = "SO_TOKEN" }
tool_timeout_sec = 120
```

For Claude Code, the equivalent command is `claude mcp add --transport http observability https://<observability-host>/mcp --header "X-API-Token: <api-token>"` (I did not test this one for this post).

Context size matters here: in a Codex session, the tool list and the server's resources came to more than 100k tokens, so gpt-oss-120b with 64k context failed. Video 221 ran on a model with a larger context window.

## Step 9: Ask Liz from the terminal

Goal: use Rancher's AI assistant (Liz, the `rancher-ai-agent` chart) from kit, so its agents for Rancher, Fleet, virtualization, provisioning and audit answer terminal requests. Liz runs its own model and its own MCP tools inside Rancher; kit only needs a small bridge.

Liz has no MCP endpoint of its own. Its UI talks to a WebSocket behind the Rancher API proxy:

```text
wss://<rancher>/api/v1/namespaces/cattle-ai-agent-system
      /services/http:rancher-ai-agent:80/proxy/v1/ws/messages[/<chat-id>]
```

(One URL, split here to fit the page.)

A client sends `{"prompt": "...", "agent": "<optional agent name>"}` with the cookie `R_SESS=<rancher-token>` and reads tagged text until `</message>`. When Liz wants to change something, it sends a `<confirmation-response>` with the planned patch and waits. A `yes` as the next message in the same chat applies the change; anything else cancels it. I wrote `liz-mcp`, a small stdio MCP server (Python standard library + `websockets`), that turns this into three tools. It is also proposed upstream in [rancher/rancher-ai-agent#602](https://github.com/rancher/rancher-ai-agent/pull/602).

| Tool | What it does |
|---|---|
| `list_liz_agents` | lists the Liz agents this user can use, with their status |
| `ask_liz(prompt, chat_id?, agent?)` | sends a request and returns the `chat_id` and Liz's answer without the raw tool output; if Liz pauses for a confirmation, it adds a short summary of the plan |
| `confirm_liz(chat_id, approve, feedback?)` | answers a pending confirmation or plan approval with `yes` or `no`; for plans, `feedback` asks Liz for a new plan |

Requirements: Rancher with the Rancher AI Assistant installed (here `rancher-ai-agent` v1.1.0) and the Rancher user and token from step 6.

### 9.1 Give the user the Liz User role

Liz's chart creates the GlobalRole `liz-user` ("Liz (Rancher AI Assistant) User"). It allows the proxy call to the agent Service and little else; Liz then acts with the user's own Rancher permissions. Assign it in **Users & Authentication → Users → demo-agent → Edit Config → Global Permissions**, or apply `liz-rbac.yaml`:

```yaml
apiVersion: management.cattle.io/v3
kind: GlobalRoleBinding
metadata:
  name: demo-agent-liz-user
globalRoleName: liz-user
userName: <demo-agent-user-id>
```

```console
kubectl --kubeconfig <rancher-local.yaml> apply -f liz-rbac.yaml
```

### 9.2 Install liz-mcp

```console
sudo zypper -n in python313-websockets
curl -fsSLO https://blog.5glinux.com/posts/mcp-servers-sles-16-1-kit/liz-mcp.py
sudo install -m 755 liz-mcp.py /usr/local/bin/liz-mcp
umask 077; echo '<rancher-token>' > ~/.config/rancher-token
```

Read [liz-mcp.py](liz-mcp.py) before you install it. It reads these environment variables:

| Variable | What it does |
|---|---|
| `RANCHER_URL`, `RANCHER_TOKEN` | Rancher address and API token (required) |
| `LIZ_MCP_TIMEOUT` | longest wait for one Liz answer, in seconds (default 300). After it, `liz-mcp` returns Liz's partial answer as a tool error, so the model knows it is incomplete. |
| `LIZ_MCP_PROGRESS_FILE` | file that gets one line for each step Liz takes: which agent it asked, which resources it read, and "still working" every 15 seconds |
| `LIZ_MCP_RAW` | file that gets every raw WebSocket frame, for debugging |

Liz can take minutes on a broad question, because one request turns into several model calls inside Liz. `liz-mcp` also sends MCP progress notifications, but kit does not request them, so use the progress file to see what Liz is doing. For a private CA, trust it as in step 6.4.

![Terminal: mcp-list-tools shows the liz-mcp server with three tools: list_liz_agents, ask_liz and confirm_liz](tools-liz.svg)

### 9.3 Configure kit

`/home/demo-admin/.kit-liz-system.txt`:

```text
You are a terminal assistant for a Rancher user. For anything about
Rancher, clusters, Fleet, virtual machines or applications, ask Liz with
the ask_liz tool and pass on its answer; reuse the chat_id to continue a
conversation.
If Liz asks for confirmation, show the user exactly what Liz plans to do
and stop. Only call confirm_liz after the user has said yes or no in
their own message.
Keep answers short.
```

`/home/demo-admin/.kit-liz.yml`:

```yaml
system-prompt: /home/demo-admin/.kit-liz-system.txt
model: openai/glm-5.3-flash
provider-url: http://<llm-gateway>/v1
provider-api-key: <key>
no-core-tools: true
mcpServers:
  liz:
    type: local
    command: ["/usr/local/bin/liz-mcp"]
    environment:
      RANCHER_URL: https://<rancher>
      RANCHER_TOKEN: "${env://RANCHER_TOKEN}"
```

I used GLM-5.3-flash for kit here because the confirmation needs `kit -c` (continue the last session), which fails with gpt-oss-120b on llama.cpp (see Troubleshooting). Liz itself runs on the model its chart is configured with.

### 9.4 Run it

Use a separate directory so that `kit -c` continues the Liz session and not another one:

```console
mkdir -p ~/liz && cd ~/liz
export RANCHER_TOKEN=$(cat ~/.config/rancher-token)
export LIZ_MCP_PROGRESS_FILE=/tmp/liz-progress.log
kit --config ~/.kit-liz.yml "Which Liz agents can I use?"
```

kit passes its environment to the MCP servers it starts, so the exported variables reach `liz-mcp`. In a second terminal, follow Liz's steps. For a question about the pods in `mcp-demo`, the file looked like this:

```console
tail -f /tmp/liz-progress.log
```

![Terminal: the Liz progress file shows Liz asking its rancher agent, reading the two demo-agent-web pods, then still working at 24 and 39 seconds](run-liz-progress.svg)

![Terminal: kit calls liz list_liz_agents and lists eight agents: appco, audit-trail, fleet, provisioning, rancher, store-camera (error), virtualization and vm-migration](run-liz-agents.svg)

A change stops at Liz's confirmation, and kit shows the plan:

![Terminal: kit calls liz ask_liz to scale demo-agent-web to 3 replicas; Liz's rancher agent plans replace /spec/replicas = 3 and waits; kit shows the plan and asks yes or no](run-liz-scale.svg)

Approve it in the next turn with `-c`:

![Terminal: kit -c "Yes, apply it." calls liz confirm_liz with approve=true; Liz reports 3 of 3 pods running and kubectl shows demo-agent-web 3/3](run-liz-confirm.svg)

Liz has the user's permissions and no more. `demo-agent` has no Audit Trail role, so Liz's audit-trail agent was refused and said so:

![Terminal: kit asks Liz who changed demo-agent-web today; Liz routes it to the audit-trail agent, which is denied because the user cannot read the Rancher Audit Trail](run-liz-audit.svg)

> [!NOTE] Liz keeps chats in memory
> With Liz's default chat storage (`in-memory`), a chat and its pending confirmation are lost when the `rancher-ai-agent` pod restarts. `confirm_liz` then fails, and you need to send the request again.

## Step 10: Run the MCP servers from a Mac

If you want to run the applicable MCP servers on your own computer instead of on the SLES server, kit has macOS builds. This table shows where each server runs:

| Server | Where it runs | How |
|---|---|---|
| SUSE documentation, Rancher | on the Mac | build from source with Go |
| Liz (`liz-mcp`) | on the Mac | Python script, started with `uv` |
| Multi-Linux Manager | on the Mac | container in Rancher Desktop (or Podman) |
| systemd, snapper, SUSEConnect | on the SLES server | kit starts them over SSH; they manage the server they run on |
| SUSE Observability | remote | does not work with kit 0.148.1 either (see 10.6) |

Requirements on the Mac: Go, Git, [uv](https://docs.astral.sh/uv/), [Rancher Desktop](https://rancherdesktop.io/) (or Podman), and SSH key access to the SLES server as `demo-admin`. I used an Apple silicon Mac with macOS 26.

### 10.1 Install kit and build the servers

kit's install script downloads the release for your CPU, checks its SHA-256 checksum and installs it to `~/.local/bin`. Read it first:

```console
curl -fsSL -o install.sh \
  https://raw.githubusercontent.com/mark3labs/kit/master/install.sh
less install.sh
bash install.sh --bin-dir ~/.local/bin
```

`mcp-server-susedoc` has no macOS release, but its source builds as is. Build `rancher-ai-mcp` as in step 6.1:

```console
V=0.1.7
URL=https://github.com/openSUSE/mcp-server-susedoc/releases/download/v$V
curl -fsSLO $URL/mcp-server-susedoc-$V.tar.gz
tar xzf mcp-server-susedoc-$V.tar.gz && cd mcp-server-susedoc-$V
CGO_ENABLED=0 go build -o ~/.local/bin/mcp-server-susedoc ./cmd/mcp-server-susedoc
cd .. && git clone --depth 1 https://github.com/rancher/rancher-ai-mcp
cd rancher-ai-mcp
GOTOOLCHAIN=auto CGO_ENABLED=0 go build -o ~/.local/bin/rancher-ai-mcp .
```

Build the documentation export as in step 5, in your home directory:

```console
mkdir -p ~/.local/share/susedoc && cd ~/.local/share/susedoc
git clone -q --depth 1 https://github.com/SUSE/doc-modular.git
mkdir sles
for d in articles common concepts glues references snippets tasks; do
  ln -s ../doc-modular/en/$d sles/$d
done
cp doc-modular/en/DC-SLES-* doc-modular/en/DC-SLE-* sles/
~/.local/bin/mcp-server-susedoc -d sles -export export
```

Pull the Multi-Linux Manager image. It has an arm64 build, so it runs natively on Apple silicon:

```console
docker pull registry.suse.com/suse/agentic/mcp/multi-linux-manager:latest
```

![Terminal on a Mac: kit version 0.148.1, kit, mcp-server-susedoc and rancher-ai-mcp in ~/.local/bin, 89 exported guides, and the Multi-Linux Manager image (451 MB)](mac-setup.svg)

### 10.2 Keep the secrets out of the configs

Put each secret in its own file, readable only by you, and export them before you run kit. Each config below reads them with `${env://...}`:

```console
mkdir -p ~/mcp ~/.config/mcp && chmod 700 ~/.config/mcp
cd ~/.config/mcp && umask 077
echo '<llm-key>'       > llm-key
echo '<rancher-token>' > rancher-token
cp <path-to>/mlm-mcp.env <path-to>/ca.pem .     # from step 7.2
cat > ~/mcp/env.sh <<'EOF'
export LLM_KEY=$(cat ~/.config/mcp/llm-key)
export RANCHER_TOKEN=$(cat ~/.config/mcp/rancher-token)
EOF
```

kit on macOS also loads agent skills it finds in your home directory (for example, skills installed for other agent tools) and adds them to the model's context. Add `no-skills: true` to each config, or run kit with `--bare`. kit does not expand `~` in `command`, so use full paths (`/Users/<you>/...`).

### 10.3 SLES server tools over SSH

systemd, snapper and SUSEConnect servers read and change the system they run on, so they stay on the SLES server. kit starts them over SSH and talks to them through the SSH session's standard input and output. They run as `demo-admin`, so the polkit rules, snapper's `ALLOW_USERS` and the sudoers rule from step 4 still decide what they may do.

`~/mcp/kit-sles.yml` (`sles-system.txt` is the system prompt from step 4.5):

```yaml
system-prompt: /Users/<you>/mcp/sles-system.txt
model: openai/glm-5.3-flash
provider-url: http://<llm-gateway>/v1
provider-api-key: "${env://LLM_KEY}"
no-core-tools: true
no-skills: true
mcpServers:
  systemd:
    type: local
    command: ["ssh", "-T", "demo-admin@<sles-host>", "mcp-server-systemd"]
  snapper:
    type: local
    command: ["ssh", "-T", "demo-admin@<sles-host>", "mcp-server-snapper"]
  suseconnect:
    type: local
    command: ["ssh", "-T", "demo-admin@<sles-host>",
              "sudo", "-n", "suseconnect-mcp"]
```

Use key authentication: kit cannot answer a password prompt.

```console
source ~/mcp/env.sh && mkdir -p ~/mcp/run && cd ~/mcp/run
kit --config ~/mcp/kit-sles.yml \
  "Which demo-* services on the server are failed, and why? Check the journal."
```

![Terminal on a Mac: kit calls the systemd tools on the SLES server over SSH, finds no failed demo services now, and explains from the journal that demo-legacy and demo-web failed earlier because both tried to bind port 8080](mac-run-sles.svg)

### 10.4 Documentation, Rancher and Liz on the Mac

`~/mcp/kit-docs.yml` (same first six lines as above, with its own system prompt):

```yaml
mcpServers:
  susedoc:
    type: local
    command: ["/Users/<you>/.local/bin/mcp-server-susedoc",
              "-import", "/Users/<you>/.local/share/susedoc/export"]
```

![Terminal on a Mac: kit calls susedoc define_term for KSM, then list_glossary and list_documents, and answers with the definition and the KVM virtualization guide](mac-run-docs.svg)

`~/mcp/kit-rancher.yml` (system prompt from step 6.4):

```yaml
mcpServers:
  rancher:
    type: local
    command: ["/Users/<you>/.local/bin/rancher-ai-mcp", "serve", "--stdio",
              "--rancher-url", "https://<rancher>"]
    environment:
      RANCHER_TOKEN: "${env://RANCHER_TOKEN}"
```

![Terminal on a Mac: kit calls rancher getCurrentUser and listKubernetesResources for mcp-demo; one call hits a transient tunnel error, a retry works, and the answer lists demo-agent-web with 2 of 2 replicas ready](mac-run-rancher.svg)

Download `liz-mcp.py` to `~/mcp/` as in step 9.2. `~/mcp/kit-liz.yml` (system prompt from step 9.3); `uv run` installs the script's only dependency, `websockets`, from the script header:

```yaml
mcpServers:
  liz:
    type: local
    command: ["uv", "run", "-q", "/Users/<you>/mcp/liz-mcp.py"]
    environment:
      RANCHER_URL: https://<rancher>
      RANCHER_TOKEN: "${env://RANCHER_TOKEN}"
```

![Terminal on a Mac: kit calls liz ask_liz; Liz's rancher agent lists the two running demo-agent-web pods in mcp-demo](mac-run-liz.svg)

### 10.5 Multi-Linux Manager in a container

`~/mcp/kit-mlm.yml` (system prompt from step 7.3):

```yaml
mcpServers:
  mlm:
    type: local
    command: ["docker", "run", "-i", "--rm",
              "--env-file", "/Users/<you>/.config/mcp/mlm-mcp.env",
              "-v", "/Users/<you>/.config/mcp/ca.pem:/certs/ca.pem:ro",
              "registry.suse.com/suse/agentic/mcp/multi-linux-manager:latest"]
```

macOS has no SELinux, so the volume needs no `:Z`. Rancher Desktop cannot mount a file through a symbolic link: if `ca.pem` is a symlink, docker fails with `mkdir ...: file exists` and kit only reports `transport closed`. Mount the real file.

![Terminal on a Mac: kit calls mlm list_systems_needing_update_for_cve for CVE-2026-102633 and reports that no system is affected any more](mac-run-mlm.svg)

This answer is correct: the agent had patched both affected systems in step 7.

### 10.6 SUSE Observability is still blocked

kit 0.148.1, the newest release, does not fix the problem from step 8. Observability's server now lists only protocol `2026-07-28`, which kit does not support yet:

![Terminal on a Mac: kit 0.148.1 warns that it failed to load the observability server because server/discover lists no protocol version it supports](mac-obs-fail.svg)

Use another MCP client for Observability, as described in step 8.

## SELinux summary

SELinux stayed enforcing for the whole build. All denials, from `/var/log/audit/audit.log`:

| Denial | Cause | Fix |
|---|---|---|
| `snapperd write etc_t file` | `/etc/sysconfig/snapper` mislabeled in the Minimal VM image | `restorecon -F /etc/sysconfig/snapper` |
| `snapperd create var_t dir` | no file context for `/srv/.snapshots` | `semanage fcontext -a -t snapperd_data_t '/srv/\.snapshots(/.*)?'` then `restorecon` |
| container cannot read a mounted file | podman bind mount without a label | add `:Z` to the `-v` option |

kit, the systemd MCP server with gatekeeper, the SUSEConnect server, `mcp-server-susedoc` and `rancher-ai-mcp` produced no denials.

## Troubleshooting

- **Model answers without calling tools.** One of the servers failed to load. Run kit with `--debug` and look for `Failed to load MCP server`.
- **`exceed_context_size_error`.** A tool returned too much data. Add filters to the system prompt (unit patterns, limits), or use a model with a larger context window.
- **`Cannot determine type of 'item'` on `kit -c`.** llama.cpp rejected gpt-oss reasoning items from the previous turn. Send complete prompts without `-c`.
- **`listClusters` returns an empty error.** Your Rancher user cannot list clusters in the local cluster. Add the `mcp-cluster-viewer` GlobalRole from step 6.2.
- **`Package 'mcp-server-systemd-gatekeeper' not found`.** Activate Package Hub.
- **`transport closed` for a container server on a Mac.** Run the `docker run` command by hand to see the error. A bind-mounted symbolic link fails in Rancher Desktop with `file exists`.
- **`Rancher refused the connection: HTTP 401`** from `liz-mcp`. The Rancher token is wrong or expired. Create a new one (step 6.3).
- **`mcp-server-susedoc: command not found` under sudo.** Use `/usr/local/bin/mcp-server-susedoc`.

## Clean up

```console
kubectl -n mcp-demo delete deployment demo-agent-web          # on <cluster-a>
kubectl --kubeconfig <rancher-local.yaml> delete -f rancher-rbac.yaml
kubectl --kubeconfig <rancher-local.yaml> delete -f liz-rbac.yaml
```

Delete the Rancher API key, the `demo-agent` and `mcp-agent` users, and `~/.config/so-token` when you finish.

## Takeaways

- Most of SUSE's MCP stack installs with `zypper` on SLES 16.1. Exceptions are `mcp-server-susedoc` (GitHub release), `rancher-ai-mcp` (build from source) and the Multi-Linux Manager server (container image).
- Safety comes from the account behind each server, not from the model. Every refused request in this post was refused by polkit, Rancher RBAC or Multi-Linux Manager.
- Agents can call other agents. Through `liz-mcp`, kit hands Rancher work to Liz, and Liz's own confirmation step still guards every change.
- A 64k-context local model works for focused servers (systemd, docs, Rancher, Multi-Linux Manager) when the system prompt tells it to filter. Large tool sets such as Observability need more context.

Related posts:

- [Ask Trento about your SAP landscape in plain English](/posts/trento-mcp-server-sap-sles-16-kit/): the Trento MCP server as a systemd service on SLES, with kit.
- [kit-lab: one command for all my MCP servers](/posts/kit-lab-one-command-for-mcp-servers/): the wrapper I use to run every setup in this post from a Mac.
