# SculptPilot

![Blender](https://img.shields.io/badge/Blender-5.2%2B-orange)
![License](https://img.shields.io/badge/License-GPL--3.0-blue)
![Release](https://img.shields.io/badge/Release-v1.3.0-green)
![Platform](https://img.shields.io/badge/Platform-Windows-lightgrey)

**Chat-driven procedural modeling for Blender.** SculptPilot is an N-panel add-on that runs [Sculta](https://github.com/wrong-nebula/sculta) — a tiny pure-Rust solid modeling engine — right inside Blender: write a `Sculta-Pipe` script in the Text Editor, press **Run**, and a watertight parametric model appears in your scene. Even better: your coding agent (OpenCode, or any CLI agent) can build and **edit objects in the live Blender scene** for you through a simple file-based chat bridge — no MCP server setup required.

![SculptPilot in action](screenshots/panel_window.png)

## Features

- **Sculta-Pipe in the N-panel** — pick a text datablock, hit *Run*, get the model as real Blender objects (mesh + materials) in a dedicated collection.
- **Watertight by default** — every run is verified by `sculta eval --strict`: `WT=ok`, zero non-manifold edges, or you get the error text right in the panel.
- **Replace-safe re-runs** — re-running swaps the previous SculptPilot objects (tagged `sculta_gen`) without `.001` duplicates; your manual edits elsewhere are untouched.
- **Live 4-view preview** — the add-on renders a studio preview of the result directly in the panel, no render setup needed.
- **Chat bridge for agents** — an OpenCode agent can create scripts, import models, and even run arbitrary `bpy` edits (booleans, modifiers, export) in your current scene.
- **Zero GPU, tiny footprint** — Sculta is a ~1.7 MB binary; a flange with holes is modeled, verified and exported in ~4 ms.

## Requirements

- Blender **5.2 LTS** or newer (Windows; Linux/macOS should work — the add-on only shells out to `sculta.exe`/`sculta`)
- [Sculta](https://github.com/wrong-nebula/sculta/releases) **v0.4.7+** — download `sculta-windows-x86_64.zip`, no Node.js or Rust needed
- For the chat bridge: Python 3.8+ on PATH (only for the tiny `sculta_send.py` client), and an agent such as [OpenCode](https://opencode.ai)

## Installation

1. Download the latest `SculptPilot-vX.Y.Z.zip` from [Releases](../../releases/latest).
2. Blender → **Edit → Preferences → Add-ons → Install from Disk…** → pick the zip.
3. Enable **SculptPilot**.
4. Put `sculta.exe` into `%LOCALAPPDATA%\sculta\bin\` (the add-on finds it automatically), or point to it via the `sculta.exe` field in the panel / add-on preferences.
5. Open the 3D Viewport sidebar (`N`) → **SculptPilot** tab.

## Usage

1. **New** — creates `sculta_script.sculta` (a text datablock) and opens the Text Editor with a starter template.
2. Edit the script. It is [Sculta-Pipe](https://github.com/wrong-nebula/sculta) — a tiny declarative modeling language, not Python:

```sculta-pipe
units("mm")
plate = box(40, 20, 4)
  | mat("steel", color=(0.55, 0.68, 0.85), metallic=0.9, roughness=0.25)
  | cut(cyl(4, 6), at=[(-12, 0, 0), (12, 0, 0)])
  | bevel("top_rim", 0.6)
```

3. Back in the 3D Viewport, press **Run**. The result is imported into the **Sculta** collection, tagged, and framed in the viewport; a 4-view preview appears in the panel.
4. Re-run after edits — the old result is replaced cleanly.
5. **Preview** re-renders the preview without touching the scene; **Open PNG** opens the last preview externally.

More examples live in [`examples/`](examples/): a flanged plate, a ball on a stand, a 12-tooth gear, and a knurled knob with an engraved logo.

## Chat bridge — let your agent model for you

SculptPilot ships a file-based bridge (no ports, no MCP): the add-on watches `%TEMP%\sculta_bridge\inbox` and answers in `outbox`, while `sculta_send.py` (included) drops jobs there.

In OpenCode (or any shell-capable agent):

```bash
# send a Sculta script — the add-on creates the text, evaluates it and imports the result
python sculta_send.py -f examples/ball_on_stand.sculta --name ball

# check that the add-on is listening
python sculta_send.py --status
```

Response is JSON: `ok`, `status`, `objects`, `parts`, `collection`, `scene`, `preview`, `error`. Re-sending with the same `--name` overwrites the text datablock and replaces the previous objects — a natural edit loop: *ask in chat → agent sends a script → model updates in your open scene*.

Agents can also run **Python jobs** (add-on v1.3.0+): `python sculta_send.py -p job.py` executes `bpy` code in the live scene (booleans on existing objects, modifier tweaks, exports…), returning `stdout` / `result` / `error`. That is how SculptPilot was used to cut 48 windows into a Fabergé-style egg shell matching the bottom half — measured from the live mesh, cut with exact booleans, verified ray-by-ray.

See [`sculta_send.py`](sculta_send.py) for all options (`--collection`, `--view`, `--no-render`, `--single-part`, `--no-frame`, …).

## How it works

```
OpenCode agent ──┐
                 ├─► %TEMP%\sculta_bridge ──► SculptPilot (Blender add-on)
you (N-panel) ───┘                                  │
                                                    ▼
                                              sculta eval --strict
                                                    │  GLB (+ preview PNG)
                                                    ▼
                                     import_scene.gltf → "Sculta" collection
```

Sculta does watertight solid modeling with strict manifold checks; SculptPilot imports the result as regular Blender meshes with Principled materials, tags everything `sculta_gen`, and keeps a hidden cutter/history objects only when they are part of your workflow.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "sculta.exe not found" | Put `sculta.exe` in `%LOCALAPPDATA%\sculta\bin\` or set the path in the panel |
| Script error text in the panel | Read it — it is Sculta's parser/strict check output; fix the line and re-run |
| "Chat bridge not active" | Blender with SculptPilot enabled must be running; check `--status` |
| Old objects still around after re-run | They lose the `sculta_gen` tag if you renamed/duplicated them — delete manually or untick *Replace* |
| Agent edit “Пустой скрипт” on a `-p` job | Your add-on is older than v1.3.0 — update |

## Known limits & roadmap

- One-way at the geometry level: Sculta builds the solid, Blender gets the mesh — no live parametric link back into Sculta (the script in the Text Editor is the source of truth).
- glTF import means metre-scale units and Principled materials only.
- Planned: Blender **Extensions** platform packaging (`blender_manifest.toml`), Linux/macOS one-click installer checks, multi-scene bridge routing.

## Credits

- [Sculta](https://github.com/wrong-nebula/sculta) by wrong-nebula — the modeling engine doing the heavy lifting.
- Built for the [OpenCode](https://opencode.ai) agent workflow.

## License

GPL-3.0-or-later — see [LICENSE](LICENSE). Blender add-ons must be GPL-compatible because they link against Blender's Python API.
