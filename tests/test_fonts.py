"""Verify the installed desktop defaults with HarfBuzz and the shipped TTFs."""

import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

from fontTools.ttLib import TTFont


ROOT = Path(__file__).resolve().parents[1]
FONT_PATHS = sorted((ROOT / "fonts").glob("*/*.ttf"))
TARGET_FAMILIES = {"sans", "serif"}


def shape(path, text, features=None):
    command = ["hb-shape", str(path), text, "--output-format=json"]

    if features:
        command.append(f"--features={features}")

    return json.loads(subprocess.check_output(command))


class FontDefaultsTests(unittest.TestCase):
    def test_regular_uses_text_design(self):
        for path in FONT_PATHS:
            if path.parent.name == "math" or path.stem.rsplit("-", 1)[1] not in ("Regular", "Italic"):
                continue

            variant = "TextItalic" if path.stem.endswith("-Italic") else "Text"
            source = path.with_name(f"{path.stem.rsplit('-', 1)[0]}-{variant}.ttf")

            with self.subTest(font=path.name), TTFont(path) as regular, TTFont(source) as text:
                self.assertEqual(regular["OS/2"].usWeightClass, 400)
                self.assertEqual(text["OS/2"].usWeightClass, 450)
                self.assertNotIn("Text", regular["name"].getDebugName(1))
                self.assertEqual(regular.getGlyphOrder(), text.getGlyphOrder())

                for tag in text.reader.keys():
                    if tag not in ("name", "head", "OS/2"):
                        self.assertEqual(regular.reader[tag], text.reader[tag], tag)

    def test_text_promotion_is_repeatable(self):
        promote = runpy.run_path(str(ROOT / "scripts/customize-fonts.py"))["use_text_as_regular"]

        with tempfile.TemporaryDirectory() as directory:
            for family in ("sans", "serif", "mono"):
                target = Path(directory) / family
                target.mkdir(parents=True)

                for source in (ROOT / "fonts" / family).glob("*.ttf"):
                    shutil.copyfile(source, target / source.name)

                with self.subTest(family=family):
                    self.assertEqual(promote(target), [])

    def test_customization_is_repeatable(self):
        customize = runpy.run_path(str(ROOT / "scripts/customize-fonts.py"))["customize_font"]

        with tempfile.TemporaryDirectory() as directory:
            for path in FONT_PATHS:
                with self.subTest(font=path.name):
                    target = Path(directory) / path.parent.name / path.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
                    before = hashlib.sha256(target.read_bytes()).digest()

                    self.assertFalse(customize(target))
                    self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), before)

    def test_existing_defaults(self):
        for path in FONT_PATHS:
            with self.subTest(font=path.name), TTFont(path, checkChecksums=2) as font:
                for tag in font.reader.keys():
                    font.reader[tag]

                for feature in font["GSUB"].table.FeatureList.FeatureRecord:
                    if feature.FeatureTag == "liga":
                        if path.parent.name == "serif":
                            self.assertTrue(feature.Feature.LookupListIndex)
                        else:
                            self.assertEqual(feature.Feature.LookupListIndex, [])

                if font["OS/2"].fsSelection & 1:
                    self.assertEqual(font.getBestCmap()[ord("g")], "g.alt01")

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_standard_ligatures(self):
        for path in FONT_PATHS:
            with self.subTest(font=path.name):
                default = shape(path, "fi fl")
                disabled = shape(path, "fi fl", "liga=0")
                enabled = shape(path, "fi fl", "liga=1")

                self.assertEqual(default, enabled)

                if path.parent.name == "serif":
                    with TTFont(path) as font:
                        cmap = font.getBestCmap()
                        expected = [cmap[0xFB01], cmap[ord(" ")], cmap[0xFB02]]

                    self.assertEqual([glyph["g"] for glyph in default], expected)
                    self.assertNotEqual(default, disabled)
                    self.assertEqual(len(disabled), 5)
                else:
                    self.assertEqual(default, disabled)

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_figure_spacing(self):
        digits = "0123456789"
        pairs = " ".join(a + b for a in digits for b in digits)
        runs = ("1415", "1516", "1615", "11703", "63751", "31516131", "1963676", "175931")
        samples = " ".join((pairs, *runs, "17,479.79 11:07 9,999.99"))

        for path in FONT_PATHS:
            if path.parent.name not in TARGET_FAMILIES:
                continue

            for style in ("onum=0", "onum=1"):
                with self.subTest(font=path.name, style=style):
                    # Proportional spacing must survive disabling kerning.
                    plain = shape(path, digits, f"{style},kern=0")
                    widths = [glyph["ax"] for glyph in plain]
                    self.assertGreater(len(set(widths)), 2)
                    self.assertLess(widths[1], widths[0])

                    tabular = shape(path, samples, f"{style},tnum=1")
                    self.assertEqual(tabular, shape(path, samples, f"{style},tnum=1,kern=0"))
                    self.assertEqual(len(tabular), len(samples))

                    for glyph, ch in zip(tabular, samples):
                        if ch.isdigit():
                            self.assertEqual(glyph["ax"], widths[0])
                            self.assertEqual(glyph["g"].removesuffix(".tnum"), plain[int(ch)]["g"])

                    kerned = shape(path, samples, style)
                    unkerned = shape(path, samples, f"{style},kern=0")
                    self.assertEqual(len(kerned), len(samples))
                    self.assertEqual(len(unkerned), len(samples))

                    def adjustment(pair):
                        index = samples.index(pair)

                        return kerned[index]["ax"] - unkerned[index]["ax"]

                    for pair in ("17", "19", "47", "67", "73", "74", "75", "76", "7,", ".7"):
                        self.assertLess(adjustment(pair), 0, pair)

                    for pair in ("41", "51", "61"):
                        self.assertGreaterEqual(adjustment(pair), -18, pair)

                    self.assertGreater(adjustment("31"), 0)

                    # Both neighbors of an interior digit can affect spacing.
                    for run in runs:
                        start = samples.index(run)
                        expected = [adjustment(run[i:i + 2]) for i in range(len(run) - 1)] + [0]
                        actual = [
                            kerned[i]["ax"] - unkerned[i]["ax"]
                            for i in range(start, start + len(run))
                        ]
                        self.assertEqual(actual, expected, run)

                    if path.stem.endswith("-Regular"):
                        self.assertLess(adjustment("13"), 0)

                    if style == "onum=1":
                        self.assertLess(adjustment("63"), 0)
                    else:
                        self.assertLess(adjustment("69"), 0)

                        if path.stem == "IBMPlexSans-Bold":
                            self.assertGreater(adjustment("13"), 0)

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_seven_period_kerning(self):
        for path in FONT_PATHS:
            for sample in ("7.", "7.5"):
                for numeral_style in ("onum=0", "onum=1"):
                    with self.subTest(font=path.name, sample=sample, style=numeral_style):
                        plain = shape(path, sample, f"{numeral_style},kern=0")
                        kerned = shape(path, sample, numeral_style)

                        self.assertEqual(kerned[1:], plain[1:])

                        if path.parent.name in TARGET_FAMILIES:
                            self.assertLess(kerned[0]["ax"], plain[0]["ax"])
                        else:
                            self.assertEqual(kerned, plain)

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_repeated_angle_kerning(self):
        for path in FONT_PATHS:
            for length in (2, 3, 5):
                with self.subTest(font=path.name, length=length):
                    adjustments = []

                    for character in "<>":
                        plain = shape(path, character * length, "kern=0")
                        kerned = shape(path, character * length)
                        self.assertEqual(len(kerned), length)
                        adjustments.append([
                            tuple(glyph[key] - original[key] for key in ("ax", "ay", "dx", "dy"))
                            for glyph, original in zip(kerned, plain)
                        ])

                        for glyph, original in zip(kerned[:-1], plain[:-1]):
                            self.assertGreater(glyph["ax"], 0)

                            if path.parent.name in TARGET_FAMILIES:
                                self.assertLess(glyph["ax"], original["ax"])
                            else:
                                self.assertEqual(glyph, original)

                        self.assertEqual(kerned[-1], plain[-1])

                    self.assertEqual(adjustments[0], adjustments[1])

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_repeated_slash_kerning(self):
        for path in FONT_PATHS:
            for length in (2, 3, 5):
                with self.subTest(font=path.name, length=length):
                    adjustments = []

                    for character in ("/", "\\"):
                        plain = shape(path, character * length, "kern=0")
                        kerned = shape(path, character * length)
                        self.assertEqual(len(kerned), length)
                        adjustments.append([
                            tuple(glyph[key] - original[key] for key in ("ax", "ay", "dx", "dy"))
                            for glyph, original in zip(kerned, plain)
                        ])

                    self.assertEqual(adjustments[0], adjustments[1])

                    if path.parent.name in TARGET_FAMILIES:
                        self.assertLess(adjustments[0][0][0], 0)

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_mirrored_slash_kerning(self):
        # Cover explicit pairs and class-based kerning in all three scripts.
        letters = "AÁOTVWXYovΑΤΥАТУ"
        pairs = []

        for letter in letters:
            pairs.extend(("/" + letter, letter + "\\", letter + "/", "\\" + letter))

        sample = " ".join(pairs)

        for path in FONT_PATHS:
            if path.parent.name not in TARGET_FAMILIES:
                continue

            with self.subTest(font=path.name):
                plain = shape(path, sample, "kern=0")
                kerned = shape(path, sample)
                self.assertEqual(len(kerned), len(sample))
                self.assertEqual(len(plain), len(sample))
                advances = {
                    pair: kerned[i * 3]["ax"] - plain[i * 3]["ax"]
                    for i, pair in enumerate(pairs)
                }

                self.assertLess(advances["/A"], 0)
                self.assertLess(advances["V/"], 0)
                self.assertGreater(advances["/V"], 0)

                for source, mirror in zip(pairs[::2], pairs[1::2]):
                    self.assertEqual(advances[source], advances[mirror], source)

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_backslash_overhangs(self):
        path = ROOT / "fonts" / "serif" / "IBMPlexSerif-Italic.ttf"

        for sample in ("\\f", "\\j", "f\\"):
            with self.subTest(sample=sample):
                plain = shape(path, sample, "kern=0")
                kerned = shape(path, sample)
                self.assertGreater(kerned[0]["ax"], plain[0]["ax"])

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_numeric_colons(self):
        numeric_text = " ".join(f"{left}:{right}" for left in range(10) for right in range(10))
        numeric_text += " 12:34 1:2:3 00:00:00 a1:1b (123:456)"

        for path in FONT_PATHS:
            with self.subTest(font=path.name):
                original = shape(path, numeric_text, "calt=0")

                if path.parent.name in TARGET_FAMILIES:
                    expected = shape(path, numeric_text.replace(":", "∶"), "calt=0")
                    self.assertNotEqual(expected, original)
                else:
                    expected = original

                self.assertEqual(shape(path, numeric_text), expected)
                self.assertEqual(shape(path, numeric_text, "calt=1"), expected)

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_non_numeric_colons(self):
        text = ": a:b foo:bar :1 1: a:1 1:a 1 : 1 1: 1 1 :1 1::1 1:∶:1"

        for path in FONT_PATHS:
            with self.subTest(font=path.name):
                self.assertEqual(shape(path, text), shape(path, text, "calt=0"))

    @unittest.skipUnless(shutil.which("hb-shape"), "Requires the HarfBuzz hb-shape command")
    def test_alternate_digits(self):
        for path in FONT_PATHS:
            if path.parent.name not in TARGET_FAMILIES:
                continue

            for features in (
                "onum=1", "zero=1", "ss01=1", "sups=1", "sinf=1",
                "tnum=1", "tnum=1,onum=1,zero=1", "tnum=1,ss04=1",
            ):
                with self.subTest(font=path.name, features=features):
                    expected = shape(path, "00∶12 34∶56 78∶90", f"{features},calt=0")
                    self.assertEqual(shape(path, "00:12 34:56 78:90", features), expected)


if __name__ == "__main__":
    unittest.main()
