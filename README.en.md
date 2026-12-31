# LoomCast for artists

[English manual](README.md#english) · [简体中文](README.md#简体中文) · [Windows guide](packaging/USER_GUIDE.txt) · [Releases](https://github.com/iifaneo/LoomCast/releases)

[Illustrated guide (Chinese)](https://iifaneo.github.io/LoomCast/) · [Video tutorial on Bilibili (Chinese)](https://www.bilibili.com/video/BV1ta2sznEBm)

> **Video update** · Some controls and steps have changed since the video was recorded. In v0.4.4, press `1`, `2` or `3` to toggle Perspective, Structure or Planes. The former top marker layer has been removed.

LoomCast draws perspective, structure and plane guides from a 3D pose. Open `LoomCast.exe` from the Windows bundle or use `loomcast ui` with the Python package. To switch the interface to English, click **EN** or press **Ctrl+Shift+L**.

| I want to… | Start here |
| --- | --- |
| Frame a portrait and export layers | [First drawing](README.md#start-drawing) |
| Connect an AI client or use the CLI | [Installation and MCP](README.md#install-and-connect) |
| Learn the DNA fields and landmarks | Run `loomcast-cli atlas` or read the [landmark reference](.agents/skills/fit-head-neck-dna/references/landmarks.md) |
| Fit a character to front and side views | [StarMist example](docs/examples/synthetic_character_calibration/README.md) |
| Check an existing character against the templates | [Fitting skill](.agents/skills/fit-head-neck-dna/SKILL.md) |
| Build a local copy | [Developer setup](README.md#build-from-source) |

In v0.4.4 the two built-in archives are `base_female` and `base_male`. Both are read-only. Start with a copy. English identifiers such as `Head.JawAngle` are shared by both interface languages, the CLI and MCP. Older Chinese fields are accepted on input.

The [bilingual README](README.md) contains the full English and Chinese instructions. The [DNA terms](docs/DNA_LICENSE.md) cover templates, derived characters and exported guides.
