#!/usr/bin/env python3
"""Add JetBrains Mono style code ligatures to Source Code Pro.

How JetBrains Mono does ligatures (and what this script copies):

  * No GSUB 'liga'. Everything lives in 'calt' (contextual alternates), so
    editors that switch ligatures off via `liga` alone still behave per their
    'calt' setting, and ligatures never form across a cell boundary the
    rules did not match.
  * A ligature spanning N characters is NOT a single N-wide glyph. The first
    N-1 characters become `SPC` (an empty glyph, one cell wide) and the LAST
    character becomes `<names>.liga`: one cell of advance, but an outline that
    reaches back over the previous N-1 cells (negative left side bearing).
    Text stays monospaced, the cursor and selection still work per character.
  * The `.liga` glyphs plus ~150 chain-context lookups (longest match first,
    with "ignore" guards so `====` or `<<<<` don't half-ligate) do the work.

This script transplants exactly that machinery from the JetBrains Mono
variable fonts into the finished Source Code Pro static fonts:

  1. Instance the JBM variable font at a weight whose stem thickness matches
     the Source Code Pro weight being built (see WEIGHT_MAP).
  2. Copy the `.liga` glyphs and `SPC` into the font (glyf for TTF, CFF for OTF).
  3. Copy the JBM `calt` lookups, deleting only the rules that mention glyphs
     Source Code Pro lacks (they could never match), remap lookup indices and
     register a `calt` feature.
  4. Rename the family (OFL Reserved Font Name 'Source' / 'JetBrains Mono'),
     update copyright, drop the now-invalid DSIG.

Usage:
  python build_ligatures.py --scp scp-release --jbm JetBrainsMono --out dist
"""
import argparse
import copy
import sys
from pathlib import Path

from fontTools.cffLib import CFFFontSet  # noqa: F401  (import check)
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.removeOverlaps import removeOverlaps
from fontTools.ttLib.tables import otTables
from fontTools.varLib import instancer

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# OFL: Adobe reserves the name "Source", JetBrains reserves "JetBrains Mono".
# A modified version may use neither. Change this to whatever you like.
FAMILY = "SCodeProLig"

# Source Code Pro weight -> JetBrains Mono `wght` whose hyphen stem thickness
# is closest (measured: SCP stems 28/38/62/72/84/104/120 units; JBM wght 100 is
# already 45 units, so the two lightest weights clamp to JBM Thin).
WEIGHT_MAP = {
    "ExtraLight": 100,
    "Light": 100,
    "Regular": 266,
    "Medium": 345,
    "Semibold": 416,
    "Bold": 496,
    "Black": 596,
}

SPACER = "SPC"
LIG_SUFFIX = ".liga"

JBM_COPYRIGHT = (
    "Ligature glyphs and contextual-alternates rules derived from JetBrains "
    "Mono, Copyright 2020 The JetBrains Mono Project Authors "
    "(https://github.com/JetBrains/JetBrainsMono)."
)
DERIVED_NOTE = "Derived from Source Code Pro with JetBrains Mono style ligatures."


# ---------------------------------------------------------------------------
# GSUB helpers
# ---------------------------------------------------------------------------

def chain_records(st):
    """All SubstLookupRecords of a ChainContextSubst subtable (formats 1-3)."""
    if st.Format == 3:
        return list(st.SubstLookupRecord)
    out = []
    if st.Format == 1:
        for rs in st.ChainSubRuleSet or []:
            for r in (rs.ChainSubRule if rs else []):
                out += list(r.SubstLookupRecord)
    elif st.Format == 2:
        for rs in st.ChainSubClassSet or []:
            for r in (rs.ChainSubClassRule if rs else []):
                out += list(r.SubstLookupRecord)
    return out


def referenced(lookup):
    """Indices of the lookups a chain lookup calls."""
    if lookup.LookupType != 6:
        return set()
    return {r.LookupListIndex for st in lookup.SubTable for r in chain_records(st)}


def rules_of(st):
    """Every rule object (anything owning a SubstLookupRecord list) of a chain subtable."""
    if st.Format == 3:
        return [st]
    out = []
    if st.Format == 1:
        for rs in st.ChainSubRuleSet or []:
            out += list(rs.ChainSubRule) if rs else []
    elif st.Format == 2:
        for rs in st.ChainSubClassSet or []:
            out += list(rs.ChainSubClassRule) if rs else []
    return out


def prune_subtable(st, lookup_type, avail):
    """Remove everything that mentions a glyph the target font lacks.

    A rule that needs an absent glyph can never match, so deleting it does not
    change behaviour. Returns the subtable, or None if nothing is left.
    """
    if lookup_type == 1:
        st.mapping = {k: v for k, v in st.mapping.items() if k in avail and v in avail}
        return st if st.mapping else None
    assert lookup_type == 6 and st.Format in (1, 3), "unexpected calt lookup shape"
    if st.Format == 3:
        for attr in ("BacktrackCoverage", "InputCoverage", "LookAheadCoverage"):
            for cov in getattr(st, attr):
                cov.glyphs = [g for g in cov.glyphs if g in avail]
                if not cov.glyphs:
                    return None
        return st
    glyphs, sets = [], []
    for g, rs in zip(st.Coverage.glyphs, st.ChainSubRuleSet):
        if g not in avail or rs is None:
            continue
        rs.ChainSubRule = [
            r for r in rs.ChainSubRule
            if all(x in avail for x in list(r.Backtrack) + list(r.Input) + list(r.LookAhead))
        ]
        if rs.ChainSubRule:
            glyphs.append(g)
            sets.append(rs)
    if not glyphs:
        return None
    st.Coverage.glyphs, st.ChainSubRuleSet = glyphs, sets
    return st


def select_lookups(jbm_gsub, available):
    """Prune JBM's calt lookups to what a font with `available` glyphs can use.

    Returns (top_level_indices, {old_index: pruned_lookup}, removed_indices).
    """
    lookups = jbm_gsub.LookupList.Lookup
    calt = next(f for f in jbm_gsub.FeatureList.FeatureRecord if f.FeatureTag == "calt")
    top = list(calt.Feature.LookupListIndex)

    reach, stack = set(), list(top)
    while stack:
        i = stack.pop()
        if i in reach:
            continue
        reach.add(i)
        stack.extend(referenced(lookups[i]))

    pruned, removed = {}, set()
    for i in sorted(reach):
        look = copy.deepcopy(lookups[i])
        look.SubTable = [t for t in (prune_subtable(st, look.LookupType, available) for st in look.SubTable) if t]
        look.SubTableCount = len(look.SubTable)
        if look.SubTable:
            pruned[i] = look
        else:
            removed.add(i)

    changed = True
    while changed:
        changed = False
        for i in list(pruned):
            look = pruned[i]
            if look.LookupType != 6:
                continue
            total = 0
            for st in look.SubTable:
                for r in rules_of(st):
                    r.SubstLookupRecord = [x for x in r.SubstLookupRecord if x.LookupListIndex not in removed]
                    total += len(r.SubstLookupRecord)
            if total == 0:  # no action left anywhere: nothing to do
                removed.add(i)
                del pruned[i]
                changed = True

    kept_top = [i for i in top if i in pruned]
    live, stack = set(), list(kept_top)
    while stack:
        i = stack.pop()
        if i in live:
            continue
        live.add(i)
        stack.extend(referenced(pruned[i]))
    return kept_top, {i: pruned[i] for i in live}, removed


def sort_for_font(font, look):
    """Re-sort copied Coverage tables by the *target* font's glyph IDs.

    The OpenType spec (and HarfBuzz/CoreText binary searches) need coverage in
    glyph-ID order. Format-1 chain rules keep one rule set per covered glyph in
    the same order, so those two arrays are sorted together.
    """
    gid = font.getGlyphID
    for st in look.SubTable:
        if look.LookupType != 6:
            continue
        if st.Format == 1:
            pairs = sorted(zip(st.Coverage.glyphs, st.ChainSubRuleSet), key=lambda p: gid(p[0]))
            st.Coverage.glyphs = [g for g, _ in pairs]
            st.ChainSubRuleSet = [r for _, r in pairs]
        elif st.Format == 3:
            for attr in ("BacktrackCoverage", "InputCoverage", "LookAheadCoverage"):
                for cov in getattr(st, attr):
                    cov.glyphs = sorted(cov.glyphs, key=gid)


def inject_calt(font, kept_top, kept):
    gsub = font["GSUB"].table
    gsub.ensureDecompiled(recurse=True)
    base = len(gsub.LookupList.Lookup)
    order = sorted(kept)
    remap = {old: base + n for n, old in enumerate(order)}

    for old in order:
        look = kept[old]
        if look.LookupType == 6:
            for st in look.SubTable:
                for rec in chain_records(st):
                    rec.LookupListIndex = remap[rec.LookupListIndex]
        sort_for_font(font, look)
        gsub.LookupList.Lookup.append(look)
    gsub.LookupList.LookupCount = len(gsub.LookupList.Lookup)

    feat = otTables.Feature()
    feat.FeatureParams = None
    feat.LookupListIndex = sorted(remap[i] for i in kept_top)
    feat.LookupCount = len(feat.LookupListIndex)
    rec = otTables.FeatureRecord()
    rec.FeatureTag = "calt"
    rec.Feature = feat

    # Keep FeatureList sorted by tag (spec) and rewrite every index that
    # points into it.
    old_records = gsub.FeatureList.FeatureRecord
    tagged = [(r.FeatureTag, n, r) for n, r in enumerate(old_records)]
    tagged.append(("calt", len(old_records), rec))
    tagged.sort(key=lambda t: (t[0], t[1]))
    index_map = {n: new for new, (_, n, _) in enumerate(tagged)}
    calt_new = index_map[len(old_records)]
    gsub.FeatureList.FeatureRecord = [r for _, _, r in tagged]
    gsub.FeatureList.FeatureCount = len(tagged)

    def fix(langsys):
        langsys.FeatureIndex = sorted(
            {index_map[i] for i in langsys.FeatureIndex} | {calt_new}
        )
        langsys.FeatureCount = len(langsys.FeatureIndex)
        if langsys.ReqFeatureIndex != 0xFFFF:
            langsys.ReqFeatureIndex = index_map[langsys.ReqFeatureIndex]

    for sr in gsub.ScriptList.ScriptRecord:
        if sr.Script.DefaultLangSys is not None:
            fix(sr.Script.DefaultLangSys)
        for lr in sr.Script.LangSysRecord:
            fix(lr.LangSys)


# ---------------------------------------------------------------------------
# Glyph transplant
# ---------------------------------------------------------------------------

def jbm_instance(cache, jbm_dir, italic, wght, names):
    key = (italic, wght)
    if key not in cache:
        vf = jbm_dir / "fonts" / "variable" / (
            "JetBrainsMono-Italic[wght].ttf" if italic else "JetBrainsMono[wght].ttf"
        )
        f = instancer.instantiateVariableFont(TTFont(vf), {"wght": wght})
        removeOverlaps(f, glyphNames=set(names), removeHinting=False)
        cache[key] = f
    return cache[key]


def add_glyphs(font, src, names):
    """Copy `names` from font `src` (glyf-flavoured) into `font` (glyf or CFF)."""
    src_set = src.getGlyphSet()
    is_cff = "CFF " in font
    new_order = list(font.getGlyphOrder())
    hmtx = font["hmtx"]

    if is_cff:
        cff = font["CFF "].cff
        top = cff.topDictIndex[0]
        cs = top.CharStrings

    for name in names:
        rec = DecomposingRecordingPen(src_set)
        src_set[name].draw(rec)
        bp = BoundsPen(src_set)
        src_set[name].draw(bp)
        lsb = int(round(bp.bounds[0])) if bp.bounds else 0
        width = src["hmtx"][name][0]

        if is_cff:
            pen = T2CharStringPen(width, None)
            rec.replay(pen)
            charstring = pen.getCharString(private=top.Private, globalSubrs=cff.GlobalSubrs)
            cs.charStrings[name] = len(cs.charStringsIndex)
            cs.charStringsIndex.append(charstring)
            top.charset.append(name)
        else:
            pen = TTGlyphPen(None)
            rec.replay(pen)
            font["glyf"].glyphs[name] = pen.glyph()

        hmtx[name] = (width, lsb)
        new_order.append(name)

    font.setGlyphOrder(new_order)
    if is_cff:
        cff.GlobalSubrs  # noqa: B018  (keep reference alive)
    else:
        font["glyf"].glyphOrder = new_order


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def rename(font, ps_family):
    for n in font["name"].names:
        s = n.toUnicode()
        if n.nameID in (1, 3, 4, 6, 16, 17, 21):
            s = s.replace("Source Code Pro", FAMILY).replace("SourceCodePro", ps_family)
        elif n.nameID == 0:
            s = f"{s} {JBM_COPYRIGHT}"
        elif n.nameID == 5:
            s = f"{s.split(';')[0]}; {DERIVED_NOTE}"
        elif n.nameID == 8:
            continue
        n.string = s
    if "CFF " in font:
        cff = font["CFF "].cff
        top = cff.topDictIndex[0]
        old_ps = cff.fontNames[0]
        cff.fontNames[0] = old_ps.replace("SourceCodePro", ps_family)
        for attr in ("FullName", "FamilyName"):
            v = getattr(top, attr, None)
            if v:
                setattr(top, attr, v.replace("Source Code Pro", FAMILY).replace("SourceCodePro", ps_family))
    font["OS/2"].achVendID = "NONE"
    if "DSIG" in font:
        del font["DSIG"]


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def style_of(path):
    stem = path.stem.split("-", 1)[1]  # e.g. "BlackIt", "It", "Regular"
    if stem.endswith("It"):
        stem, italic = stem[:-2], True
    else:
        italic = False
    return (stem or "Regular"), italic


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scp", required=True, type=Path, help="dir with OTF/ and TTF/ (Source Code Pro release)")
    ap.add_argument("--jbm", required=True, type=Path, help="JetBrainsMono repo checkout")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--only", help="substring filter on file name, e.g. Regular")
    args = ap.parse_args()

    ps_family = FAMILY.replace(" ", "")
    cache = {}
    first = TTFont(args.jbm / "fonts" / "variable" / "JetBrainsMono[wght].ttf")
    jbm_gsub = TTFont(args.jbm / "fonts" / "ttf" / "JetBrainsMono-Regular.ttf")["GSUB"].table
    jbm_gsub.ensureDecompiled(recurse=True)
    liga_names = [g for g in first.getGlyphOrder() if g.endswith(LIG_SUFFIX)] + [SPACER]

    for fmt in ("OTF", "TTF"):
        for path in sorted((args.scp / fmt).glob("SourceCodePro-*")):
            if args.only and args.only not in path.name:
                continue
            weight, italic = style_of(path)
            font = TTFont(path)
            src = jbm_instance(cache, args.jbm, italic, WEIGHT_MAP[weight], liga_names)

            available = set(font.getGlyphOrder()) | set(liga_names)
            kept_top, kept, dropped = select_lookups(jbm_gsub, available)
            add_glyphs(font, src, liga_names)
            inject_calt(font, kept_top, kept)
            rename(font, ps_family)

            out = args.out / fmt
            out.mkdir(parents=True, exist_ok=True)
            dest = out / path.name.replace("SourceCodePro", ps_family)
            font.save(dest)
            if fmt == "TTF":
                w2 = TTFont(dest)
                w2.flavor = "woff2"
                (args.out / "WOFF2").mkdir(parents=True, exist_ok=True)
                w2.save(args.out / "WOFF2" / (dest.stem + ".woff2"))
            print(f"{dest.name}: +{len(liga_names)} glyphs, {len(kept)} lookups kept, "
                  f"{len(dropped)} dropped, JBM wght {WEIGHT_MAP[weight]}")


if __name__ == "__main__":
    sys.exit(main())
