#!/usr/bin/env python3
"""Shape code strings with HarfBuzz in JetBrains Mono and in the built font and
require identical ligature glyph sequences (SPC / *.liga). Needs `uharfbuzz`.

  python test_parity.py --jbm JetBrainsMono --built dist/TTF/SCodeProLig-Regular.ttf
"""
import argparse
import sys
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

CODE = ["a -> b", "x => y", "if (a != b && c !== d) {}", "a <= b >= c", "<!-- html -->",
        "</div>", "a == b === c", "x ==== y", "<<<< x >>>>", "#!/bin/sh", "a::b", "a ?? b ?. c",
        "x |> f <| y", "0xFF && 0x1F", "List<Int>->Int", "-- haskell", "a >>= b =<< c",
        "i++ + --j", "a ... b ..< c", "{{ t }}", "x := y", "a /= b", "::: ===> <=> <==>",
        "<-> <--> --> ---", "~> <~ ~~> <~~", "<-<-", "<-<<-<", "a \\/ b", "a /\\ b"]


def shape(path, text):
    f = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    b = hb.Buffer(); b.add_str(text); b.guess_segment_properties()
    hb.shape(f, b, {"calt": True})
    return [f.glyph_to_string(i.codepoint) for i in b.glyph_infos], [p.x_advance for p in b.glyph_positions]


def norm(names):  # base glyph names differ between fonts; ligature machinery must not
    return [n if n == "SPC" or n.endswith(".liga") else "g" for n in names]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jbm", type=Path, required=True)
    ap.add_argument("--built", type=Path, required=True)
    a = ap.parse_args()
    ref = a.jbm / "fonts" / "ttf" / "JetBrainsMono-Regular.ttf"
    tt = TTFont(ref)
    rc = {v: k for k, v in tt.getBestCmap().items()}
    seqs = set()
    for g in tt.getGlyphOrder():
        if g.endswith(".liga"):
            parts = g[:-5].split("_")
            if all(p in rc for p in parts):
                seqs.add("".join(chr(rc[p]) for p in parts))
    corpus = sorted(seqs) + [f"a {s} b" for s in seqs] + [s + s for s in seqs] + CODE
    bad = 0
    for t in corpus:
        (rn, _), (bn, adv) = shape(ref, t), shape(a.built, t)
        if norm(rn) != norm(bn) or any(w != 600 for w in adv):
            bad += 1
            print("MISMATCH", repr(t), rn, bn)
    print(f"{len(corpus)} strings, {bad} mismatches")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
