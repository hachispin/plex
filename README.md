# IBM Plex desktop fonts

Personal desktop fork of [IBM Plex](https://github.com/IBM/plex) with complete TrueType fonts for Sans and Serif.

| Family | TTF files |
| --- | --- |
| Sans | [fonts/sans](fonts/sans/) |
| Serif | [fonts/serif](fonts/serif/) |

Open the `.ttf` files in your desktop font manager to install them. Reinstall them after updating existing fonts.

![Stock IBM Plex and this fork side by side, showing changes to weight, italic g, ligatures, digit spacing, numeric colons, angle brackets and backslashes](docs/comparison.svg)

Both families ship seven weights. Regular and Italic use the heavier Text (450) design while keeping their original names and weight-400 metadata. Applications get the Text appearance by default.

Sans and Serif italics use a single-storey `g` by default. The `ss02` alternate and its accented forms are built into the character mappings, so no application feature setting is needed.

Standard ligatures (`liga`) are enabled in Serif, including its native `fi` and `fl` substitutions. They are disabled in Sans.

Sans and Serif mirror forward-slash kerning for backslashes, including `/A` and `A\`, `V/` and `\V`, and repeated slashes. Existing backslash adjustments are preserved. Where a mirrored pair would crowd an accent or descender, the backslash gets extra clearance.

Repeated `<<` and `>>` pairs are tightened symmetrically in Sans and Serif, including longer runs. Each character remains a separate glyph.

Sans and Serif use proportional figures by default, including oldstyle figures (`onum`). They adjust spacing in pairs such as `17`, `74`, `7.` and `7,`. Enable **tabular figures** (`tnum`) for equal-width digits and aligned decimals in columns. Both modes support slashed and dotted zeros.

Sans and Serif use the existing ratio glyph (`∶`) for a colon directly between digits, as in `1:1` or `12:34`. This contextual alternate (`calt`) is enabled by default and also works with alternate digit styles. Other colons keep their usual appearance.

When updating from upstream, include Text and Text Italic alongside Regular and Italic in each family folder. The script applies the Text designs to the default faces and then removes the standalone Text files.

```sh
python3 -m pip install -r requirements.txt
python3 scripts/customize-fonts.py
```

To verify the font defaults, run `python3 -m unittest discover -s tests`. Shaping checks require the HarfBuzz `hb-shape` command.

The fonts retain their original licenses; see [LICENSE.txt](LICENSE.txt) and the license files in each family folder.
