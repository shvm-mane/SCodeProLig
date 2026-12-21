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

v2/v3 redraw ligatures from Source Code Pro's own outlines wherever JetBrains
Mono's ligature is built from ordinary characters: arrows and bars joined up
(compose_rails), characters on one bar and the != family (compose_joined), and
characters JetBrains Mono only nudges (compose_nudged). The remaining new
symbols (<= >= |> <> ...) keep JetBrains Mono's own shapes. `--style jbm` gives
raw JetBrains Mono shapes everywhere (v1).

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
import math
import sys
from pathlib import Path

import pathops
from fontTools.cffLib import CFFFontSet  # noqa: F401  (import check)
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.transformPen import TransformPen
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
# Measuring JetBrains Mono
# ---------------------------------------------------------------------------
#
# A ligature glyph covers N cells (the last cell sits at x=0, earlier cells at
# -600, -1200, ...). Cell k shows character p_k.

CELL = 600


def _cluster(vals, tol=2):
    out = []
    for v in sorted(vals):
        if out and v - out[-1] <= tol:
            continue
        out.append(v)
    return out


def flat_edges(glyphset, name):
    """x positions of vertical and y positions of horizontal straight edges."""
    rec = DecomposingRecordingPen(glyphset)
    glyphset[name].draw(rec)
    xs, ys = set(), set()
    cur = start = None

    def seg(a, b):
        if a is None or b is None:
            return
        if abs(a[1] - b[1]) < 1 and abs(a[0] - b[0]) >= 40:
            ys.add(round(a[1]))
        if abs(a[0] - b[0]) < 1 and abs(a[1] - b[1]) >= 40:
            xs.add(round(a[0]))

    for op, args in rec.value:
        if op == "moveTo":
            cur = start = args[0]
        elif op == "lineTo":
            seg(cur, args[0])
            cur = args[0]
        elif op in ("qCurveTo", "curveTo"):
            cur = args[-1]
        elif op in ("closePath", "endPath"):
            seg(cur, start)
            cur = start
    return _cluster(xs), _cluster(ys)


def glyph_box(glyphset, name):
    bp = BoundsPen(glyphset)
    glyphset[name].draw(bp)
    return bp.bounds




# ---------------------------------------------------------------------------
# Composing arrows and rails from Source Code Pro's own outlines
# ---------------------------------------------------------------------------
#
# `->  -->  =>  ==>  <->  <==>  >>=  ===  --` and friends are just rails (the
# bars of `-` and `=`) joined up, with chevrons (`<` `>`) at the ends. For those
# we do not borrow JetBrains Mono's shapes at all: the chevrons are Source Code
# Pro's own `<` `>` outlines, the rails are bars with Source Code Pro's own
# thickness and extent, joined across cells and ended inside the chevron stroke.

CHEVRONS = {"less", "greater"}
RAILS = {"hyphen", "equal"}
BARS = {"bar"}
NOT_ARROWS = {("less", "equal"), ("greater", "equal")}  # JBM draws these as <= >= (≤ ≥)
# JetBrains Mono packs chevron runs (>> >>> << <<<): pitch 500-510 for 430-wide
# chevrons. Same ratio here, so Source Code Pro's narrower chevrons pack as tight.
CHEVRON_PITCH = 510 / 430


def _path_from(rec_value, dx=0):
    path = pathops.Path()
    rp = RecordingPen()
    rp.value = list(rec_value)
    rp.replay(TransformPen(path.getPen(), (1, 0, 0, 1, dx, 0)))
    return path


def _rect(x0, y0, x1, y1):
    path = pathops.Path()
    pen = path.getPen()
    pen.moveTo((x0, y0)); pen.lineTo((x1, y0)); pen.lineTo((x1, y1)); pen.lineTo((x0, y1))
    pen.closePath()
    return path


def _convex_hull(points):
    pts = sorted(set((round(x, 3), round(y, 3)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _on_curve_points(rec_value, dx=0):
    """End points of every segment (curve control points would overshoot the outline)."""
    pts = []
    for op, args in rec_value:
        if op in ("moveTo", "lineTo"):
            pts.append(args[0])
        elif op in ("qCurveTo", "curveTo") and args[-1] is not None:
            pts.append(args[-1])
    return [(x + dx, y) for x, y in pts]


def _polygon(pts):
    path = pathops.Path()
    pen = path.getPen()
    pen.moveTo(pts[0])
    for q in pts[1:]:
        pen.lineTo(q)
    pen.closePath()
    return path


def _span_at(path, y, lo=-4000, hi=4000):
    """(xmin, xmax) of `path` on the horizontal line at height y."""
    cut = pathops.op(path, _rect(lo, y - 1, hi, y + 1), pathops.PathOp.INTERSECTION)
    b = cut.bounds
    return (b[0], b[2]) if b and b[2] > b[0] else None


def compose_rails(name, sset, clockwise):
    """Return outline ops for a rail/arrow ligature made of SCP shapes, or None."""
    parts = name[: -len(LIG_SUFFIX)].split("_")
    if not set(parts) <= (CHEVRONS | RAILS | BARS):
        return None
    if not set(parts) & RAILS and len(set(parts)) != 1:  # pure chevrons: only >> << >>> <<<
        return None
    if tuple(parts) in NOT_ARROWS:
        return None
    n = len(parts)
    origin = -(n - 1) * CELL
    cell = lambda k: origin + k * CELL  # noqa: E731

    glyph_ops = {}
    for ch in set(parts):
        rec = DecomposingRecordingPen(sset)
        sset[ch].draw(rec)
        glyph_ops[ch] = rec.value
    bands = {}
    for ch in RAILS & set(parts):
        _, edges = flat_edges(sset, ch)
        if len(edges) not in (2, 4):
            return None
        base = _path_from(glyph_ops[ch])
        bands[ch] = []
        for y0, y1 in zip(edges[0::2], edges[1::2]):
            span = _span_at(base, (y0 + y1) / 2)
            if span is None:
                return None
            bands[ch].append((y0, y1, span))

    # pack runs of identical chevrons (->> >>= =<< <<<): tips keep their usual
    # place, the other chevrons slide up to them. Pure runs (>> <<<) are centred.
    dx = {k: 0 for k in range(n)}
    k = 0
    while k < n:
        if parts[k] not in CHEVRONS:
            k += 1
            continue
        j = k
        while j + 1 < n and parts[j + 1] == parts[k]:
            j += 1
        m = j - k + 1
        if m >= 2:
            box = glyph_box(sset, parts[k])
            step = CELL - (box[2] - box[0]) * CHEVRON_PITCH
            for i in range(m):
                if not set(parts) & RAILS:
                    dx[k + i] = -i * step + (m - 1) * step / 2
                elif parts[k] == "greater":
                    dx[k + i] = (m - 1 - i) * step
                else:
                    dx[k + i] = -i * step
        k = j + 1

    parts_paths = []
    bar_path = {}
    for k, ch in enumerate(parts):
        if ch in BARS:
            bar_path[k] = _path_from(glyph_ops[ch], cell(k))
            parts_paths.append(bar_path[k])
    chev_path, hull_path, hull_box = {}, {}, {}
    for k, ch in enumerate(parts):
        if ch in CHEVRONS:
            chev_path[k] = _path_from(glyph_ops[ch], cell(k) + dx[k])
            parts_paths.append(chev_path[k])
            pts = _convex_hull(_on_curve_points(glyph_ops[ch], cell(k) + dx[k]))
            hull_path[k] = _polygon(pts)
            xs_ = [q[0] for q in pts]
            hull_box[k] = (min(xs_), max(xs_))

    def open_side(chev_k, rail_on_right):
        # `<` opens to the right, `>` opens to the left
        return (parts[chev_k] == "less") == rail_on_right

    k = 0
    while k < n:
        if parts[k] not in RAILS:
            k += 1
            continue
        j = k
        while j + 1 < n and parts[j + 1] == parts[k]:
            j += 1
        for y0, y1, (sx0, sx1) in bands[parts[k]]:
            yc = (y0 + y1) / 2
            xs, xe = cell(k) + sx0, cell(j) + sx1
            for c, rail_on_right in ((k - 1, True), (j + 1, False)):
                if c in bar_path:
                    # a bar the rail runs into: end in the middle of its stem
                    sp = _span_at(bar_path[c], yc)
                    if sp:
                        if rail_on_right:
                            xs = (sp[0] + sp[1]) / 2
                        else:
                            xe = (sp[0] + sp[1]) / 2
                    continue
                if c not in chev_path:
                    continue
                lo, hi = hull_box[c]
                if open_side(c, rail_on_right):
                    # bar runs into the chevron's notch and ends flush with its outer edge
                    inside = pathops.op(_rect(lo, y0, hi, y1), hull_path[c], pathops.PathOp.INTERSECTION)
                    parts_paths.append(inside)
                    if rail_on_right:
                        xs = hi
                    else:
                        xe = lo
                else:
                    # bar starts at the chevron's tip: end it on the outer edge at the bar's corners
                    spans = [_span_at(chev_path[c], y) for y in (y0, yc, y1)]
                    spans = [sp for sp in spans if sp]
                    if rail_on_right:   # `>` then bar: tip points at the bar
                        xs = min(sp[1] for sp in spans) if spans else hi
                    else:               # bar then `<`
                        xe = max(sp[0] for sp in spans) if spans else lo
            if xe > xs:
                parts_paths.append(_rect(xs, y0, xe, y1))
        k = j + 1

    # Union piece by piece: dumping every contour into one path and filling by
    # winding would cancel overlaps between contours of opposite direction.
    merged = parts_paths[0]
    for piece in parts_paths[1:]:
        merged = pathops.op(merged, piece, pathops.PathOp.UNION)
    merged.simplify(fix_winding=True, keep_starting_points=False)
    merged.clockwise = clockwise  # TrueType: clockwise outers, CFF: counter-clockwise
    out = RecordingPen()
    merged.draw(out)
    return out.value


# ---------------------------------------------------------------------------
# Characters JetBrains Mono merely nudges, joined bars, and the != family
# ---------------------------------------------------------------------------

import itertools

MATCH_TOL = 70  # a nudged character may differ this much in size from JBM's own


def _contour_boxes(glyphset, name, dx=0):
    rec = DecomposingRecordingPen(glyphset)
    glyphset[name].draw(rec)
    boxes, cur = [], []
    for op, args in rec.value:
        if op == "moveTo":
            cur = [args[0]]
        elif op in ("lineTo", "qCurveTo", "curveTo"):
            cur += [q for q in args if q]
        elif op in ("closePath", "endPath") and cur:
            xs, ys = [q[0] for q in cur], [q[1] for q in cur]
            boxes.append((min(xs) + dx, min(ys), max(xs) + dx, max(ys)))
            cur = []
    return boxes


def jbm_nudges(jbm_static, name):
    """How JetBrains Mono moves each cell's character inside this ligature.

    Returns {cell: (dx, dy)}, or None when the ligature is not "the plain
    characters, nudged" (shapes merged, or drawn differently).
    """
    gs = jbm_static.getGlyphSet()
    parts = name[: -len(LIG_SUFFIX)].split("_")
    n = len(parts)
    plain = []
    for k, ch in enumerate(parts):
        plain += [(k, b) for b in _contour_boxes(gs, ch, -(n - 1 - k) * CELL)]
    lig = _contour_boxes(gs, name)
    if len(lig) != len(plain) or len(lig) > 7:
        return None
    centre = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)  # noqa: E731
    best = None
    for perm in itertools.permutations(range(len(lig))):
        cost = 0
        for i, q in enumerate(perm):
            a, l = plain[i][1], lig[q]
            if abs((a[2] - a[0]) - (l[2] - l[0])) > MATCH_TOL or abs((a[3] - a[1]) - (l[3] - l[1])) > MATCH_TOL:
                cost = 1e9
                break
            (ax, ay), (lx, ly) = centre(a), centre(l)
            cost += abs(lx - ax) + abs(ly - ay)
        if best is None or cost < best[0]:
            best = (cost, perm)
    if best[0] >= 1e9:
        return None
    per_cell = {}
    for i, q in enumerate(best[1]):
        (ax, ay), (lx, ly) = centre(plain[i][1]), centre(lig[q])
        per_cell.setdefault(plain[i][0], []).append((lx - ax, ly - ay))
    out = {}
    for k, v in per_cell.items():
        mx, my = sum(x for x, _ in v) / len(v), sum(y for _, y in v) / len(v)
        if max(abs(x - mx) + abs(y - my) for x, y in v) > 12:
            return None
        out[k] = (round(mx), round(my))
    return out


def _union(paths, clockwise):
    merged = paths[0]
    for piece in paths[1:]:
        merged = pathops.op(merged, piece, pathops.PathOp.UNION)
    merged.simplify(fix_winding=True, keep_starting_points=False)
    merged.clockwise = clockwise
    out = RecordingPen()
    merged.draw(out)
    return out.value


def _glyph_ops(sset, ch):
    rec = DecomposingRecordingPen(sset)
    sset[ch].draw(rec)
    return rec.value


def compose_nudged(name, sset, nudge, clockwise):
    """Source Code Pro's own characters, moved the way JetBrains Mono moves them."""
    parts = name[: -len(LIG_SUFFIX)].split("_")
    n = len(parts)
    paths = []
    for k, ch in enumerate(parts):
        dx, dy = nudge.get(k, (0, 0))
        p = pathops.Path()
        rp = RecordingPen()
        rp.value = _glyph_ops(sset, ch)
        rp.replay(TransformPen(p.getPen(), (1, 0, 0, 1, -(n - 1 - k) * CELL + dx, dy)))
        paths.append(p)
    return _union(paths, clockwise)


JOINED = {"plus", "underscore"}                         # ++ +++ __  : characters on one bar
NOT_EQUAL = {                                           # != !== =!= =/= /= /== : rails + slash
    ("exclam", "equal"): 0, ("exclam", "equal", "equal"): 0, ("equal", "exclam", "equal"): 1,
    ("equal", "slash", "equal"): 1, ("slash", "equal"): 0, ("slash", "equal", "equal"): 0,
}


def _vspan_at(path, x):
    """(ymin, ymax) of `path` on the vertical line at x."""
    cut = pathops.op(path, _rect(x - 1, -4000, x + 1, 4000), pathops.PathOp.INTERSECTION)
    b = cut.bounds
    return (b[1], b[3]) if b and b[3] > b[1] else None


def _three_bars(bands):
    """Two equal-sign bands -> three, centred on the same line. JBM spaces the
    three bars of === at 0.9x the pitch of the two bars of ==."""
    (y0, y1, sp), (y2, y3, _) = bands
    t, c = y1 - y0, (y0 + y3) / 2
    pitch = (y2 - y0) * 0.9
    return [(c - pitch - t / 2, c - pitch + t / 2, sp), (c - t / 2, c + t / 2, sp), (c + pitch - t / 2, c + pitch + t / 2, sp)]


def compose_joined(name, sset, clockwise):
    parts = tuple(name[: -len(LIG_SUFFIX)].split("_"))
    n = len(parts)
    origin = -(n - 1) * CELL
    cell = lambda k: origin + k * CELL  # noqa: E731
    paths = []

    def placed(ch, dx):
        p = pathops.Path()
        rp = RecordingPen()
        rp.value = _glyph_ops(sset, ch)
        rp.replay(TransformPen(p.getPen(), (1, 0, 0, 1, dx, 0)))
        return p

    if n >= 2 and len(set(parts)) == 1 and parts[0] in JOINED:
        ch = parts[0]
        base = placed(ch, 0)
        b = base.bounds
        if ch == "plus":
            band = _vspan_at(base, b[0] + 20)   # the horizontal arm, measured at its left end
        else:
            band = (b[1], b[3])
        if not band:
            return None
        paths = [placed(ch, cell(k)) for k in range(n)]
        paths.append(_rect(cell(0) + b[0], band[0], cell(n - 1) + b[2], band[1]))
        return _union(paths, clockwise)

    if parts == ("equal", "equal", "equal"):   # === : three bars, not two
        eq = placed("equal", 0)
        _, edges = flat_edges(sset, "equal")
        if len(edges) != 4:
            return None
        bands = []
        for y0, y1 in zip(edges[0::2], edges[1::2]):
            sp = _span_at(eq, (y0 + y1) / 2)
            if sp is None:
                return None
            bands.append((y0, y1, sp))
        for y0, y1, (a, b) in _three_bars(bands):
            paths.append(_rect(cell(0) + a, y0, cell(n - 1) + b, y1))
        return _union(paths, clockwise)

    if parts in NOT_EQUAL:
        eq = placed("equal", 0)
        _, edges = flat_edges(sset, "equal")
        if len(edges) != 4:
            return None
        xs = []
        for y0, y1 in zip(edges[0::2], edges[1::2]):
            sp = _span_at(eq, (y0 + y1) / 2)
            if sp is None:
                return None
            xs.append((y0, y1, sp))
        slash_k = NOT_EQUAL[parts]
        if parts == ("exclam", "equal", "equal"):
            xs = _three_bars(xs)          # JBM draws !== over three bars
        if parts[0] == "slash":
            # /= and /== : the slash stands in the first cell and the bars start at it
            # (only != and !== have the slash across the middle of the bars)
            sb = placed("slash", 0).bounds
            mid = cell(0) + CELL / 2
            for y0, y1, (a, b) in xs:
                paths.append(_rect(mid, y0, cell(n - 1) + b, y1))
            paths.append(placed("slash", mid - (sb[0] + sb[2]) / 2))
            return _union(paths, clockwise)
        if parts == ("equal", "exclam", "equal"):
            # =!= : two bars with a ! between them, not a slash through them
            for y0, y1, (a, b) in xs:
                paths.append(_rect(cell(0) + a, y0, cell(1) + 25, y1))
                paths.append(_rect(cell(2) - 25, y0, cell(2) + b, y1))
            paths.append(placed("exclam", cell(1)))
            return _union(paths, clockwise)
        for y0, y1, (a, b) in xs:
            paths.append(_rect(cell(0) + a, y0, cell(n - 1) + b, y1))
        centre = cell(slash_k) + (CELL / 2 if slash_k else CELL)
        sb = placed("slash", 0).bounds
        paths.append(placed("slash", centre - (sb[0] + sb[2]) / 2))
        return _union(paths, clockwise)
    return None


def build_scp_glyph(name, sset, nudge, clockwise):
    """Source Code Pro-drawn version of a ligature, or None if JBM's shape must be used."""
    for build in (lambda: compose_joined(name, sset, clockwise),
                  lambda: compose_rails(name, sset, clockwise),
                  lambda: compose_nudged(name, sset, nudge, clockwise) if nudge is not None else None):
        ops = build()
        if ops is not None:
            return ops
    return None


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


def _centre_like_ref(ops, ref_bounds, name, clockwise):
    """Keep a composed ligature as well centred as the reference's is.

    Rails and bars are SCP's own lengths, which can leave e.g. `|-` or `->>` hanging to
    one side of its cells while the reference sits in the middle. If the composed
    shape is further from the middle of its cells than the reference, slide it to
    where the reference's ink is."""
    parts = name[: -len(LIG_SUFFIX)].split("_")
    n = len(parts)
    cell_c = -(n - 1) * 300
    bp = BoundsPen(None)
    rp = RecordingPen()
    rp.value = ops
    rp.replay(bp)
    if not bp.bounds or not ref_bounds:
        return ops
    # a rail running out of the first/last cell stops where the reference's does
    lo = ref_bounds[0] - 12 if parts[0] in RAILS and bp.bounds[0] < ref_bounds[0] - 12 else None
    hi = ref_bounds[2] + 12 if parts[-1] in RAILS and bp.bounds[2] > ref_bounds[2] + 12 else None
    if lo is not None or hi is not None:
        path = pathops.Path()
        rp.replay(path.getPen())
        keep = _rect(ref_bounds[0] if lo is not None else -9000, -9000, ref_bounds[2] if hi is not None else 9000, 9000)
        path = pathops.op(path, keep, pathops.PathOp.INTERSECTION)
        path.simplify(fix_winding=True, keep_starting_points=False)
        path.clockwise = clockwise
        rp = RecordingPen()
        path.draw(rp)
        bp = BoundsPen(None)
        rp.replay(bp)
        ops = rp.value
    ours = (bp.bounds[0] + bp.bounds[2]) / 2
    ref = (ref_bounds[0] + ref_bounds[2]) / 2
    if abs(ours - cell_c) > abs(ref - cell_c) + 12:
        out = RecordingPen()
        rp.replay(TransformPen(out, (1, 0, 0, 1, round(ref - ours), 0)))
        return out.value
    return ops


def add_glyphs(font, src, names, nudges=None, fit=True):
    """Copy `names` from font `src` (glyf-flavoured) into `font` (glyf or CFF)."""
    src_set = src.getGlyphSet()
    scp_set = font.getGlyphSet()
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
        if fit and name != SPACER:
            composed = build_scp_glyph(name, scp_set, (nudges or {}).get(name), clockwise=not is_cff)
            if composed is not None:
                jb = BoundsPen(src_set)
                rec.replay(jb)
                rec.value = composed
                rec.value = _centre_like_ref(rec.value, jb.bounds, name, clockwise=not is_cff)
        bp = BoundsPen(src_set)
        rec.replay(bp)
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


ITALIC = math.tan(math.radians(11))   # SCP's italic angle


def _backslash_zero(font, name):
    """Flip SCP's slashed zero so the slash runs \\ instead of /.

    The slash is not its own contour: it is the gap that splits the counter in
    two. Mirroring the two counter pieces about the oval's centre (through the
    italic angle, so slanted counters stay slanted) mirrors the slash.
    """
    import pathops
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    gs = font.getGlyphSet()
    rec = DecomposingRecordingPen(gs)
    gs[name].draw(rec)
    contours, cur = [], []
    for op, args in rec.value:
        cur.append((op, args))
        if op in ("closePath", "endPath"):
            contours.append(cur)
            cur = []

    def box(c):
        pts = [q for op, a in c for q in a if q]
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        return min(xs), min(ys), max(xs), max(ys)

    contours.sort(key=lambda c: -(box(c)[2] - box(c)[0]) * (box(c)[3] - box(c)[1]))
    ox0, oy0, ox1, oy1 = box(contours[0])
    t = ITALIC if font["post"].italicAngle else 0
    cx, cy = (ox0 + ox1) / 2, (oy0 + oy1) / 2
    path = pathops.Path()
    pen = path.getPen()
    for n, c in enumerate(contours):
        rp = RecordingPen()
        rp.value = list(c)
        if n == 0:
            rp.replay(pen)
        else:
            rp.replay(TransformPen(pen, (-1, 0, 2 * t, 1, 2 * cx - 2 * t * cy, 0)))
    path.fillType = pathops.FillType.EVEN_ODD
    path.simplify(fix_winding=True, keep_starting_points=False)
    path.clockwise = "glyf" in font
    out = RecordingPen()
    path.draw(out)
    width = font["hmtx"][name][0]
    if "glyf" in font:
        gp = TTGlyphPen(None)
        out.replay(gp)
        font["glyf"].glyphs[name] = gp.glyph()
    else:
        top = font["CFF "].cff.topDictIndex[0]
        cp = T2CharStringPen(width, None)
        out.replay(cp)
        font["CFF "].cff.topDictIndex[0].CharStrings[name] = cp.getCharString(
            private=top.Private, globalSubrs=font["CFF "].cff.GlobalSubrs)
    bp = BoundsPen(None)
    out.replay(bp)
    font["hmtx"][name] = (width, int(round(bp.bounds[0])))


def slash_zero(font):
    """Make the slashed zero (SCP's `zero` feature) the default 0, slash running \\."""
    import copy
    pairs = {"zero": "zero.a", "zero.onum": "zero.b", "zero.cap": "zero.c"}
    for plain, slashed in pairs.items():
        if plain not in font.getGlyphOrder() or slashed not in font.getGlyphOrder():
            continue
        if "glyf" in font:
            font["glyf"].glyphs[plain] = copy.deepcopy(font["glyf"].glyphs[slashed])
        else:
            cs = font["CFF "].cff.topDictIndex[0].CharStrings
            cs[plain] = copy.deepcopy(cs[slashed])
        font["hmtx"][plain] = font["hmtx"][slashed]
        _backslash_zero(font, plain)


def _hull(points):
    pts = sorted(set(points))
    def half(seq):
        h = []
        for q in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(q)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def _contours(rec_value):
    out, cur = [], []
    for op, args in rec_value:
        if op == "moveTo":
            cur = [args[0]]
        elif op in ("lineTo", "qCurveTo", "curveTo"):
            cur += [q for q in args if q]
        elif op in ("closePath", "endPath") and cur:
            out.append(cur)
            cur = []
    return out


def solid_strokes(font):
    """% gets one unbroken slash and $ one stroke right through the S.

    Source Code Pro cuts both: the % slash is two separate pieces and the $ stroke
    only shows above and below the S. The gap is filled with the convex hull of the
    two pieces (a straight, slanted bar for italics too), nothing else is touched.
    """
    gs = font.getGlyphSet()
    for name in ("percent", "dollar"):
        if name not in gs:
            continue
        rec = DecomposingRecordingPen(gs)
        gs[name].draw(rec)
        path = pathops.Path()
        rec.replay(path.getPen())
        if name == "percent":
            ends = [c for c in _contours(rec.value) if len(c) == 4]        # the two slash pieces
            if len(ends) != 2:
                continue
            pts = [q for c in ends for q in c]
        else:
            pts = []
            b = path.bounds
            for lo, hi in ((b[3] - 12, b[3] - 2), (b[1] + 2, b[1] + 12)):    # the stub above and below the S
                band = pathops.Path()
                bp = band.getPen()
                bp.moveTo((-4000, lo)); bp.lineTo((4000, lo)); bp.lineTo((4000, hi)); bp.lineTo((-4000, hi)); bp.closePath()
                sl = pathops.op(path, band, pathops.PathOp.INTERSECTION)
                r2 = RecordingPen()
                sl.draw(r2)
                pts += [q for c in _contours(r2.value) for q in c]
        hull = pathops.Path()
        hp = hull.getPen()
        h = _hull(pts)
        hp.moveTo(h[0])
        for q in h[1:]:
            hp.lineTo(q)
        hp.closePath()
        path = pathops.op(path, hull, pathops.PathOp.UNION)
        path.simplify(fix_winding=True, keep_starting_points=False)
        path.clockwise = "glyf" in font
        out = RecordingPen()
        path.draw(out)
        width = font["hmtx"][name][0]
        if "glyf" in font:
            gp = TTGlyphPen(None)
            out.replay(gp)
            font["glyf"].glyphs[name] = gp.glyph()
        else:
            top = font["CFF "].cff.topDictIndex[0]
            cp = T2CharStringPen(width, None)
            out.replay(cp)
            top.CharStrings[name] = cp.getCharString(private=top.Private, globalSubrs=font["CFF "].cff.GlobalSubrs)
        bp2 = BoundsPen(None)
        out.replay(bp2)
        font["hmtx"][name] = (width, int(round(bp2.bounds[0])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scp", required=True, type=Path, help="dir with OTF/ and TTF/ (Source Code Pro release)")
    ap.add_argument("--jbm", required=True, type=Path, help="JetBrainsMono repo checkout")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--style", choices=("fit", "jbm"), default="fit",
                    help="fit: reproportion ligatures to Source Code Pro (v2); jbm: raw JetBrains Mono shapes (v1)")
    ap.add_argument("--only", help="substring filter on file name, e.g. Regular")
    args = ap.parse_args()

    ps_family = FAMILY.replace(" ", "")
    cache = {}
    first = TTFont(args.jbm / "fonts" / "variable" / "JetBrainsMono[wght].ttf")
    jbm_gsub = TTFont(args.jbm / "fonts" / "ttf" / "JetBrainsMono-Regular.ttf")["GSUB"].table
    jbm_gsub.ensureDecompiled(recurse=True)
    liga_names = [g for g in first.getGlyphOrder() if g.endswith(LIG_SUFFIX)] + [SPACER]
    jbm_static = TTFont(args.jbm / "fonts" / "ttf" / "JetBrainsMono-Regular.ttf")
    nudges = {n: jbm_nudges(jbm_static, n) for n in liga_names if n != SPACER}

    for fmt in ("OTF", "TTF"):
        for path in sorted((args.scp / fmt).glob("SourceCodePro-*")):
            if args.only and args.only not in path.name:
                continue
            weight, italic = style_of(path)
            font = TTFont(path)
            src = jbm_instance(cache, args.jbm, italic, WEIGHT_MAP[weight], liga_names)

            available = set(font.getGlyphOrder()) | set(liga_names)
            kept_top, kept, dropped = select_lookups(jbm_gsub, available)
            slash_zero(font)
            solid_strokes(font)
            add_glyphs(font, src, liga_names, nudges=nudges, fit=args.style == "fit")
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
