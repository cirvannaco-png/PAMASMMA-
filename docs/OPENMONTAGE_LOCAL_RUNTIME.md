# OpenMontage local production runtime

## What PAMASMMA integrates

OpenMontage is a local, agent-driven video-production toolkit. It is not a hosted Streamable HTTP MCP endpoint. Its own tools and pipelines are orchestrated by a coding assistant that can read project files and execute Python/Node/FFmpeg locally.

PAMASMMA's Media Studio links to the upstream project and identifies the local-runtime boundary. It does not launch shell commands on a user's device, expose a local service to the public internet, or run FFmpeg/Remotion on Render Free.

Upstream: https://github.com/OpenMontageInc/OpenMontage

## Local prerequisites

- Python 3.10 or newer.
- FFmpeg installed and available on PATH.
- A supported patched Node.js release as specified by the upstream `.node-version` file and README.
- A local agent capable of reading repository instructions and running project commands (Codex, Cursor, Claude Code, or another supported agent).
- Disk space for source media, intermediate renders and final outputs.

## Setup

Follow the upstream installation instructions rather than copying OpenMontage source into PAMASMMA:

```bash
git clone https://github.com/OpenMontageInc/OpenMontage.git
cd OpenMontage
make setup
```

If `make` is unavailable, use the current upstream README's manual Python virtual-environment, dependency, Remotion and Piper setup instructions. Do not reuse stale commands from this guide if upstream changes its supported Node/Python versions.

Open the cloned project in the local coding assistant and request a bounded job, for example:

> Create a 30-second product explainer. Use only assets with verified commercial-use licences, local Piper narration, and local rendering. Do not call paid model providers. Ask before downloading large media or replacing existing files.

## PAMASMMA hand-off procedure

1. Create and approve a creative brief in PAMASMMA.
2. Open the OpenMontage local project on the machine that will perform rendering.
3. Paste the approved brief into the local agent.
4. Require the agent to request approval before external downloads, paid API calls, or overwriting assets.
5. Inspect source attributions, licences, generated media consent, captions and final render.
6. Upload the approved output into PAMASMMA Image/Asset Studio. Keep the asset private and owned by the authenticated user.
7. Only after review, send it to the separately configured social publishing workflow.

This is a human-mediated hand-off. It is not yet an automated remote job queue or local companion API.

## Cost and licensing

OpenMontage documents no-key paths using Piper TTS, open/archive footage sources and local Remotion/HyperFrames/FFmpeg rendering. Optional image/video providers and third-party stock services may cost money or impose account limits. PAMASMMA must not enable paid providers by default.

The upstream OpenMontage project declares AGPL-3.0. PAMASMMA therefore links to and documents the separate upstream runtime instead of copying its source, skills or pipeline manifests into this repository. Review the current upstream licence and obligations before distributing a modified or network-hosted derivative.

## Acceptance boundary

A local runtime is not marked connected merely because the upstream repository can be opened. Automated integration requires a separately designed companion process with authenticated local pairing, job submission/status/cancellation, bounded file transfer, user-scoped asset ownership, audit records, explicit external-download and spend approvals, and signed result manifests. Do not expose an unauthenticated local HTTP server or create a public tunnel to make this appear connected.
