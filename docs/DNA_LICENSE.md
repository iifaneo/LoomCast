# License for LoomCast DNA templates and derived archives

This document covers the built-in Digital Node Archive (DNA) templates, the characters you create or fit from reference images, and what you may use commercially or share.

## Built-in templates

The two templates, `base_female.json` and `base_male.json`, are in `src/loomcast/assets/dna/`. They are available under the same MIT License as the code.

- **Editing.** LoomCast protects the installed templates from changes. A direct write returns `READONLY_BUILTIN`. Make a workspace copy before editing a character.
- **Commercial artwork.** You may use the generated 3D guides and exported SVG, PSD and PNG files for commercial work without attribution. This includes illustrations, comics, game concept art and teaching materials drawn using the guides.
- **Redistribution.** You may copy, modify and redistribute the templates. Keep this notice and the copyright notice with them. Identify your changes so that a modified template cannot be mistaken for an official baseline.

## Characters you create or fit

The DNA files you edit or fit in `<workspace>/dna/` are your data. LoomCast does not automatically upload, collect or send back your character parameters or reference images.

If you created the references or have the necessary rights, you may share, sell or use your resulting archives commercially under those rights. For characters owned by others or photographs used without permission, limit your use to lawful local study and practice. Check the applicable copyright and likeness rights before sharing.

## Before sharing an archive or report

1. Check `references` for private filenames and local paths such as `C:\Users\…\ref.png`. Remove identifying details.
2. Check `reports/<name>/view-*.png` for overlays that include the original artwork. Omit those files unless you have permission to publish the artwork.
3. Exclude local discovery files and settings, including `.stage_ipc.json`, `.mcp_http.json` and `.ui_settings.json`.
