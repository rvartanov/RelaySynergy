# RelaySynergy brand

The approved artwork of RelaySynergy. Use these files; never draw a new logo.

A voice wave that ends in a dot: what you say, passed on to the one who answers. Chosen by the
maintainer on 23-12-2026 from three proposals. It follows the vector style of the MegaVibe design
system (`docs/artwork.md` there): a rounded tile, the MegaVibe gradient and lime.

| File | Use |
|---|---|
| `mark-dark.svg` | the mark on a dark tile; the default, and the source of every icon |
| `mark-light.svg` | the mark on a white tile, for light surroundings |
| `icons/` | favicons, apple-touch icon, 192 and 512 px icons, maskable icon, web manifest |

## Source and rights

Own work for this project, drawn as SVG with the help of an AI (Claude), without artwork or
fonts of others. Same licence as the rest of the repository.

## Making the icons again

Render `mark-dark.svg` to a 1024 px PNG with a transparent background, then, with the design
system beside this repository:

```bash
python3 ../design-system/tools/app_icons.py relaysynergy-1024.png brand/icons --name RelaySynergy \
  --background "#05070f" --svg brand/mark-dark.svg --url-prefix /icons/
```

Copy the files the pages use to `web/icons/`; `test_style.py` checks that the copies are the same.
`web/icons/megavibe.svg` is the MegaVibe mark, copied from the design system
(`brand/megavibe/mark-dark.svg`).
