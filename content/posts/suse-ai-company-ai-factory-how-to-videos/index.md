---
title: "SUSE is an AI company: 80 short videos of private AI, from GPUs to agents"
date: 2026-12-03
draft: false
tags: ["suse-ai", "ai-factory", "rancher", "nvidia", "edge-ai", "agents", "mcp", "suse-virtualization"]
summary: "A free learning path of narrated how-to videos, recorded on real clusters, that shows SUSE's AI stack end to end: GPUs, models, edge AI, security, observability, the Rancher AI agent, MCP servers, and the business use cases they unlock."
images: ["og.jpg"]
---

![SUSE AI Factory videos infographic: the real lab hardware (NVIDIA A2, DGX Spark, Jetson AGX Orin, AMD Radeon edge box), the two halves of the story (Infrastructure for AI and AI for Infrastructure), the Why AI use-case track, and Harvey the mascot in his miner's hard hat and safety gear holding an AI video path clipboard](hero.jpg)

**TL;DR**

- **[suse-ai-factory-videos.5glinux.com](https://suse-ai-factory-videos.5glinux.com/)** is a free learning path of short, narrated videos about private AI on SUSE: 65 live today, growing to about 80.
- Every video is recorded on real lab clusters with real GPUs and real data: NVIDIA A2, DGX Spark (GB10), Jetson AGX Orin, and an AMD Radeon edge box. No mock-ups, no slideware demos.
- It covers both halves of the story: **Infrastructure for AI** (GPUs, models, edge, security, observability) and **AI for Infrastructure** (Liz, the Rancher AI agent, the Observability AI Assistant, and MCP servers for Linux, Rancher and Multi-Linux Manager).
- A new **Why AI · Use cases** track maps public NVIDIA customer outcomes, such as shorter queues, faster inspection and agents on private data, to working builds on the same stack: queue alerts, a store assistant, a private coding assistant, and a loading-dock demo.
- Decision makers can watch the use-case track in under 15 minutes; engineers get the exact clicks, YAML and commands behind each result.

SUSE is an AI company. Not because a slide says so, but because the stack it ships today runs the whole private AI
lifecycle: provisioning GPU clusters, serving models, deploying AI apps to hundreds of edge sites, watching tokens
and GPUs, locking down agents, and using AI to operate the infrastructure itself. I wanted to show that instead of
telling it, so I recorded it, one short video at a time, on live clusters in my lab.

![AI Factory learning path site: track list on the left, and the queue-counting video playing, with live people counts per camera zone on an AMD edge box](learning-path-site.jpg)

## What's in the learning path

Each video is one to three minutes, narrated, with subtitles and chapters, and starts from a working cluster.
Tracks build on each other:

| Track | Videos | Examples |
|---|---|---|
| Get started | 5 | The business case for private AI, installing the AI Factory extension in Rancher, a tour of the catalog and dashboard |
| Why AI · Use cases | 8 | Queue management at the edge, employee assistants on your own documents, a private coding assistant, defect inspection, AI for IT operations, a loading-dock demo |
| GPU infrastructure | 10 | GPU passthrough and vGPU slices for VMs, a GPU Kubernetes cluster from Rancher, the NVIDIA GPU Operator, RDMA between DGX Spark nodes, bursting to cloud GPU instances |
| Models and AI apps | 11 | Ollama and Open WebUI, inference endpoints, RAG, NVIDIA NIM, one API for many models, an LLM on a laptop |
| Edge AI | 16 | Registering a store box, Fleet rollouts to every store, canary models, offline stores, Elemental zero-touch onboarding, a vision agent, a private store assistant |
| Observe and secure AI | 7 | GPU and vLLM metrics, tokens and cost per app, blocking a prompt injection, locking an agent to its model endpoint, scanning AI images |
| Liz, the Rancher AI agent | 15 | Troubleshooting a failing workload, reviewing Liz's plan before it changes anything, creating VMs, building your own agent |
| MCP servers | 8 | Managing a SLES 16.1 server, driving Rancher from any agent, patching CVE-exposed systems, the Observability AI Assistant |

A few results from the recordings, all measured on screen:

- **RDMA between two DGX Spark nodes:** 111.6 Gb/s average with `ib_write_bw` after the NVIDIA Network Operator is
  installed from AI Factory.
- **One GPU, many VMs:** an NVIDIA A2 sliced into vGPU profiles, with `nvidia-smi` in the guest reporting an
  8 GiB A2-8Q.
- **Same deployment model, two GPU vendors:** a DGX Spark GB10 at about 86 TFLOPS and an AMD Radeon 8060S at about
  23 TFLOPS FP16, both scheduled as Kubernetes resources from the same Rancher.
- **A private assistant in the store:** gpt-oss-120b on the AMD edge box at about 44 tokens per second, answering
  from the store's own procedures with citations.
- **A guardrail that holds:** a jailbreak prompt gets HTTP 400 "Content blocked" at the model gateway, and an
  Observability monitor opens with evidence and a remediation guide.

## Two halves: infrastructure for AI, and AI for infrastructure

Most AI conversations stop at "where do the models run". These videos follow the whole path a platform team owns:

- **Infrastructure for AI.** SUSE Virtualization hands GPUs to VMs (passthrough or vGPU). Rancher provisions GPU
  Kubernetes clusters on premises, at the edge or in the cloud. AI Factory installs the GPU Operator, models and
  blueprints from a curated catalog built on trusted images from the Application Collection. Fleet rolls AI apps to
  every site, Elemental onboards new boxes with zero touch, Observability shows GPUs, tokens and latency, and
  NeuVector locks workloads down at runtime.
- **AI for infrastructure.** Liz, the Rancher AI agent, reads the evidence in a cluster, finds root causes and
  proposes fixes that you approve before anything changes. The Observability AI Assistant investigates an unhealthy
  service and builds dashboards from a question. MCP servers bring SLES 16.1, Rancher, Multi-Linux Manager and
  Observability into any agent, so a team can use the assistant it already has.

> [!NOTE] Self-hosted models
> Liz, the coding assistant, the store assistant and the vision agent in these videos run on self-hosted open models
> (GLM, Qwen, gpt-oss) served in the lab, so their prompts, documents and video frames stay inside. The
> Observability AI Assistant runs on the Observability service's own model provider.

## Why it matters to customers: the opportunity in public success stories

NVIDIA publishes customer stories with concrete outcomes. Read them with a platform lens and the same patterns repeat:
act in the moment, use the cameras you already have, put agents on private data, and keep regulated data inside.
Each pattern needs infrastructure that someone has to run, secure and scale. That's the opening for SUSE.

| Pattern in public stories | Public outcome figure (vendor-reported) | What the videos show on the SUSE stack |
|---|---|---|
| Store analytics from existing cameras | Queue times down 28% | A store box counts people per checkout zone, the queue chart crosses its limit, and Fleet runs the same app in every store |
| Agents on a company's own AI factory | Daily allocation planning from 3 hours to 10 minutes | Liz and the Observability agent find root causes and apply approved fixes |
| Visual inspection replacing rule-based vision | Line speed up 20%, 30x fewer wrong defect classifications | Vision models on Jetson and DeepStream, canary rollouts to one site first |
| Knowledge assistants on local hardware | Query time from 5 minutes to 2 seconds | A RAG blueprint on your documents and a store assistant that cites its sources |
| Fraud and clinical AI on own systems | Fraud detection accuracy up 20% | Models on your own GPUs behind a gateway with guardrails, token accounting and runtime security |

Those figures are the vendors' own published claims, collected from NVIDIA's customer stories and partner pages,
not measurements from my lab. Everything in the right-hand column is what I built and recorded. SUSE didn't produce
those results; what matters is that the platform those outcomes depend on is the one in the videos.

## Logistics, and beyond retail

Retail is the easy example, but the same building blocks fit a warehouse. A logistics video in the use-case track
explains the case, and a working loading-dock demo is being recorded now: read a truck's plate at the gate, track dwell time at the dock, flag idle
trucks, and flag a person in the trailer zone when no loading is scheduled, for a person to review. Industry
reporting puts manual gate check-in at 3 to 10 minutes per truck, against under 20 seconds for automated vision
gates. Manufacturing inspection, IT operations with agents, and private AI for regulated data each get their own
video too.

## How to use it

- **Decision makers:** start with [The business case for private
  AI](https://suse-ai-factory-videos.5glinux.com/#100-the-business-case-for-private-ai) and the Why AI · Use cases
  track. Each video ends with the outcome and the pieces it takes.
- **Platform and AI engineers:** follow the Infrastructure for AI tracks in order, from GPUs to models to edge, then
  the Liz and MCP tracks. Every step is a real click or command you can repeat.
- **Everyone:** the site has a Feedback button on every video. Requests for new videos are welcome.

Watch the series at [suse-ai-factory-videos.5glinux.com](https://suse-ai-factory-videos.5glinux.com/). The
companion series on SUSE Virtualization lives at
[harvester-demos.5glinux.com](https://harvester-demos.5glinux.com/).
