---
title: "Rancher Audit Trail: who changed what, across 50 clusters"
date: 2026-12-05
draft: false
tags: ["rancher", "kubernetes", "audit", "security", "suse-virtualization", "fleet", "scale-testing"]
summary: "Rancher Audit Trail (codename Project Tally) turns Kubernetes and Rancher audit logs into readable, attributed events. We provisioned 54 clusters, deployed its agent with Fleet, profiled ingestion and turned the numbers into t-shirt sizes."
images: ["og.jpg"]
---

![Infographic: Rancher Audit Trail scale-tested across 54 clusters, with Harvey the mascot in his miner's hard hat and safety gear next to the SUSE chameleon: a lightweight collector on SUSE Virtualization and EC2 clusters deployed by one Fleet bundle, the interpreter at about 150 records/s with 0.3-0.4 CPU and 130 MiB, five enterprise features, and the storage IOPS takeaway with t-shirt sizes](hero.jpg)

**TL;DR**

- **Rancher Audit Trail** is a Rancher UI extension plus a small backend that turns raw Kubernetes and Rancher API audit
  records into sentences such as *admin changed VM web-1 on edge-3: CPU 2 → 4*, with the real user even when the
  request came through Rancher's proxy.
- We provisioned **54 K3s clusters through Rancher** (SUSE Virtualization on x86_64 and ARM64, plus Amazon EC2), turned
  on their audit logs at creation time and deployed the audit agent to all of them with **one Fleet bundle**.
- **Per audited cluster**, the collector used **6–8m CPU and 9–17 MiB**, and sent **2–3 KiB/s** to Rancher. For
  comparison, Rancher's own cluster agent used ~800 MiB on the same nodes.
- **On Rancher**, the interpreter handled ~150 records/s from 46 clusters with **0.3–0.4 CPU and ~130 MiB**. Its real
  cost is **disk IOPS**: ~200 write IOPS at that rate, so its volume belongs on storage separate from Rancher's
  datastore.
- Those numbers became **t-shirt sizes** in the charts (`size: small|medium|large|xlarge`), and the test itself
  produced two product fixes.

Kubernetes already records every request in its audit log. Reading it is another matter: a busy cluster writes tens
of megabytes of JSON per hour, most of it controllers talking to the API server, and the one line that matters
(*who scaled that Deployment to zero?*) looks exactly like the thousand around it. Across a fleet of clusters behind
Rancher it gets worse, because a change made in the Rancher UI shows up in the cluster's log as a Rancher service
account impersonating someone.

Rancher Audit Trail is our answer to that, and this post covers what it does, how far we pushed it, and what it costs.

## Watch a two-minute tour

> [!IMPORTANT] Update, 2026-12-14
> Rancher Audit Trail is now a tech preview in Rancher Prime. You can try it as an experimental feature through the
> Early Adopter Program; ask your account team.

This video follows one virtual machine through the Activity page, the event detail with its field-level diff, the
surrounding activity replayed from the archive, and the Collectors, Busiest sources and Investigations pages.

{{< video src="rancher-audit-trail-intro.mp4" poster="rancher-audit-trail-intro-poster.jpg" captions="rancher-audit-trail-intro.en.vtt" title="Introducing Rancher Audit Trail (2 min 13 s)" >}}

## Project Tally

Internally the project is called **Tally**, after tally marks: four strokes and a fifth across them, the oldest
audit log there is. Its icon is exactly that, a green five-bar gate, and it has been counting every
change in our lab for a few weeks. If you have ever tried to explain an audit finding with *"someone, at some point,
probably through the UI"*, you know why we wanted something that keeps count.

> [!NOTE] Experimental: Early Access Program
> Rancher Audit Trail is experimental, available through the Early Access Program. Names, charts and APIs can
> change, and nothing here is a product
> announcement or a support statement. What follows is what we built, measured and learned.

## How it works

```text
Each audited cluster
  kube-apiserver ──► audit.log ──► collector (DaemonSet, control plane)
  audit API (aggregated into the cluster's API, uses its RBAC)
                                       │
                     HTTPS, per-cluster token, gzip batches
                                       ▼
Rancher local cluster
  Rancher API audit log ──► local collector ──► interpreter
  interpreter ──► SQLite (live trail, field-level diffs)
  interpreter ──► S3 archive (hourly objects, write-once)
  Rancher UI extension ◄── interpreter (Activity, Collectors, Investigations)
```

- A **collector** on each control-plane node tails the API server's audit log, drops routine controller reads and
  leases on the node, and ships gzip batches to Rancher with a token that is valid for that cluster only.
- The **interpreter** next to Rancher matches each record against a **catalog** of 150 rules ("a PATCH to
  `kubevirt.io/virtualmachines` that changes `spec.template.spec.domain.cpu` is a VM CPU change"), correlates the
  Rancher API record with the cluster record of the same request, and stores one readable event with the field-level
  diff and the raw records behind it.
- The **Rancher Audit Trail extension** adds Activity, Collectors and Investigations pages to Rancher.

## What it collects

Rancher Audit Trail reads two kinds of audit logs, and most of its value comes from putting them together:

| Log | Where it comes from | What only it sees |
|---|---|---|
| **Rancher API audit log** | Rancher itself, read by a collector on the Rancher local cluster | Sign-ins and sign-outs, Rancher users and their identity provider, Rancher objects (clusters, projects, role bindings, settings, cloud credentials) and every request that goes through Rancher's proxy |
| **Kubernetes API audit log** | Each cluster's `kube-apiserver`, read by a collector on its control-plane nodes | Everything that reaches the cluster: `kubectl` with a direct kubeconfig, controllers, operators, KubeVirt and SUSE Virtualization objects, request and response bodies for field-level diffs |

When you change a VM in the Rancher UI, both logs record it: Rancher sees *admin* call its proxy, and the cluster sees
a Rancher service account impersonating `user-fgqjc`. Rancher Audit Trail matches the two records by request, keeps the
Rancher user as the actor and the cluster's request and response for the diff, and marks the event **Logged by:
Rancher + cluster**. A change made with a direct kubeconfig shows up as *cluster* only, and a denied Rancher API call as
*Rancher* only.

Catalog rules sort every event into a type and a category. In one week our lab produced 120 event types in 18
categories: access, API, apps, auth, backup, cluster, console, image, migration, network, node, RBAC, secret,
settings, system, VM, volume and workload. Routine reads aren't stored; denied requests, secret reads and console sessions are, so the trail stays about changes
and access.

## Events that matter

These five views are each one filter away on the Activity page, and every filter lives in the URL, so a view can be
bookmarked or pasted into a ticket.

### A VM's whole life

Search for a VM and the trail tells its story: created, resized, started, its VNC console opened, stopped and
deleted, each with the user and source address.

![Activity page searched for web-1: admin created VM default/web-1 on far-edge, changed it (CPU cores 1 to 2, memory 256Mi to 512Mi), changed its run strategy from Halted, opened its VNC console, ran stop and deleted it](vm-lifecycle.jpg)

### What exactly changed

Opening the resize shows the field-level diff, the catalog rule that described it, and both raw records behind it:
the cluster's, with the impersonated Rancher user, and Rancher's own.

![Event detail of admin changing VM default/web-1 on far-edge: logged by Rancher + cluster, catalog rule vm.update, and a What changed table with CPU cores 1 to 2, memory 256Mi to 512Mi, CPU and memory limits and requests, above the raw cluster and Rancher audit records](vm-change-detail.jpg)

### Who signed in, and who failed to

Every Rancher sign-in, with the identity provider and source address, and every rejected attempt next to it.

![Activity page filtered on event type auth.login: users signing in to Rancher through the local provider, and several rejected sign-in attempts marked Denied](sign-ins.jpg)

### Denied requests

Requests that RBAC refused are kept even though they changed nothing; a burst of them is often the first sign of a
misconfigured tool or of someone probing. Here an AI agent's service account tried to list users and role bindings
it has no rights to.

![Event detail: demo-agent was denied: list users on Rancher (local), HTTP 403, with the client rancher-ai-mcp, catalog rule access.denied, logged by Rancher, and the raw Rancher audit record](access-denied.jpg)

### Console and shell access

Opening a VM's VNC or serial console, a port-forward or an exec into a pod changes nothing in the cluster's state, and
it is exactly what an auditor asks about. Filtering on the console category lists all of them.

![Activity page filtered on the console category: admin opening serial consoles of a VM on a disaster-recovery cluster, the VNC console of web-1 on far-edge, and a port-forward to a pod on the Rancher local cluster](console-access.jpg)

## Five enterprise features

### 1. Readable, attributed events

Every event says who did what to which object on which cluster, and keeps the evidence. Requests that come through
Rancher's proxy are attributed to the Rancher user behind the impersonation, not to the `cattle-impersonation` service
account the cluster sees, and repeated identical changes fold into one row with a counter.

![Activity page filtered on a ConfigMap that a workload changes every few seconds, on many clusters: each row is one cluster, with a repeat counter of about 283](activity-noisy.jpg)

Opening an event shows **Who**, **Where**, **How it was recorded** (event type, catalog rule, which logs saw it), the
field-level changes when the policy records them, and the original audit records with credentials redacted.

![Event detail of a ConfigMap change: repeated 335 times, the service account behind it, the cluster and object, the catalog rule configmap.change, and the raw audit record](event-detail.jpg)

### 2. A write-once archive you can trace back to

Every record the interpreter receives is spooled on disk and stored in S3 in hourly objects, under a layout that
anyone can read with standard tools:

```text
records/v1/<source>/<cluster>/YYYY/MM/DD/HH/<unixnano>-<writer>.jsonl.gz   raw records, one per line
snapshots/v1/YYYY/MM/DD/<unixnano>.jsonl.gz                               daily object state
```

With S3 Object Lock (governance mode), those objects can't be changed or deleted before their retention date unless
an S3 identity holds the explicit bypass permission, which administering Rancher doesn't give anyone. Two features
build on that:

- **Find in archive**, on any event, locates the S3 object that holds its raw record and shows that record as stored,
  with the records around it, so an auditor can check the event against the untouched original.
- **Replay** re-interprets a range from the archive: *Fill gaps* adds whatever is missing (safe to repeat), and
  *Rebuild* re-creates a range with the current catalog, starting from the last daily snapshot so the diffs are right.

![Archive panel: bucket, objects uploaded, compressed size, records archived, write-once retention of 30 days, and the Replay from the archive form with Fill gaps mode and a UTC range](archive-replay.jpg)

### 3. Investigations

Live data covers a short window (90 days by default). For anything older, an **investigation** replays a range of
whole days from the archive into a separate database, estimates its size first, and opens it in the same Activity
page with search, filters, raw records and CSV export. Live data is never touched, and an investigation expires
on its own.

### 4. Each team sees its own part

Every audited cluster also runs a small **audit API**, aggregated into that cluster's Kubernetes API and authorized by
its RBAC. A cluster owner sees that cluster's trail, a project member sees the namespaces of their projects, and
everyone sees what they did themselves, sign-ins included. Per-cluster ingest tokens mean a compromised cluster can't
write, or read, anyone else's trail.

### 5. Noise you can see and switch off

Audit volume is dominated by a handful of identities, and the Collectors page ranks them:

![Busiest sources table: an operator service account that patches the same ClusterRepo and Secrets about 19,000 and 12,000 times an hour, and a device controller that updates PCI device status about 7,500 times an hour, each with a Copy drop rule button](busiest-sources.jpg)

Two of our top sources were no-op writes: an operator re-applying an unchanged ClusterRepo and its Secrets every one
or two seconds, and a controller rewriting PCI device status every 20 seconds whether or not it changed. Both look
like bugs in those components, and both are now on our list to report upstream. Meanwhile, **Copy drop rule** turns
a row into a collector rule that discards that pattern on the node, before it costs network or disk. People's actions
are always kept. Each cluster also has an ingest rate limit, so one noisy cluster is slowed down and flagged instead
of crowding out the others, and a collector that falls behind its node's log rotation reports a **gap**.

## Scale test: 54 clusters

To find out what this costs at fleet scale, we needed many real clusters with real audit logs, all managed by Rancher.

### Provisioning with the audit log on from the start

Rancher provisioned every cluster (K3s v1.36) from a template that turns on the API server's audit log at creation
time. Two fields of the provisioning `Cluster` do it: `machineGlobalConfig` adds the `kube-apiserver` audit arguments,
and `machineSelectorFiles` drops the audit policy onto every node from a Secret:

```yaml
spec:
  kubernetesVersion: v1.36.6+k3s1
  rkeConfig:
    machineGlobalConfig:
      kube-apiserver-arg:
        - audit-policy-file=/var/lib/rancher/k3s/server/rancher-audit-policy.yaml
        - audit-log-path=/var/lib/rancher/k3s/server/logs/audit.log
        - audit-log-maxage=7
        - audit-log-maxbackup=3
        - audit-log-maxsize=100
    machineSelectorFiles:
      - fileSources:
          - secret:
              name: rancher-audit-policy
              items:
                - key: policy.yaml
                  path: /var/lib/rancher/k3s/server/rancher-audit-policy.yaml
                  permissions: "0600"
```

We created clusters in waves of ten across three providers: SUSE Virtualization on x86_64, SUSE Virtualization on a
3-node ARM64 cluster, and Amazon EC2 (t4g.medium, SLES 16.1). Most clusters were Ready in 4–7 minutes. Between waves,
a script waited for Rancher's datastore to settle; a wave of ten new clusters is a short, sharp burst of work for
Rancher, and waiting a few minutes between waves keeps it that way.

![Rancher Cluster Management listing 62 clusters, including the scale-test clusters on SUSE Virtualization (ARM64), all Active](clusters-list.jpg)

### One Fleet bundle for every cluster

Each cluster's collector needs that cluster's ID. Fleet's values templating fills it in from the cluster's labels, so
one bundle, targeted at `scale-test=true`, deploys the collector everywhere:

```yaml
helm:
  chart: ./chart
  releaseName: rancher-audit-collector
  values:
    cluster:
      id: '${ get .ClusterLabels "management.cattle.io/cluster-name" }'
      name: '${ get .ClusterLabels "management.cattle.io/cluster-display-name" }'
    auditLogDir: /var/lib/rancher/k3s/server/logs
    ingest:
      url: https://rancher.example.com:31443/ingest
      existingSecret: ingest-token
```

Only one per-cluster step is left, the token: an onboarding script reads each cluster's token from Rancher and creates
the `ingest-token` Secret in that cluster. A second bundle deployed the load: a small workload that patches a
ConfigMap, and every twelfth time creates and deletes another, on a timer we stepped from 5 s down to 0.5 s.

### It audited its own test

During one wave, a few new clusters registered while Rancher was busy and their agents kept retrying with a
bootstrap token Rancher no longer accepted. Before we had looked at a single log, the Activity page already showed
it: a stream of *Authentication failed* events from those machines, with source address, client and the exact
request.

![Event detail: Authentication failed, a request without valid credentials tried to read connect agent on Rancher (local), HTTP 401, with the source address blurred and the raw Rancher audit record](agent-auth-failed.jpg)

## Profile: what it costs

We sampled every 60 seconds: `kubectl top`, the interpreter's counters, cgroup I/O of the interpreter, Rancher and
the Kubernetes datastore on the Rancher node, and, on three sample clusters, the audit log size, the K3s process's
writes and the collector's network counters. We profiled the 46 clusters that were online at the time.

### Per audited cluster

| Component | CPU | Memory |
|---|---|---|
| Collector (one per control-plane node) | 6–8m | 9–17 MiB |
| Audit API (2 replicas) | 2m | 22–25 MiB |
| *For comparison:* Rancher cattle-cluster-agent | 8–25m | 740–880 MiB |
| *For comparison:* fleet-agent | 2–6m | 66–85 MiB |

| Workload timer | Records/s per cluster | Upload to Rancher per cluster |
|---|---|---|
| 2 s | ~1.0 | ~2.1 KiB/s |
| 1 s | ~1.0 | ~2.4 KiB/s |
| 0.5 s | ~1.8 | ~2.8 KiB/s |

Collectors send straight to the interpreter's ingest endpoint over HTTPS, not through Rancher's agent tunnel. Call it
**0.2–0.25 GB per cluster per day**.

### Is etcd in the blast radius?

Rancher Audit Trail never writes to etcd; the collector only reads a file. API servers write the audit log itself,
usually to etcd's disk, so that is the part to watch. On these clusters it grew by **1–2 KiB/s** in
append-only, sequential writes, next to 100–170 KiB/s and ~280 write calls per second from the Kubernetes datastore
itself. On very busy API servers, keep the audit log directory on its own disk, or lower the policy level for noisy
resources.

### On Rancher

| Load (46 clusters) | Interpreter CPU | Interpreter memory | Interpreter write IOPS | Datastore write IOPS |
|---|---|---|---|---|
| ~115 records/s | ~0.34 | 66–130 MiB (one 545 MiB peak) | ~107 | ~69 |
| ~150 records/s | ~0.41 | ~130 MiB | ~207 | ~76 |

CPU and memory stay small. **IOPS don't**: the interpreter commits one transaction per collector request, so its
writes scale with the number of collectors, and at ~150 records/s it wrote 2–3 times as many IOPS as Rancher's own
datastore. That is fine on separate storage, and a bad neighbour on the same disk. Our sizing guide now says so,
the chart has a storage-class field for it right in Rancher's install form, and batching commits across collectors is
the next optimization.

## T-shirt sizes

Both charts now take a `size`. In Rancher's Apps page it appears as **Deployment size** and **Collector size**:

| Size | Clusters | Control-plane nodes | Records/s | Interpreter requests / limits | Volume |
|---|---|---|---|---|---|
| small | up to 10 | 25 | ~50 | 100m, 128 Mi / 1 CPU, 512 Mi | 10 Gi |
| medium | up to 50 | 100 | ~200 | 250m, 256 Mi / 2 CPU, 1 Gi | 20 Gi |
| large | up to 150 | 300 | ~600 | 500m, 512 Mi / 4 CPU, 2 Gi | 50 Gi |
| xlarge | up to 400 | 800 | ~1,500 | 1 CPU, 1 Gi / 6 CPU, 4 Gi | 100 Gi |

`small` and `medium` are measured; `large` and `xlarge` are extrapolated from the cost per record and per collector.
For storage, plan **3–4 write IOPS per collector** on low-latency storage.

## What the test changed

- **Collectors page.** With 58 collectors the table pushed everything else off the screen. It now leads with a
  one-line summary (*58 collectors on 52 clusters: 46 stale, 1 with gaps*), sorts problem collectors first, has a
  filter box, and gets pages above 15 collectors. A collector that hasn't called in for five minutes is marked
  **Stale** with how long it has been silent, so a cluster that stops reporting stands out instead of quietly
  leaving a hole in the trail. Right after we deleted the test clusters, it looked like this:

![Collectors page filtered on scale-hai: summary 58 collectors on 52 clusters with 46 stale and 1 with gaps, and every listed collector marked Stale with No contact for 48m](collectors-no-contact.jpg)

- **Sizing.** T-shirt sizes in both charts, a storage-class question in the install form, and a sizing guide with the
  numbers above.
- **IOPS.** Group commits in the interpreter are next.

## Takeaways

- Auditing a cluster is cheap where it matters: a few millicores and megabytes per node, and a few KiB/s on the wire.
- Turn the audit log on when Rancher creates the cluster (`machineGlobalConfig` + `machineSelectorFiles`), and deploy
  the agent with one Fleet bundle; nothing in the setup grows with the number of clusters except tokens.
- Size the backend by IOPS, not by CPU, and give it its own storage.
- Make noise visible: the busiest-sources view found two misbehaving controllers in our lab within minutes.
