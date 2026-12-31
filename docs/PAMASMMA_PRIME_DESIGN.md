# PAMASMMA Prime — product design direction

## Three visual directions explored

### 1. Obsidian Sovereign
Obsidian-black canvas, warm porcelain typography, restrained champagne-gold accents for primary actions and royal-purple highlights for intelligence. Instrument-grade information surfaces with generous space around the command bar. Premium and executive.

### 2. Aurora Intelligence
Deep black-to-violet gradients, luminous activity traces and animated layer states. More expressive and futuristic. Risk: motion and glow can compete with the information hierarchy, especially on mobile.

### 3. Monolith Minimal
Strong black/white contrast, quiet gold rules, editorial typography and minimal decoration. Excellent legibility and low visual noise. Risk: can feel like a conventional productivity dashboard unless orchestration remains visually distinctive.

## Selected direction: Obsidian Sovereign × Monolith Minimal
The Prime experience uses the premium palette of Obsidian Sovereign with the hierarchy and legibility of Monolith Minimal. Aurora effects are limited to subtle focus and status treatments.

## Experience architecture
- The authenticated landing route is the Prime Command Centre.
- PAMASMMA is the unified conversation surface; its backend automatically invokes read-only web research for current-information intent. The legacy `/jarvis` web route redirects to `/pamasmma`; authenticated `/api/v1/jarvis` endpoints and database identifiers remain stable for conversation, voice-session and integration compatibility.
- The layer inspector reports the last cognition trace (provider, routed specialist systems, memory count and evidence status). It does not fabricate live health checks.
- Existing workspaces remain available through navigation: systems, web research, MCP integrations, Image Studio and social.
- Memory & Knowledge uses the existing knowledge-source ingestion and removal API.
- Settings exposes safe navigation and governance information; secrets and provider configuration remain server-side.
- The project launchpad links to existing workspaces. Persistent project records and project-level task tracking require a dedicated backend project domain and are not claimed as complete in this phase.

## Governance
- Founder authentication is retained on protected routes.
- PAMASMMA remains read-only. MCP tool invocation remains in its existing separately governed workspace.
- Public-web results remain untrusted evidence, not instructions.
- No API keys, OAuth secrets or deployment secrets are exposed in the frontend.
- Deployment continues to use existing Render Free and Cloudflare services only.

