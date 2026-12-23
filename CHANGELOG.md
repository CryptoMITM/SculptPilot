# Changelog

## v1.3.0 — 2026-12-23

### Added
- **	ools/workflow.py**: unified agent workflow script for advanced scene inspection, profiling, and complex batch booleans (such as automated window cutting for multi-disc shells) via the chat bridge.
- **workflow-tool agent skill**: structured guidelines for utilizing the centralized script instead of ad-hoc temporary files.
- Local branding and avatar design assets in randing/.

### Changed
- Refreshed documentation and version bump across release artifacts.
## v1.2.1 — 2026-12-21

### Changed
- The entire add-on UI is now English: panel labels, operators, preferences, statuses and error messages.

### Added
- `examples/knob.sculta` — knurled knob with an engraved SCULPTPILOT logo (blind bottom bore, fluted rim, rim bevels).

### Docs
- README refreshed for the English UI and new screenshots.
## v1.2.0 — 2026-12-21

Initial public release.

### Added
- N-panel **SculptPilot** (`3D Viewport → N`): script picker, New / Open `.sculta` / Save, Run, preview 4-view PNG, per-run options (`--scene`, replace, collection).
- Sculta engine integration: `sculta eval --strict --json`, GLB import into a dedicated collection, `sculta_gen` tagging and clean replacement of previous results, materials preserved.
- **Chat bridge** for coding agents: file-based `%TEMP%\sculta_bridge` inbox/outbox, `alive.json` heartbeat, `sculta_send.py` client.
  - Sculta-script jobs: create/update text datablock, evaluate, import, frame in viewport, render preview.
  - Python jobs (`kind: "python"`, v1.2.0): run `bpy` code in the live scene, return `stdout`/`result`/`error`.
- Auto-detection of `sculta.exe` (`SCULTA_BIN`, `PATH`, `%LOCALAPPDATA%\sculta\bin`).
- `examples/` with ready-to-run Sculta-Pipe scripts.

### Verified
- Blender 5.2.1 LTS + Sculta v0.4.7 on Windows.
- 48-cone window cut on a 113k-poly egg shell via a Python job: exact booleans, 0 non-manifold edges, ray-verified per window.
