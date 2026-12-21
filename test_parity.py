#!/usr/bin/env python3
"""Check SCodeProLig shapes text the way Fira Code does.

Shapes a few thousand strings in the original Fira Code and in the built font
and requires the same glyph names, advances all 600 (monospace), per string.

  python -I test_parity.py --fira <unzipped Fira Code release> --built dist/TTF/SCodeProLig-Regular.ttf
"""
import argparse
import itertools
import sys
from pathlib import Path

import uharfbuzz as hb

HAND = """-> --> ---> => ==> <- <-- <-> <=> <== <==> >= <= |-> |- -| ||= =<< >>= ->> <<- >>- -<< >- -<
== === != !== =/= /= /== =!= ++ +++ :: ::: ::= := =: .. ... ..= ..< .? ?. ?? ;; !! !!. ** *** *> */ /* // /// \\\\ /\\ \\/
|| ||| |>  <| <|> ||> <|| <||| |||> |} |] {| [| [||] <$ <$> $> <+ <+> +> <* <*> </ </> /> <!-- <!--- --> <~ <~~ ~> ~~> ~- -~ ~~ ~@
<> << <<< >> >>> #{ #[ #( #_ #_( #? #: #! #= ## ### #### ]# && %% ^= www wwww 0xFF 2x4 1x1 a-b a+b a*b a:b x*y
const f = (a, b) => a >= b && a !== c || d <= e ? x : y; if (x != y) { z->w; } // comment /* block */ <!-- html -->
for i in 0..10 { a ??= b; c ?. d } let v = [1,2,3] |> map(f) <$> g <*> h; x := y; a == b === c; 0x1F + 2x3 - y"""


def corpus():
    out = []
    for line in HAND.splitlines():
        out += line.split(" ") + [line]
    alphabet = "<>-=|/#_:!.~*+"
    for n in (2, 3, 4):
        out += ["".join(t) for t in itertools.product(alphabet, repeat=n)]
    out += ["a" + s + "b" for s in ("-", "+", "*", ":", ".", "->", "<-", "=>", "::", "--", "==", "##")]
    return [s for s in dict.fromkeys(out) if s]


def shape(font, text):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"calt": True, "liga": True})
    return [font.glyph_to_string(i.codepoint) for i in buf.glyph_infos], [p.x_advance for p in buf.glyph_positions]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fira", required=True, type=Path)
    ap.add_argument("--built", required=True, type=Path)
    a = ap.parse_args()
    ref = hb.Font(hb.Face(hb.Blob.from_file_path(str(a.fira / "ttf" / "FiraCode-Regular.ttf"))))
    got = hb.Font(hb.Face(hb.Blob.from_file_path(str(a.built))))
    bad, strings = [], corpus()
    for s in strings:
        (g1, _), (g2, adv) = shape(ref, s), shape(got, s)
        if g1 != g2 or set(adv) - {600}:
            bad.append((s, g1, g2, set(adv)))
    for s, g1, g2, adv in bad[:12]:
        print(f"MISMATCH {s!r}\n  fira: {g1}\n  ours: {g2} {adv}")
    print(f"{len(strings)} strings, {len(bad)} mismatches")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
