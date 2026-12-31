"""Apply desktop TTF defaults, including numeric colons in Sans and Serif.

Requires fonttools. Run again after replacing fonts with upstream builds.
"""

from collections import Counter
from copy import deepcopy
from io import BytesIO
from math import ceil
from pathlib import Path

from fontTools.otlLib.builder import (
    buildCoverage,
    buildLookup,
    buildPairPosGlyphsSubtable,
    buildSingleSubstSubtable,
    buildValue,
)
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.DefaultTable import DefaultTable
from fontTools.ttLib.tables import otTables


FONTS = Path(__file__).resolve().parents[1] / "fonts"
SUPPORTED_FAMILIES = {"sans", "serif"}


def enable_italic_ss02(font):
    if not font["OS/2"].fsSelection & 1:
        return False

    substitutions = {}
    gsub = font["GSUB"].table
    lookup_indexes = {
        index
        for feature in gsub.FeatureList.FeatureRecord
        if feature.FeatureTag == "ss02"
        for index in feature.Feature.LookupListIndex
    }

    for index in lookup_indexes:
        lookup = gsub.LookupList.Lookup[index]

        for subtable in lookup.SubTable:
            if lookup.LookupType == 7:
                subtable = subtable.ExtSubTable

            mapping = getattr(subtable, "mapping", None)

            if mapping is None:
                raise ValueError("Unsupported ss02 substitution")

            substitutions.update(mapping)

    changed = False

    # Update Unicode and legacy maps while retaining the original glyphs.
    for table in font["cmap"].tables:
        for character, glyph in table.cmap.items():
            if glyph in substitutions:
                table.cmap[character] = substitutions[glyph]
                changed = True

    return changed


def disable_standard_ligatures(font):
    changed = False

    # Keep feature indices and lookups intact for other OpenType features.
    for feature in font["GSUB"].table.FeatureList.FeatureRecord:
        if feature.FeatureTag == "liga" and feature.Feature.LookupListIndex:
            feature.Feature.LookupListIndex = []
            feature.Feature.LookupCount = 0
            changed = True

    return changed


def enable_standard_ligatures(font):
    cmap = font.getBestCmap()
    standard_glyphs = {
        cmap[codepoint] for codepoint in range(0xFB00, 0xFB07) if codepoint in cmap
    }
    gsub = font["GSUB"].table
    indexes = set()

    # Recover the original standard-ligature lookups without enabling the
    # separate ligature lookups used for combining-mark composition.
    for index, lookup in enumerate(gsub.LookupList.Lookup):
        for subtable in lookup.SubTable:
            lookup_type = lookup.LookupType

            if lookup_type == 7:
                lookup_type = subtable.ExtensionLookupType
                subtable = subtable.ExtSubTable

            if lookup_type != 4:
                continue

            if any(
                record.LigGlyph in standard_glyphs
                for records in subtable.ligatures.values()
                for record in records
            ):
                indexes.add(index)

    if not indexes:
        raise ValueError("No standard ligature substitutions found")

    changed = False

    for feature in gsub.FeatureList.FeatureRecord:
        if feature.FeatureTag != "liga":
            continue

        enabled = sorted(set(feature.Feature.LookupListIndex) | indexes)

        if feature.Feature.LookupListIndex != enabled:
            feature.Feature.LookupListIndex = enabled
            feature.Feature.LookupCount = len(enabled)
            changed = True

    return changed


def add_substitution(gsub, tag, subtable):
    features = gsub.FeatureList.FeatureRecord
    matching = [record.Feature for record in features if record.FeatureTag == tag]
    lookup_index = len(gsub.LookupList.Lookup)
    gsub.LookupList.Lookup.append(buildLookup([subtable]))
    gsub.LookupList.LookupCount = len(gsub.LookupList.Lookup)

    language_systems = []

    for record in gsub.ScriptList.ScriptRecord:
        if record.Script.DefaultLangSys is not None:
            language_systems.append(record.Script.DefaultLangSys)

        language_systems.extend(item.LangSys for item in record.Script.LangSysRecord)

    if matching:
        for feature in matching:
            feature.LookupListIndex.append(lookup_index)
            feature.LookupCount = len(feature.LookupListIndex)
    else:
        if getattr(gsub, "FeatureVariations", None) is not None:
            raise ValueError("Variable GSUB features are not supported")

        # Feature records must remain sorted. Adjust references to shifted ones.
        feature_index = next(
            (index for index, record in enumerate(features) if record.FeatureTag > tag),
            len(features),
        )
        record = otTables.FeatureRecord()
        record.FeatureTag = tag
        record.Feature = otTables.Feature()
        record.Feature.FeatureParams = None
        record.Feature.LookupListIndex = [lookup_index]
        record.Feature.LookupCount = 1
        features.insert(feature_index, record)
        gsub.FeatureList.FeatureCount = len(features)

        for language in language_systems:
            language.FeatureIndex = [
                index + (index >= feature_index) for index in language.FeatureIndex
            ]

            if language.ReqFeatureIndex != 0xFFFF and language.ReqFeatureIndex >= feature_index:
                language.ReqFeatureIndex += 1

    indexes = {index for index, record in enumerate(features) if record.FeatureTag == tag}

    for language in language_systems:
        language.FeatureIndex = sorted(set(language.FeatureIndex) | indexes)
        language.FeatureCount = len(language.FeatureIndex)


def make_figures_proportional(font, family):
    gsub = font["GSUB"].table

    if any(record.FeatureTag == "tnum" for record in gsub.FeatureList.FeatureRecord):
        return False

    # Left and right trims in Plex's 1000-unit em. Keep room between the
    # broad foot of Sans 1 and the lower curve of 3, especially in Bold.
    # Leave 0 (including its alternates) and 4 at their full width.
    trims = {
        "1": (26, 12) if family == "sans" else (34, 30),
        "2": (16, 16),
        "3": (0, 22) if family == "sans" else (18, 18),
        "5": (14, 14),
        "6": (6, 6),
        "7": (24, 24),
        "8": (4, 4),
        "9": (6, 6),
    }

    # Ease off the sidebearing reductions as the strokes get heavier.
    weight = font["OS/2"].usWeightClass
    scale = 1 - max(0, weight - 450) / 750
    cmap = font.getBestCmap()
    glyf = font["glyf"]
    metrics = font["hmtx"]
    tabular_width = metrics[cmap[ord("0")]][0]
    substitutions = {}

    for digit, (left, right) in trims.items():
        inset = round(left * scale)
        reduction = inset + round(right * scale)

        for suffix in ("", ".tosf"):
            name = cmap[ord(digit)] + suffix
            tabular = name + ".tnum"
            glyph = glyf[name]
            width, lsb = metrics[name]

            if glyph.isComposite() or tabular in glyf:
                raise ValueError(f"Unexpected Plex figure: {name}")

            # A few oldstyle widths differ slightly from the face's zero.
            glyf[tabular] = deepcopy(glyph)
            metrics[tabular] = (tabular_width, lsb)
            substitutions[name] = tabular

            glyph.coordinates.translate((-inset, 0))
            glyph.xMin -= inset
            glyph.xMax -= inset
            metrics[name] = (width - reduction, lsb - inset)

    # Refresh cached glyph IDs before building coverages for the new glyphs.
    font.setGlyphOrder(glyf.glyphOrder)
    add_substitution(gsub, "tnum", buildSingleSubstSubtable(substitutions))

    return True


def numeric_glyphs(font):
    cmap = font.getBestCmap()
    digits = {cmap[ord(digit)] for digit in "0123456789"}
    substitutions = {}

    # Number features run before our lookup. Include their oldstyle, slashed
    # zero, and other digit forms so the context still matches afterward.
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for subtable in lookup.SubTable:
            if lookup.LookupType == 7:
                subtable = subtable.ExtSubTable

            for source, target in getattr(subtable, "mapping", {}).items():
                substitutions.setdefault(source, set()).add(target)

            for source, targets in getattr(subtable, "alternates", {}).items():
                substitutions.setdefault(source, set()).update(targets)

    while True:
        expanded = digits | {
            target for source in digits for target in substitutions.get(source, ())
        }

        if expanded == digits:
            return digits

        digits = expanded


def add_numeric_colon(font):
    cmap = font.getBestCmap()
    colon = cmap[ord(":")]
    ratio = cmap[0x2236]
    # The tnum lookup always runs after the numeric-colon lookup.
    digits = {name for name in numeric_glyphs(font) if not name.endswith(".tnum")}
    gsub = font["GSUB"].table
    features = gsub.FeatureList.FeatureRecord
    calt_features = [record.Feature for record in features if record.FeatureTag == "calt"]

    for feature in calt_features:
        for index in feature.LookupListIndex:
            lookup = gsub.LookupList.Lookup[index]

            if lookup.LookupType != 8 or lookup.LookupFlag or len(lookup.SubTable) != 1:
                continue

            subtable = lookup.SubTable[0]

            if (
                subtable.Coverage.glyphs == [colon]
                and subtable.Substitute == [ratio]
                and len(subtable.BacktrackCoverage) == 1
                and len(subtable.LookAheadCoverage) == 1
                and set(subtable.BacktrackCoverage[0].glyphs) == digits
                and set(subtable.LookAheadCoverage[0].glyphs) == digits
            ):
                return False

    # Equivalent feature rule: rsub @digits colon' @digits by uni2236;
    glyph_map = font.getReverseGlyphMap()
    subtable = otTables.ReverseChainSingleSubst()
    subtable.Format = 1
    subtable.Coverage = buildCoverage([colon], glyph_map)
    subtable.BacktrackCoverage = [buildCoverage(digits, glyph_map)]
    subtable.BacktrackGlyphCount = 1
    subtable.LookAheadCoverage = [buildCoverage(digits, glyph_map)]
    subtable.LookAheadGlyphCount = 1
    subtable.Substitute = [ratio]
    subtable.GlyphCount = 1
    add_substitution(gsub, "calt", subtable)

    return True


def explicit_pairs(subtable):
    return {
        (first, pair.SecondGlyph): (pair.Value1, pair.Value2)
        for first, pair_set in zip(subtable.Coverage.glyphs, subtable.PairSet)
        for pair in pair_set.PairValueRecord
    }


def set_kerning_pairs(subtable, adjustments, glyph_map):
    pairs = explicit_pairs(subtable)
    updates = {
        pair: (buildValue({"XAdvance": advance}), None)
        for pair, advance in adjustments.items()
    }

    if all(pairs.get(pair) == values for pair, values in updates.items()):
        return False

    # Rebuild in one pass so glyphs sharing a PairSet can diverge safely.
    pairs.update(updates)
    result = buildPairPosGlyphsSubtable(pairs, glyph_map, 4, 0)
    subtable.Coverage = result.Coverage
    subtable.PairSet = result.PairSet
    subtable.PairSetCount = result.PairSetCount

    return True


def slash_pairs(subtables, slashes, glyph_map):
    # A lookup applies only the first matching subtable, even for a zero
    # adjustment. Explicit exceptions precede the class-based pairs in Plex.
    pairs = {}

    for subtable in subtables:
        if subtable.Format == 1:
            for pair, (value, _) in explicit_pairs(subtable).items():
                if slashes.intersection(pair):
                    pairs.setdefault(pair, value.XAdvance)

            continue

        for first in subtable.Coverage.glyphs:
            row = subtable.ClassDef1.classDefs.get(first, 0)
            records = subtable.Class1Record[row].Class2Record

            for second in glyph_map if first in slashes else slashes:
                col = subtable.ClassDef2.classDefs.get(second, 0)
                pairs.setdefault((first, second), records[col].Value1.XAdvance)

    return {pair: value for pair, value in pairs.items() if value}


def backslash_clearance(font, backslash):
    # Shear the outlines so the backslash is vertical. Measuring the bounds
    # in this space catches overhanging accents and descenders such as f and j.
    coords = font["glyf"][backslash].coordinates
    bottom, _, top, _ = sorted(coords, key=lambda point: (point[1], point[0]))
    slope = (bottom[0] - top[0]) / (top[1] - bottom[1])
    glyphs = font.getGlyphSet()

    def bounds(name):
        pen = BoundsPen(glyphs)
        glyphs[name].draw(TransformPen(pen, (1, 0, slope, 1, 0, 0)))

        return pen.bounds

    left, _, right, _ = bounds(backslash)

    def clearance(first, second):
        if first == backslash:
            return glyphs[first].width + bounds(second)[0] - right

        return glyphs[first].width + left - bounds(first)[2]

    return clearance


def kerning_subtables(gpos):
    # FontTools may wrap a pair lookup in an extension when GPOS grows.
    lookups = {
        index
        for feature in gpos.table.FeatureList.FeatureRecord
        if feature.FeatureTag == "kern"
        for index in feature.Feature.LookupListIndex
    }

    for index in sorted(lookups):
        lookup = gpos.table.LookupList.Lookup[index]

        if lookup.LookupType not in (2, 9):
            continue

        subtables = []

        for subtable in lookup.SubTable:
            if lookup.LookupType == 9:
                if subtable.ExtensionLookupType != 2:
                    continue

                subtable = subtable.ExtSubTable

            if subtable.ValueFormat1 == 4 and subtable.ValueFormat2 == 0:
                subtables.append(subtable)

        if subtables and subtables[0].Format == 1:
            yield subtables


def match_slash_kerning(font, outlines):
    gpos = font.get("GPOS")

    if gpos is None or gpos.table.FeatureList is None:
        return False

    cmap = font.getBestCmap()
    slash = cmap[ord("/")]
    backslash = cmap[ord("\\")]
    glyph_map = font.getReverseGlyphMap()
    changed = False
    clearance = None

    for subtables in kerning_subtables(gpos):
        pairs = slash_pairs(subtables, {slash, backslash}, glyph_map)
        updates = {}

        for (first, second), advance in pairs.items():
            if first == second == slash:
                updates[backslash, backslash] = advance
                continue

            if slash not in (first, second) or backslash in (first, second):
                continue

            # Mirror the order as well as the slash. Keep native backslash
            # adjustments, including the Bulgarian Cyrillic exceptions.
            target = (second, backslash) if first == slash else (backslash, first)

            if target in pairs:
                continue

            if advance < 0:
                if clearance is None:
                    clearance = backslash_clearance(outlines, backslash)

                advance = max(advance, ceil(20 - clearance(*target)))

            if advance:
                updates[target] = advance

        if updates:
            changed = set_kerning_pairs(subtables[0], updates, glyph_map) or changed

    return changed


def figure_kerning(font, family, oldstyle):
    # Regular uses the Text outlines. Leave more room as strokes thicken
    # between Text (450) and Bold (700), especially at the foot of 1.
    weight = font["OS/2"].usWeightClass
    fraction = max(0, weight - 450) / 250
    italic = font["OS/2"].fsSelection & 1

    def blend(text, bold):
        return round(text + fraction * (bold - text))

    pairs = {
        "15": blend(-18, -8),
        "16": -22,
        "17": -60 if oldstyle else -48,
        "18": -12,
        "19": blend(-56, -40),
        "31": 10,
        "47": -40,
        "49": -28,
        "57": -24,
        "59": -24 if oldstyle else -32,
        "67": -20 if oldstyle else -50,
        "73": -12,
        "74": -60,
        "75": -12,
        "76": -22 if oldstyle else -32,
    }

    # Leave room before 1 in the middle of numbers like 1415 and 1516.
    if oldstyle:
        pairs.update({"41": 12, "51": 8, "61": 4, "63": -34})

        if family == "sans":
            pairs.update({"13": blend(-36, -4), "14": 10, "23": -22, "93": -20})
        else:
            pairs["13"] = blend(-12, 0) if italic else blend(-32, -14)
    else:
        pairs.update({"24": -18, "69": -38})

        if family == "sans":
            pairs["13"] = -20 if italic else blend(-18, 14)
            pairs.update({"14": blend(-16, 6), "41": 2, "51": 4, "61": -12, "93": -22})
        else:
            pairs.update({"13": blend(-24, -12), "14": -42, "41": -18, "51": -6, "61": -18})

    return pairs


def kern_desktop_pairs(font, family):
    gpos = font.get("GPOS")

    if gpos is None or gpos.table.FeatureList is None:
        return False

    glyph_map = font.getReverseGlyphMap()
    cmap = font.getBestCmap()
    pairs = {(cmap[ord(ch)], cmap[ord(ch)]): -100 for ch in "<>"}

    # The tabular alternates bypass these pairs, including decimal punctuation.
    for suffix in ("", ".tosf"):
        adjustments = figure_kerning(font, family, oldstyle=bool(suffix))
        adjustments.update({"7.": -100, "7,": -100, ".7": -50, ",7": -50})

        if not suffix:
            # Lining 9 leaves more room near the baseline than oldstyle 9.
            adjustments.update({"9.": -42, "9,": -42, ".9": -28, ",9": -28})

        for pair, advance in adjustments.items():
            first, second = (cmap[ord(ch)] + (suffix if ch.isdigit() else "") for ch in pair)
            pairs[first, second] = advance

    # Use the final pair-positioning lookup so these explicit pairs take
    # precedence over its class-based fallback without replacing other pairs.
    lookups = list(kerning_subtables(gpos))

    if not lookups:
        raise ValueError("No suitable kerning lookup for desktop pairs")

    # Start from the native class value on every run. Only plain LT gets
    # the exception, leaving the spacing of accented letters intact.
    left, right = cmap[ord("L")], cmap[ord("T")]

    for subtable in lookups[-1]:
        if subtable.Format != 2 or left not in subtable.Coverage.glyphs:
            continue

        row = subtable.ClassDef1.classDefs.get(left, 0)
        col = subtable.ClassDef2.classDefs.get(right, 0)
        native = subtable.Class1Record[row].Class2Record[col].Value1.XAdvance
        pairs[left, right] = native - (20 if family == "sans" else 14)
        break
    else:
        raise ValueError("Missing LT kerning class")

    return set_kerning_pairs(lookups[-1][0], pairs, glyph_map)


def customize_font(path):
    family = path.parent.name

    if family not in SUPPORTED_FAMILIES:
        return False

    with TTFont(path, recalcBBoxes=False, recalcTimestamp=False) as font:
        gsub = font.get("GSUB")

        if gsub is None or gsub.table.FeatureList is None:
            return False

        italic_changed = enable_italic_ss02(font)
        gsub_changed = (
            enable_standard_ligatures(font)
            if family == "serif"
            else disable_standard_ligatures(font)
        )
        gsub_changed = add_numeric_colon(font) or gsub_changed
        gsub_changed = make_figures_proportional(font, family) or gsub_changed

        # Measuring the outlines expands composite glyphs. Keep this
        # separate so saving a kerning edit preserves the original glyf.
        with TTFont(path) as outlines:
            kerning_changed = match_slash_kerning(font, outlines)

        kerning_changed = kern_desktop_pairs(font, family) or kerning_changed

        if not any((italic_changed, gsub_changed, kerning_changed)):
            return False

        if not gsub_changed:
            # Avoid recompiling feature tables when only character maps change.
            original_gsub = DefaultTable("GSUB")
            original_gsub.data = font.reader["GSUB"]
            font["GSUB"] = original_gsub

        if not kerning_changed and "GPOS" in font:
            original_gpos = DefaultTable("GPOS")
            original_gpos.data = font.reader["GPOS"]
            font["GPOS"] = original_gpos

        if "DSIG" in font and font["DSIG"].usNumSigs:
            del font["DSIG"]

        output = BytesIO()
        font.save(output)

    path.write_bytes(output.getvalue())

    return True


def use_text_as_regular(directory):
    changed = []

    if directory.name not in SUPPORTED_FAMILIES:
        return changed

    prefix = f"IBMPlex{directory.name.title()}"

    for variant, target_variant in (("Text", "Regular"), ("TextItalic", "Italic")):
        source = directory / f"{prefix}-{variant}.ttf"

        if not source.exists():
            continue

        target = directory / f"{prefix}-{target_variant}.ttf"

        with TTFont(source, recalcBBoxes=False, recalcTimestamp=False) as font, TTFont(target) as regular:
            # Keep the normal family's identity and style links so applications
            # requesting Regular/400 receive the heavier Text design.
            font["name"] = deepcopy(regular["name"])
            font["OS/2"].usWeightClass = 400
            font["OS/2"].fsSelection = regular["OS/2"].fsSelection
            font["head"].macStyle = regular["head"].macStyle

            if "DSIG" in font and font["DSIG"].usNumSigs:
                del font["DSIG"]

            output = BytesIO()
            font.save(output)

        data = output.getvalue()

        if target.read_bytes() != data:
            target.write_bytes(data)
            changed.append(target)

        # Only the promoted face ships, including on repeat runs.
        source.unlink()
        changed.append(source)

    return changed


def main():
    changed = set()

    for path in sorted(FONTS.glob("*/*.ttf")):
        if customize_font(path):
            changed.add(path)

    # Promote Text only after its glyph defaults and contextual rules are ready.
    for directory in sorted(FONTS.iterdir()):
        if directory.is_dir():
            changed.update(use_text_as_regular(directory))

    counts = Counter(path.parent.name for path in changed)

    print("Updated desktop fonts:", dict(sorted(counts.items())))


if __name__ == "__main__":
    main()
