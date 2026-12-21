<h1 align="center">SCodeProLig</h1>

<p align="center">
  Source Code Pro <code>+</code> JetBrains Mono ligatures
</p>

<p align="center">
  <a href="https://github.com/shvm-mane/SCodeProLig/releases/latest"><b>DOWNLOAD</b></a>
</p>

i frankensteined Source Code Pro and JetBrains Mono ligatures together bcz Hasklig was built around haskell syntax.
also [Ligaturizer](https://github.com/ToxicFrog/Ligaturizer) just copied Fira Code's ligatures instead of drawing around the font.

![preview](preview.png)

## what it does

- **ligatures:** all 153 of JBM's (`->` `=>` `!==` `<=` `<!--` `|>` `www` etc), done the same way JBM does it
- **same rules:** it's `calt`, not `liga`. leading chars turn into an empty glyph, the last one draws the whole ligature, so everything stays monospaced and the cursor still moves per character
- **redrawn in SCP's style:** 93 of the 153 are built from SCP's own outlines, not JBM's shapes: arrows and bars (`->` `=>` `<->` `>>=` `|->` `==` `===`), `!=` `!==` `=/=`, `++` `__`, and everything JBM only spaces out (`::` `..` `{{` `&&` `||` `//` `??`). they match the letters at every weight
- **still JBM's shapes (60):** the ones that are their own symbol: `<=` `>=` `<>` `|>` `<|` `<$>` `<!--` `~>` `<~` `##` `#(` etc. weight-matched but not redrawn
- **everything else:** letters are untouched SCP. all 7 weights + italics, otf / ttf / woff2

checked against JBM on ~490 code strings, ligature output is identical.

## install

1. download `SCodeProLig-otf.zip` from [releases](https://github.com/shvm-mane/SCodeProLig/releases/latest) and unzip
2. open all the fonts → **install** (mac: font book, windows: right click → install)
3. pick **SCodeProLig** in your editor. vs code: `"editor.fontLigatures": true`

## good to know

- those 60 JBM-shaped ones need drawing by hand in a font editor, you can't build a `≤` or `▷` out of SCP's outlines automatically
- extralight / light: JBM's thinnest is thicker than SCP's, so the 60 JBM-shaped ones are a bit heavy there. the 93 redrawn ones match
- new glyphs have no ttf hinting, so tiny sizes on windows might look rough
- no variable font
- v1 (the first release) was raw JBM shapes everywhere, `--style jbm` still builds that

## credits

- **[Source Code Pro](https://github.com/adobe-fonts/source-code-pro)** by Paul D. Hunt & Teo Tuominen (Adobe): all the letters
- **[JetBrains Mono](https://github.com/JetBrains/JetBrainsMono)** by the JetBrains Mono Project Authors: the ligature glyphs and rules
- **[Hasklig](https://github.com/i-tu/Hasklig)** and **[SemanticCode](https://github.com/ed359/SemanticCode)**: what i tried first, didn't use their code

## license

[SIL OFL 1.1](OFL-SourceCodePro.txt) ([JetBrains Mono's](OFL-JetBrainsMono.txt)). the names "Source" and "JetBrains Mono" are reserved, hence the new name.
