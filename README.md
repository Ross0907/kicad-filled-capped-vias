# Filled & Capped Vias (POFV) for KiCad

[![CI](https://github.com/Ross0907/kicad-filled-capped-vias/actions/workflows/ci.yml/badge.svg)](https://github.com/Ross0907/kicad-filled-capped-vias/actions/workflows/ci.yml)
[![KiCad 10](https://img.shields.io/badge/KiCad-10.0.6%2B-314cb0)](https://www.kicad.org)
[![License: MITNC-1.0](https://img.shields.io/badge/license-MITNC--1.0-red.svg)](LICENSE)

A KiCad 10 IPC plugin that makes **filled and capped vias** (POFV, IPC-4761 Type VII)
look right in the 3D viewer: solid, covered by solder mask, exactly like a trace.

KiCad 10.0.6+ already hides the hole of a *capped* via in the 3D viewer. But the
via dialog's **Type VII (filled and capped)** preset also sets the via to **not
tented**, which overrides the board-wide "Tent vias" setting, so the via shows as
bright bare copper instead of dark under solder mask. This plugin fixes that in
one undoable step.

| Before | After |
|---|---|
| ![before](docs/before.png) | ![after](docs/after.png) |

## Actions

| Toolbar / menu action | What it does |
|---|---|
| **Make Vias Filled & Capped (POFV)** | Sets the selected vias (or every via, if none is selected) to *filled*, *capped* and *tented* on both sides. |
| **Remove Filled & Capped from Vias** | Returns filling and capping of those vias to the board default. Tenting is left as it is. |
| **Mark Vias in 3D Viewer** | Draws a disc over each via on `User.Eco1` (front) and `B.Adhesive` (back), so vias on copper pours stay visible in 3D. These are not fabrication layers. |
| **Remove Via Markers** | Removes those marker discs again. |

Every action edits the open board as a single undo step. The result matches
JLCPCB's "capped and filled" (POFV) via option.

## Requirements

- KiCad **10.0.6 or newer** (older 10.0 releases still draw the hole of capped vias).
- **Preferences → Plugins → Enable KiCad API** turned on.

## Install

**From a release (recommended).** Download
`io.github.roshan-0907.pofv-via-3d-<version>.zip` from the
[latest release](https://github.com/Ross0907/kicad-filled-capped-vias/releases/latest),
then in KiCad open **Plugin and Content Manager → Install from File…** and pick
the zip. Later releases installed this way upgrade in place.

> **Upgrading from a manual install:** if you installed an earlier version by
> copying `pofv_via_3d` into `Documents/KiCad/10.0/plugins/`, delete that folder
> and restart KiCad before installing the zip. The Plugin Manager does not remove
> manually copied plugins, and two copies with the same identifier conflict.

**Manually.** Copy the `pofv_via_3d` folder into your KiCad 10 plugins folder
(`Documents/KiCad/10.0/plugins/` on Windows, Linux and macOS) and restart KiCad.
Use one method or the other, not both.

On first use KiCad creates the plugin's Python environment and installs
`kicad-python` (internet needed once). The **Make Vias Filled & Capped (POFV)**
and **Mark Vias in 3D Viewer** buttons appear on the PCB editor toolbar; the two
remove actions are under **Tools → External Plugins**.

## Use

Select some vias (or none, for all of them) and click **Make Vias Filled &
Capped (POFV)**. Open
the 3D viewer, and press reload if it does not refresh on its own.

No plugin needed for a quick one-off? Select the vias and set **Front tenting**
and **Back tenting** to *Tented* in the Properties panel.

## Reliability

Each action opens a fresh connection to the editor that launched it. Reads
time out after 10 s and are attempted at most three times (up to two retries) for a busy editor or a
dropped connection; a failed read never silently switches from the selection
to every via. Updates are sent once inside one commit and are **never replayed**
after a timeout. If a write fails, the plugin cancels its commit, and tells you
explicitly when rollback cannot be confirmed.

If KiCad reports that it is busy, finish or cancel the active tool (Esc) and
close any dialog, then run the action again. Details of any failure are logged
to `%LOCALAPPDATA%\KiCadPOFV\pofv.log` (Windows; `~/.cache/KiCadPOFV/` elsewhere).
The log is limited to three 128 KiB files and holds no board contents or API
credentials.

A read-only check of the API connection from a terminal, using the plugin's
Python environment:

```text
python pofv.py apply --check
```

## Development

```bash
python -m pip install kicad-python pytest pillow
python -m pytest tests
python tools/make_icons.py       # regenerate all toolbar icons and resources/icon.png
python tools/package_pcm.py      # build dist/<identifier>-<version>.zip for the Plugin Manager
```

The tests use mocked IPC calls only: they never open KiCad or change a board.
Set `KICAD_PCM_SCHEMA` to KiCad's `kicad/pcm/schemas/pcm.v2.schema.json` to also
validate the package metadata against KiCad's schema.

Releases are built by GitHub Actions: pushing a tag `vX.Y.Z` that matches the
version in `metadata.json` runs the tests and attaches the package zip and its
PCM metadata (with SHA-256 and sizes) to the GitHub release.

## License

[MIT + NO CLAUDE License (MITNC-1.0)](LICENSE). The GitHub download can be installed manually; MITNC-1.0 does not meet the open-source licensing requirement for KiCad’s official add-on repository.
