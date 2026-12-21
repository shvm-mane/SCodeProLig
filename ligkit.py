#!/usr/bin/env python3
"""Geometry and GSUB helpers for build_ligatures.py.

Compose ligature outlines from Source Code Pro's own glyphs (rails, chevrons,
bars, slashes, nudged characters) and copy/prune/inject Fira Code's `calt`
lookups into a Source Code Pro font.
"""
import copy
from pathlib import Path

import pathops
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FAMILY = "SCodeProLig"   # OFL: "Source" is a reserved name, so the family must be renamed
LIG_SUFFIX = ".liga"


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
    if lookup_type == 2:  # one glyph -> several (Fira's three-em dash)
        st.mapping = {k: v for k, v in st.mapping.items() if k in avail and all(x in avail for x in v)}
        return st if st.mapping else None
    assert lookup_type == 6 and st.Format in (1, 2, 3), "unexpected calt lookup shape"
    if st.Format == 2:  # class-based: absent glyphs just leave their classes
        st.Coverage.glyphs = [g for g in st.Coverage.glyphs if g in avail]
        for attr in ("BacktrackClassDef", "InputClassDef", "LookAheadClassDef"):
            cd = getattr(st, attr)
            cd.classDefs = {g: c for g, c in cd.classDefs.items() if g in avail}
        return st if st.Coverage.glyphs else None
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


def select_lookups(ref_gsub, available):
    """Prune the reference font's calt lookups to what a font with `available` glyphs can use.

    Returns (top_level_indices, {old_index: pruned_lookup}, removed_indices).
    """
    lookups = ref_gsub.LookupList.Lookup
    calt = next(f for f in ref_gsub.FeatureList.FeatureRecord if f.FeatureTag == "calt")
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
        elif st.Format == 2:
            st.Coverage.glyphs = sorted(st.Coverage.glyphs, key=gid)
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
# Measuring the reference font (Fira Code)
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
# we do not borrow the reference font's shapes at all: the chevrons are Source Code
# Pro's own `<` `>` outlines, the rails are bars with Source Code Pro's own
# thickness and extent, joined across cells and ended inside the chevron stroke.

CHEVRONS = {"less", "greater"}
RAILS = {"hyphen", "equal"}
BARS = {"bar"}
SLASHES = {"slash"}   # sits on top of the rails it crosses (=/= /==)
BAR_CLIP = None       # (ymin, ymax): ligature bars/slashes are shorter than the plain ones
SLASH_CLIP = None
SLASH_PITCH = 1.0     # slash runs (//=) pack like chevron runs
BAR_STEP = None       # bars of || next to rails sit closer: how far each moves toward the middle
PLUS_PITCH = None     # ++ +++ pack closer than the cell pitch
NOT_ARROWS = {("less", "equal"), ("greater", "equal")}  # drawn as ≤ ≥, not arrows
# Fira Code packs chevron runs (>> >>> << <<<): pitch 500 for 475-wide chevrons.
# Same ratio here, so Source Code Pro's narrower chevrons pack as tight.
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


def _clip_y(path, lim):
    if not lim:
        return path
    return pathops.op(path, _rect(-4000, lim[0], 4000, lim[1]), pathops.PathOp.INTERSECTION)


def compose_rails(name, sset, clockwise):
    """Return outline ops for a rail/arrow ligature made of SCP shapes, or None."""
    parts = name[: -len(LIG_SUFFIX)].split("_")
    if not set(parts) <= (CHEVRONS | RAILS | BARS | SLASHES):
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
        if parts[k] not in CHEVRONS | SLASHES | BARS:
            k += 1
            continue
        j = k
        while j + 1 < n and parts[j + 1] == parts[k]:
            j += 1
        m = j - k + 1
        if m >= 2:
            box = glyph_box(sset, parts[k])
            step = CELL - (box[2] - box[0]) * (SLASH_PITCH if parts[k] in SLASHES else CHEVRON_PITCH)
            if parts[k] in BARS:
                step = BAR_STEP if BAR_STEP else 0
            for i in range(m):
                if parts[k] in SLASHES | BARS or not set(parts) & RAILS:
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
            bar_path[k] = _clip_y(_path_from(glyph_ops[ch], cell(k) + dx[k]), BAR_CLIP)
            parts_paths.append(bar_path[k])
        elif ch in SLASHES:
            parts_paths.append(_clip_y(_path_from(glyph_ops[ch], cell(k) + dx[k]), SLASH_CLIP))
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
        while True:   # rails run on under a slash: =/= is one pair of bars with a slash on top
            if j + 1 < n and parts[j + 1] == parts[k]:
                j += 1
            elif j + 2 < n and parts[j + 1] in SLASHES and parts[j + 2] == parts[k]:
                j += 2
            else:
                break
        for y0, y1, (sx0, sx1) in bands[parts[k]]:
            yc = (y0 + y1) / 2
            xs, xe = cell(k) + sx0, cell(j) + sx1
            if k > 0 and parts[k - 1] in SLASHES:
                xs = cell(k - 1) + sx0
            if j + 1 < n and parts[j + 1] in SLASHES:
                xe = cell(j + 1) + sx1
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
# Characters Fira Code merely nudges, joined bars, and the != family
# ---------------------------------------------------------------------------

import itertools

MATCH_TOL = 70  # a nudged character may differ this much in size from the reference's


def _contour_boxes(glyphset, name, dx=0, scale=1.0):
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
            boxes.append(tuple(v * scale for v in (min(xs) + dx, min(ys), max(xs) + dx, max(ys))))
            cur = []
    return boxes


def ref_nudges(ref_static, name, cell=None, scale=1.0, parts=None):
    """How the reference font moves each cell's character inside this ligature.

    Returns {cell: (dx, dy)}, or None when the ligature is not "the plain
    characters, nudged" (shapes merged, or drawn differently).
    """
    gs = ref_static.getGlyphSet()
    cell = cell or CELL
    parts = parts or name[: -len(LIG_SUFFIX)].split("_")
    n = len(parts)
    plain = []
    for k, ch in enumerate(parts):
        plain += [(k, b) for b in _contour_boxes(gs, ch, -(n - 1 - k) * cell, scale)]
    lig = _contour_boxes(gs, name, 0, scale)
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


def extent_nudges(ref_static, name, cell=None, scale=1.0, parts=None):
    """Per-cell (dx, 0) from how far the reference squeezes the ligature's ends.

    Used where the reference merges or redraws the characters (so contours cannot
    be matched one to one) but still only moves them sideways: the first and last
    cell move by the change in the left and right extent, cells between interpolate.
    """
    gs = ref_static.getGlyphSet()
    cell = cell or CELL
    parts = parts or name[: -len(LIG_SUFFIX)].split("_")
    n = len(parts)
    plain = []
    for k, ch in enumerate(parts):
        plain += _contour_boxes(gs, ch, -(n - 1 - k) * cell, scale)
    lig = _contour_boxes(gs, name, 0, scale)
    d_left = min(b[0] for b in lig) - min(b[0] for b in plain)
    d_right = max(b[2] for b in lig) - max(b[2] for b in plain)
    return {k: (round(d_left + (d_right - d_left) * (k / (n - 1) if n > 1 else 0)), 0) for k in range(n)}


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
    """Source Code Pro's own characters, moved the way the reference font moves them."""
    parts = name[: -len(LIG_SUFFIX)].split("_")
    n = len(parts)
    paths = []
    for k, ch in enumerate(parts):
        dx, dy = nudge.get(k, (0, 0))
        p = pathops.Path()
        rp = RecordingPen()
        rp.value = _glyph_ops(sset, ch)
        rp.replay(TransformPen(p.getPen(), (1, 0, 0, 1, -(n - 1 - k) * CELL + dx, dy)))
        if ch in BARS and n > 1:   # the | inside <|> or |] is shorter than a lone |
            p = _clip_y(p, BAR_CLIP)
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
        sh = lambda k: (k - (n - 1) / 2) * (PLUS_PITCH - CELL) if (PLUS_PITCH and ch == "plus") else 0  # noqa: E731
        paths = [placed(ch, cell(k) + sh(k)) for k in range(n)]
        paths.append(_rect(cell(0) + sh(0) + b[0], band[0], cell(n - 1) + sh(n - 1) + b[2], band[1]))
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
        for y0, y1, (a, b) in xs:
            paths.append(_rect(cell(0) + a, y0, cell(n - 1) + b, y1))
        centre = cell(slash_k) + (CELL / 2 if slash_k else CELL)
        sb = placed("slash", 0).bounds
        paths.append(_clip_y(placed("slash", centre - (sb[0] + sb[2]) / 2), SLASH_CLIP))
        return _union(paths, clockwise)
    return None


def build_scp_glyph(name, sset, nudge, clockwise):
    """Source Code Pro-drawn version of a ligature, or None if the reference font's shape must be used."""
    for build in (lambda: compose_rails(name, sset, clockwise),
                  lambda: compose_joined(name, sset, clockwise),
                  lambda: compose_nudged(name, sset, nudge, clockwise) if nudge is not None else None):
        ops = build()
        if ops is not None:
            return ops
    return None


# ---------------------------------------------------------------------------
# Helpers shared with the driver
# ---------------------------------------------------------------------------

def style_of(path):
    stem = path.stem.split("-", 1)[1]  # e.g. "BlackIt", "It", "Regular"
    if stem.endswith("It"):
        stem, italic = stem[:-2], True
    else:
        italic = False
    return (stem or "Regular"), italic
