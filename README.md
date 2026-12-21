# IBM Plex desktop fonts

Personal desktop fork of [IBM Plex](https://github.com/IBM/plex), containing complete TrueType fonts only.

| Family | TTF files |
| --- | --- |
| Sans | [fonts/sans](fonts/sans/) |
| Serif | [fonts/serif](fonts/serif/) |
| Mono | [fonts/mono](fonts/mono/) |
| Math | [fonts/math](fonts/math/) |

Open the `.ttf` files in your desktop font manager to install them. Reinstall them after updating existing fonts.

The ordinary Sans, Serif, and Mono families use the heavier Text (450) design for Regular and Italic. These faces retain their original names and weight-400 metadata so applications selecting the default family style get the Text appearance automatically. The separately named Text files retain their 450 metadata.

All Sans, Serif, and Mono italics use the single-storey `g` and its accented forms by default. The `ss02` alternates are built into their character mappings, so no application feature setting is needed.

Standard ligatures (`liga`) are enabled in Serif, including its native `fi` and `fl` substitutions. They are disabled in Sans and Math; Mono has no standard ligatures.

Sans and Serif mirror forward-slash kerning for backslashes, including `/A` and `A\`, `V/` and `\V`, and repeated slashes. Existing backslash adjustments are preserved. Where a mirrored pair would crowd an accent or descender, the backslash gets extra clearance.

Repeated `<<` and `>>` pairs are tightened symmetrically in Sans and Serif, including longer runs. Each character remains a separate glyph.

Sans and Serif use proportional figures by default, including oldstyle figures (`onum`). They adjust spacing in pairs such as `17`, `74`, `7.` and `7,`. Enable **tabular figures** (`tnum`) for equal-width digits and aligned decimals in columns. Both modes support slashed and dotted zeros.

Sans and Serif use the existing ratio glyph (`∶`) for a colon directly between digits, as in `1:1` or `12:34`. This contextual alternate (`calt`) is enabled by default; other colons keep their usual appearance. It also works with alternate digit styles. Mono and Math do not apply this substitution.

After replacing TTFs with upstream versions, reapply these defaults:

```sh
python3 -m pip install -r requirements.txt
python3 scripts/customize-fonts.py
```

To verify the font defaults, run `python3 -m unittest discover -s tests`. Shaping checks require the HarfBuzz `hb-shape` command.

The fonts retain their original licenses; see [LICENSE.txt](LICENSE.txt) and the license files in each family folder.
