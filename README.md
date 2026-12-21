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
- **everything else:** letters are untouched SCP. all 7 weights + italics, otf / ttf / woff2

checked against JBM on ~490 code strings, ligature output is identical.

## install

1. download `SCodeProLig-otf.zip` from [releases](https://github.com/shvm-mane/SCodeProLig/releases/latest) and unzip
2. open all the fonts → **install** (mac: font book, windows: right click → install)
3. pick **SCodeProLig** in your editor. vs code: `"editor.fontLigatures": true`

## good to know

- ligature shapes are JBM's, not redrawn in SCP's style, so a ligated `->` looks a bit different from a lone `-` `>`
- ligature stroke weight is matched per weight. extralight and light are a bit heavier than the letters (JBM's thinnest is thicker)
- new glyphs have no ttf hinting, so tiny sizes on windows might look rough
- no variable font

## credits

- **[Source Code Pro](https://github.com/adobe-fonts/source-code-pro)** by Paul D. Hunt & Teo Tuominen (Adobe): all the letters
- **[JetBrains Mono](https://github.com/JetBrains/JetBrainsMono)** by the JetBrains Mono Project Authors: the ligature glyphs and rules
- **[Hasklig](https://github.com/i-tu/Hasklig)** and **[SemanticCode](https://github.com/ed359/SemanticCode)**: what i tried first, didn't use their code

## license

[SIL OFL 1.1](OFL-SourceCodePro.txt) ([JetBrains Mono's](OFL-JetBrainsMono.txt)). the names "Source" and "JetBrains Mono" are reserved, hence the new name.
