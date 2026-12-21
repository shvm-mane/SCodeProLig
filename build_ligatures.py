#!/usr/bin/env python3
"""SCodeProLig, Fira Code edition: Fira Code's ligatures on Source Code Pro.

Fira Code's `calt` rules are copied as they are. The glyphs they need
(ligatures, spacers, arrow/bar pieces, shifted look-alikes) are drawn from
Source Code Pro's own outlines where Fira Code builds them from ordinary
characters, and otherwise taken from Fira Code at a matching stem weight.
"""
import argparse
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ligkit as b  # noqa: E402
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.removeOverlaps import removeOverlaps
from fontTools.varLib import instancer

# SCP weight -> Fira Code wght whose hyphen stem (x 0.5) is closest to SCP's
# (SCP stems 28/38/62/72/84/104/120; Fira 300 is already 58, so the two
# lightest weights clamp to Fira Light)
FIRA_WEIGHT = {"ExtraLight": 300, "Light": 300, "Regular": 327, "Medium": 399,
               "Semibold": 458, "Bold": 594, "Black": 690}
# raw Fira outlines at the two lightest weights are eroded by this much per side
# ligatures made only of letters, digits and brackets: drawn from SCP's characters
SIDEWAYS = set('''ampersand_ampersand percent_percent question_question question_equal w_w_w
    asciicircum_equal asciitilde_at dollar_greater less_dollar less_dollar_greater
    numbersign_braceleft numbersign_bracketleft numbersign_parenleft numbersign_question
    numbersign_colon numbersign_equal numbersign_exclam bracketright_numbersign
    bar_braceright bar_bracketright braceleft_bar bracketleft_bar
    colon_equal colon_colon_equal less_slash less_slash_greater slash_greater'''.split())
# where the end-to-end squeeze is not the whole story: {cell: (dx, dy)}
NUDGE_FIX = {
    "asciicircum_equal": {0: (50, -80)},
    "colon_equal": {0: (0, 58), 1: (0, 0)},
    "colon_colon_equal": {0: (0, 51), 1: (0, 51), 2: (-54, 0)},
}

THIN = {"ExtraLight": 15, "Light": 10}
SX = 0.5          # Fira advance 1200 -> SCP 600
RAW_DY = 15       # Fira centres its symbols 17 units lower than SCP does
ITALIC = math.tan(math.radians(11))
FIRA_NOTE = ("Ligature glyphs and contextual-alternates rules derived from Fira Code, "
             "Copyright 2014 The Fira Code Project Authors (https://github.com/tonsky/FiraCode).")
SKIP = set()      # glyphs we deliberately do not bring over


def mentioned(gsub):
    """Every glyph the calt lookups mention, and which are produced by them."""
    lookups = gsub.LookupList.Lookup
    calt = next(f for f in gsub.FeatureList.FeatureRecord if f.FeatureTag == "calt")
    reach, stack = set(), list(calt.Feature.LookupListIndex)
    while stack:
        i = stack.pop()
        if i not in reach:
            reach.add(i)
            stack.extend(b.referenced(lookups[i]))
    seen, made = set(), set()
    for i in reach:
        for st in lookups[i].SubTable:
            t = lookups[i].LookupType
            if t in (1, 2):
                for k, v in st.mapping.items():
                    seen.add(k)
                    outs = v if isinstance(v, list) else [v]
                    seen.update(outs)
                    made.update(outs)
            else:
                if st.Format == 2:
                    seen.update(st.Coverage.glyphs)
                    for attr in ("BacktrackClassDef", "InputClassDef", "LookAheadClassDef"):
                        seen.update(getattr(st, attr).classDefs)
                elif st.Format == 1:
                    seen.update(st.Coverage.glyphs)
                    for rs in st.ChainSubRuleSet:
                        for r in (rs.ChainSubRule if rs else []):
                            seen.update(r.Backtrack); seen.update(r.Input); seen.update(r.LookAhead)
                else:
                    for attr in ("BacktrackCoverage", "InputCoverage", "LookAheadCoverage"):
                        for cov in getattr(st, attr):
                            seen.update(cov.glyphs)
    return seen, made


def fira_instance(cache, fira_dir, wght, names):
    if wght not in cache:
        f = instancer.instantiateVariableFont(
            TTFont(fira_dir / "variable_ttf" / "FiraCode-VF.ttf"), {"wght": wght})
        removeOverlaps(f, glyphNames=set(names), removeHinting=False)
        cache[wght] = f
    return cache[wght]


def thin(ops, amount, clockwise):
    """Erode an outline by `amount` units on every side (Fira Light is thicker than SCP ExtraLight)."""
    import pathops
    path = pathops.Path()
    rp = RecordingPen()
    rp.value = ops
    rp.replay(path.getPen())
    edge = pathops.Path()
    path.draw(edge.getPen())
    edge.stroke(2 * amount, pathops.LineCap.BUTT_CAP, pathops.LineJoin.MITER_JOIN, 4)
    out = pathops.op(path, edge, pathops.PathOp.DIFFERENCE)
    out.simplify(fix_winding=True, keep_starting_points=False)
    out.clockwise = clockwise
    rec = RecordingPen()
    out.draw(rec)
    return rec.value


def raw_ops(src_set, name, italic):
    """Fira Code's outline, scaled to Source Code Pro's cell (and slanted for italics)."""
    rec = DecomposingRecordingPen(src_set)
    src_set[name].draw(rec)
    t = ITALIC if italic else 0
    out = RecordingPen()
    rec.replay(TransformPen(out, (SX, 0, SX * t, SX, t * RAW_DY, RAW_DY)))
    return out.value



# ---------------------------------------------------------------------------
# Drawing Fira Code's glyphs from Source Code Pro's own outlines
# ---------------------------------------------------------------------------

CHAR = {"-": "hyphen", "=": "equal", "<": "less", ">": "greater", "|": "bar",
        "/": "slash", "#": "numbersign", "_": "underscore", ":": "colon", "!": "exclam"}
OVERLAP = 10      # Fira lets rails run 10 units into the next cell so no seam shows
b.CHEVRON_PITCH = 500 / 475   # Fira packs >> at pitch 500 for 475-wide chevrons
b.SLASH_PITCH = 500 / 496     # and // at pitch 500 for 496-wide slashes
b.BAR_CLIP = (-102, 724)      # Fira's bars/slashes inside ligatures are shorter than the plain ones
b.SLASH_CLIP = (-90, 721)
b.PLUS_PITCH = 520
b.BAR_STEP = 323
b.MATCH_TOL = 120            # Fira grows some characters inside ligatures (<*> ...); keep ours at natural size


def seq_examples(fira_ttf):
    """For each Fira arrow/rail piece (*.seq): a short string it appears in, and its cell index."""
    import itertools
    import uharfbuzz as hb
    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(fira_ttf))))
    found = {}
    for n in range(1, 6):
        for t in itertools.product("<>-=|/#_:!", repeat=n):
            s = "".join(t)
            buf = hb.Buffer()
            buf.add_str(s)
            buf.guess_segment_properties()
            hb.shape(font, buf, {"calt": True})
            g = [font.glyph_to_string(i.codepoint) for i in buf.glyph_infos]
            if len(g) == n and all(x.endswith((".seq", ".spacer")) for x in g):
                for i, x in enumerate(g):
                    if x.endswith(".seq"):
                        found.setdefault(x, []).append((s, i))
    # shortest string wins, but never one with a slash or bar the piece does not
    # contain: slanted (italic) slashes and bars lean into the neighbouring cell
    best = {}
    for x, options in found.items():
        def stray(opt):
            return sum(1 for c in opt[0] if c in "/|" and CHAR[c] not in x)
        best[x] = min(options, key=lambda o: (stray(o), len(o[0])))
    return best


class Shapes:
    """Builds SCP-style outlines for Fira Code glyph names; None means "use Fira's own"."""

    def __init__(self, scp_font, fira_static, examples):
        self.sset = scp_font.getGlyphSet()
        self.cw = "CFF " not in scp_font
        self.fira = fira_static
        self.fset = fira_static.getGlyphSet()
        self.examples = examples
        self.report = {}

    # -- helpers ---------------------------------------------------------
    def _ops(self, ch):
        rec = DecomposingRecordingPen(self.sset)
        self.sset[ch].draw(rec)
        return rec.value

    def _fira_box(self, name):
        bp = BoundsPen(self.fset)
        self.fset[name].draw(bp)
        return tuple(v * SX for v in bp.bounds) if bp.bounds else None

    def _finish(self, paths):
        return b._union(paths, self.cw)

    def _moved(self, ch, dx=0, dy=0):
        return b._path_from(self._ops(ch), dx) if not dy else self._shift(ch, dx, dy)

    def _shift(self, ch, dx, dy):
        import pathops
        p = pathops.Path()
        rp = RecordingPen()
        rp.value = self._ops(ch)
        rp.replay(TransformPen(p.getPen(), (1, 0, 0, 1, dx, dy)))
        return p

    # -- entry point -----------------------------------------------------
    def __call__(self, name, _clockwise=None):
        for kind, fn in (("spacer", self.spacer), ("liga", self.liga), ("seq", self.seq), ("variant", self.variant)):
            ops = fn(name)
            if ops is not None:
                self.report[name] = kind
                return ops
        self.report[name] = "fira"
        return None

    def spacer(self, name):
        return [] if name.endswith(".spacer") else None

    # -- ligatures -------------------------------------------------------
    def liga(self, name):
        if not name.endswith(".liga"):
            return None
        parts = name[:-5].split("_")
        if tuple(parts) in (("equal", "equal", "equal"), ("exclam", "equal", "equal")):
            return self.triple(name, parts)
        if set(parts) == {"equal"} or (len(set(parts)) == 1 and parts[0] in b.CHEVRONS):
            return b.compose_rails(name, self.sset, self.cw)
        if tuple(parts) == ("exclam", "equal"):
            return self.not_equal(name, parts, 2)
        if set(parts) == {"plus"}:
            return b.compose_joined(name, self.sset, self.cw)
        custom = getattr(self, "lig_" + name[:-5], None)
        if custom:
            return custom(name)
        nudge = b.ref_nudges(self.fira, name, cell=1200, scale=SX)
        key = name[:-5]
        if nudge is None and key in SIDEWAYS:
            # Fira merges or redraws these, but they are still SCP's own characters
            # pulled together: the ends move by the amount Fira squeezes them
            nudge = b.extent_nudges(self.fira, name, cell=1200, scale=SX)
            nudge.update(NUDGE_FIX.get(key, {}))
        if nudge is not None:
            return b.compose_nudged(name, self.sset, nudge, self.cw)
        return None

    def _fira_path(self, name):
        import pathops
        p = pathops.Path()
        rec = DecomposingRecordingPen(self.fset)
        self.fset[name].draw(rec)
        rec.replay(TransformPen(p.getPen(), (SX, 0, 0, SX, 0, 0)))
        return p

    def _slash_centre(self, name):
        """x of the middle of the slash in Fira's glyph (sampled above and below the bars)."""
        p = self._fira_path(name)
        hi, lo = b._span_at(p, 650), b._span_at(p, -40)
        return ((hi[0] + hi[1]) / 2 + (lo[0] + lo[1]) / 2) / 2

    def _rail_rects(self, n, bars):
        """`bars` horizontal rails across n cells, spaced like SCP's own = ."""
        origin = -(n - 1) * b.CELL
        (yl0, yl1, (sx0, sx1)), (yu0, yu1, _) = sorted(self._bands("equal"))[:2]
        cl, cu = (yl0 + yl1) / 2, (yu0 + yu1) / 2
        t = yl1 - yl0
        mid, pitch = (cl + cu) / 2, cu - cl
        centres = [cl, cu] if bars == 2 else [mid - pitch, mid, mid + pitch]
        return [b._rect(origin + sx0, c - t / 2, origin + (n - 1) * b.CELL + sx1, c + t / 2) for c in centres]

    def triple(self, name, parts):
        n = len(parts)
        paths = self._rail_rects(n, 3)
        if parts[0] == "exclam":
            paths.append(self._slash(self._slash_centre(name)))
        return self._finish(paths)

    def not_equal(self, name, parts, n):
        return self._finish(self._rail_rects(n, 2) + [self._slash(self._slash_centre(name))])

    def _slash(self, cx):
        p = b._path_from(self._ops("slash"))
        bb = p.bounds
        return b._clip_y(b._path_from(self._ops("slash"), cx - (bb[0] + bb[2]) / 2), b.SLASH_CLIP)

    # -- arrow / rail pieces ----------------------------------------------
    def seq(self, name):
        if not name.endswith(".seq"):
            return None
        stem = name[:-4]
        role = stem.rsplit("_", 1)[1]
        if stem.startswith("numbersign_"):
            return self.hash_cell(role)
        if stem.startswith("underscore_"):
            return self.underscore_cell(role)
        if stem in ("exclam_equal_middle", "colon_equal_middle"):
            return self.stub_cell(stem.split("_")[0])
        ex = self.examples.get(name)
        if not ex:
            return None
        string, idx = ex
        parts = [CHAR[c] for c in string]
        if "underscore" in parts or "numbersign" in parts or "colon" in parts or "exclam" in parts:
            return None
        whole = b.compose_rails("_".join(parts) + ".liga", self.sset, self.cw)
        if whole is None:
            return None
        xmin = self._fira_box(name)[0]
        extra = max(0, math.ceil((-xmin - 15) / b.CELL))
        n = len(string)
        path = b._path_from(whole, (n - 1 - idx) * b.CELL)
        window = b._rect(-extra * b.CELL - OVERLAP, -1500, b.CELL + OVERLAP, 2000)
        import pathops
        return self._finish([pathops.op(path, window, pathops.PathOp.INTERSECTION)])

    def _bands(self, ch):
        import pathops  # noqa: F401
        _, edges = b.flat_edges(self.sset, ch)
        base = b._path_from(self._ops(ch))
        return [(y0, y1, b._span_at(base, (y0 + y1) / 2)) for y0, y1 in zip(edges[0::2], edges[1::2])]

    def hash_cell(self, role):
        base = b._path_from(self._ops("numbersign"))
        paths = [base]
        for y0, y1, (x0, x1) in self._bands_of_hash():
            if role in ("middle", "end"):
                paths.append(b._rect(-OVERLAP, y0, x0 + 5, y1))
            if role in ("start", "middle"):
                paths.append(b._rect(x1 - 5, y0, b.CELL + OVERLAP, y1))
        return self._finish(paths)

    def _bands_of_hash(self):
        _, edges = b.flat_edges(self.sset, "numbersign")
        bx = b.glyph_box(self.sset, "numbersign")
        edges = [y for y in edges if bx[1] + 10 < y < bx[3] - 10]   # the two bars, not the stems' ends
        base = b._path_from(self._ops("numbersign"))
        out = []
        for y0, y1 in zip(edges[0::2], edges[1::2]):
            sp = b._span_at(base, (y0 + y1) / 2)
            if sp:
                out.append((y0, y1, sp))
        return out

    def underscore_cell(self, role):
        bx = b.glyph_box(self.sset, "underscore")
        x0 = bx[0] if role == "start" else -OVERLAP
        x1 = bx[2] if role == "end" else b.CELL + OVERLAP
        return self._finish([b._rect(x0, bx[1], x1, bx[3])])

    def stub_cell(self, ch):
        """=!= and =:= : the rails stop short of the middle character."""
        paths = [self._shift(ch, 0, 58 if ch == "colon" else 0)]   # Fira centres the colon on the rails
        for y0, y1, _ in self._bands("equal"):
            paths.append(b._rect(-OVERLAP, y0, 90, y1))
            paths.append(b._rect(b.CELL - 90, y0, b.CELL + OVERLAP, y1))
        return self._finish(paths)

    # -- ligatures that need more than sideways nudges ---------------------
    def _lig_boxes(self, name):
        """Fira's contour boxes for the ligature, in SCP units, left to right."""
        return sorted(((x0, y0 + RAW_DY, x1, y1 + RAW_DY) for x0, y0, x1, y1 in b._contour_boxes(self.fset, name, 0, SX)))

    def _plain_boxes(self, ch, dx):
        return [(x0, y0 + RAW_DY, x1, y1 + RAW_DY) for x0, y0, x1, y1 in b._contour_boxes(self.fset, ch, dx, SX)]

    def lig_numbersign_underscore(self, name):
        """# with the underscore running on from it: SCP's # and SCP's underscore weight."""
        boxes = self._lig_boxes(name)
        wide = max(boxes, key=lambda q: q[2] - q[0])
        ub = b.glyph_box(self.sset, "underscore")
        bar = b.glyph_box(self.sset, "bar")
        hash_dx = b.extent_nudges(self.fira, name, cell=1200, scale=SX)[0][0]
        y0 = wide[1]                      # Fira's L: a stem down from the #, then the underscore
        hashed = self._shift("numbersign", -b.CELL + hash_dx, 0)
        foot = hashed.bounds[1]
        left = b._clip_y(hashed, (foot, foot + 8)).bounds[0]   # left edge of the #'s left leg at its foot
        return self._finish([hashed,
                             b._rect(wide[0], y0, wide[2], y0 + (ub[3] - ub[1])),
                             b._rect(left, y0, left + (bar[2] - bar[0]), foot + 20)])

    def lig_less_exclam_hyphen_hyphen(self, name):
        """<!-- : SCP's <, SCP's !, and one hyphen bar running to the end like Fira's."""
        boxes = self._lig_boxes(name)
        chev, bar = boxes[0], boxes[-1]
        mid = boxes[1:-1]
        n = 4
        plain_less = self._plain_boxes("less", -(n - 1) * 1200)
        plain_bang = self._plain_boxes("exclam", -(n - 2) * 1200)
        dx_less = round(chev[0] - min(q[0] for q in plain_less))
        dx_bang = round(sum((q[0] + q[2]) / 2 for q in mid) / len(mid) - sum((q[0] + q[2]) / 2 for q in plain_bang) / len(plain_bang))
        hb = b.glyph_box(self.sset, "hyphen")
        return self._finish([self._shift("less", -(n - 1) * b.CELL + dx_less, 0),
                             self._shift("exclam", -(n - 2) * b.CELL + dx_bang, 0),
                             b._rect(bar[0], hb[1], bar[2], hb[3])])

    def _slash_pair(self, name, first, second):
        box = self._fira_box(name)
        lim = (box[1] + RAW_DY, box[3] + RAW_DY)
        nudge = b.extent_nudges(self.fira, name, cell=1200, scale=SX)
        paths = []
        for k, ch in enumerate((first, second)):
            dx, _ = nudge[k]
            paths.append(b._clip_y(self._shift(ch, -(1 - k) * b.CELL + dx, 0), lim))
        return self._finish(paths)

    def lig_backslash_slash(self, name):
        return self._slash_pair(name, "backslash", "slash")

    def lig_slash_backslash(self, name):
        return self._slash_pair(name, "slash", "backslash")

    # -- look-alikes used by the contextual rules --------------------------
    def variant(self, name):
        base = {"x.multiply": "multiply", "x.multiply.tosf": "multiply"}.get(name, name.split(".")[0])
        if base not in self.sset.keys() or name.split(".")[0] not in ("hyphen", "asterisk", "plus", "colon", "greater", "less", "x"):
            return None
        fb, fv = self._fira_box(name.split(".")[0] if name != "x.multiply.tosf" else "x.multiply"), self._fira_box(name)
        if fb is None or fv is None:
            return None
        dy = round(((fv[1] + fv[3]) - (fb[1] + fb[3])) / 2)
        dx = round(((fv[0] + fv[2]) - (fb[0] + fb[2])) / 2)
        if name == "x.multiply":
            dx = dy = 0
        return self._finish([self._shift(base, dx, dy)])


def add_glyphs(font, fira, names, italic, shapes=None, thin_by=0):
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    src_set = fira.getGlyphSet()
    is_cff = "CFF " in font
    order = list(font.getGlyphOrder())
    hmtx = font["hmtx"]
    if is_cff:
        cff = font["CFF "].cff
        top = cff.topDictIndex[0]
        cs = top.CharStrings
    for name in names:
        ops = None
        if shapes is not None:
            ops = shapes(name, not is_cff)
        if ops is None:
            ops = [] if name.endswith(".spacer") else raw_ops(src_set, name, italic)
            if ops and thin_by:
                ops = thin(ops, thin_by, not is_cff)
        rec = RecordingPen()
        rec.value = ops
        bp = BoundsPen(None)
        rec.replay(bp)
        lsb = int(round(bp.bounds[0])) if bp.bounds else 0
        if is_cff:
            pen = T2CharStringPen(b.CELL, None)
            rec.replay(pen)
            charstring = pen.getCharString(private=top.Private, globalSubrs=cff.GlobalSubrs)
            cs.charStrings[name] = len(cs.charStringsIndex)
            cs.charStringsIndex.append(charstring)
            top.charset.append(name)
        else:
            pen = TTGlyphPen(None)
            rec.replay(pen)
            font["glyf"].glyphs[name] = pen.glyph()
        hmtx[name] = (b.CELL, lsb)
        order.append(name)
    font.setGlyphOrder(order)
    if not is_cff:
        font["glyf"].glyphOrder = order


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


def rename(font, ps_family):
    for n in font["name"].names:
        s = n.toUnicode()
        if n.nameID in (1, 3, 4, 6, 16, 17, 21):
            s = s.replace("Source Code Pro", b.FAMILY).replace("SourceCodePro", ps_family)
        elif n.nameID == 0:
            s = f"{s} {FIRA_NOTE}"
        elif n.nameID == 5:
            s = f"{s.split(';')[0]}; Derived from Source Code Pro with Fira Code style ligatures."
        elif n.nameID == 8:
            continue
        n.string = s
    if "CFF " in font:
        cff = font["CFF "].cff
        top = cff.topDictIndex[0]
        cff.fontNames[0] = cff.fontNames[0].replace("SourceCodePro", ps_family)
        for attr in ("FullName", "FamilyName"):
            v = getattr(top, attr, None)
            if v:
                setattr(top, attr, v.replace("Source Code Pro", b.FAMILY).replace("SourceCodePro", ps_family))
    font["OS/2"].achVendID = "NONE"
    if "DSIG" in font:
        del font["DSIG"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scp", required=True, type=Path)
    ap.add_argument("--fira", required=True, type=Path, help="unzipped Fira Code release (ttf/, variable_ttf/)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--only")
    ap.add_argument("--shapes", action="store_true", default=True)
    ap.add_argument("--raw", dest="shapes", action="store_false", help="Fira Code shapes everywhere (no SCP drawing)")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    ps_family = b.FAMILY.replace(" ", "")
    fira_static = TTFont(args.fira / "ttf" / "FiraCode-Regular.ttf")
    gsub = fira_static["GSUB"].table
    gsub.ensureDecompiled(recurse=True)
    seen, made = mentioned(gsub)
    cache = {}
    examples = seq_examples(args.fira / "ttf" / "FiraCode-Regular.ttf")

    for fmt in ("OTF", "TTF"):
        for path in sorted((args.scp / fmt).glob("SourceCodePro-*")):
            if args.only and args.only not in path.name:
                continue
            weight, italic = b.style_of(path)
            font = TTFont(path)
            have = set(font.getGlyphOrder())
            names = sorted(g for g in made if g not in have and g not in SKIP)
            fira = fira_instance(cache, args.fira, FIRA_WEIGHT[weight], names)
            available = have | set(names)
            kept_top, kept, dropped = b.select_lookups(gsub, available)
            slash_zero(font)
            shapes = Shapes(font, fira_static, examples) if args.shapes else None
            add_glyphs(font, fira, names, italic, shapes, THIN.get(weight, 0))
            if args.report:
                import collections
                print(dict(collections.Counter(shapes.report.values())))
                print("raw:", " ".join(sorted(n for n, k in shapes.report.items() if k == "fira")))
            b.inject_calt(font, kept_top, kept)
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
            print(f"{dest.name}: +{len(names)} glyphs, {len(kept)} lookups kept, {len(dropped)} dropped, Fira wght {FIRA_WEIGHT[weight]}")


if __name__ == "__main__":
    sys.exit(main())
