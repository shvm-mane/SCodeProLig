<h1 align="center">SCodeProLig</h1>

<p align="center">
  Source Code Pro <code>+</code> JetBrains Mono ligatures
</p>

<p align="center">
  <a href="https://github.com/shvm-mane/SCodeProLig/releases/latest"><b>DOWNLOAD</b></a>
</p>

i frankensteined source code pro and jetbrains mono ligatures together bcz Hasklig was built around haskell syntax.

![preview](preview.png)

## what it does

- **ligatures:** all 153 of jetbrains mono's (`->` `=>` `!==` `<=` `<!--` `|>` `www` etc), done the same way jetbrains mono does it
- **same rules:** it's `calt`, not `liga`. leading chars turn into an empty glyph, the last one draws the whole ligature, so everything stays monospaced and the cursor still moves per character
- **everything else:** letters are untouched source code pro. all 7 weights + italics, otf / ttf / woff2

checked against jetbrains mono on ~490 code strings, ligature output is identical.

## install

1. download `SCodeProLig-otf.zip` from [releases](https://github.com/shvm-mane/SCodeProLig/releases/latest) and unzip
2. open all the fonts → **install** (mac: font book, windows: right click → install)
3. pick **SCodeProLig** in your editor. vs code: `"editor.fontLigatures": true`

terminal.app can't do ligatures. iterm2 needs "use ligatures" on.

## good to know

- ligature shapes are jetbrains mono's, not redrawn in source code pro's style, so a ligated `->` looks a bit different from a lone `-` `>`
- ligature stroke weight is matched per weight. extralight and light are a bit heavier than the letters (jb mono's thinnest is thicker)
- new glyphs have no ttf hinting, so tiny sizes on windows might look rough
- no variable font

## build it yourself

```
git clone https://github.com/JetBrains/JetBrainsMono
git clone --branch release https://github.com/adobe-fonts/source-code-pro scp-release
pip install fonttools brotli skia-pathops uharfbuzz
python build_ligatures.py --scp scp-release --jbm JetBrainsMono --out dist
python test_parity.py --jbm JetBrainsMono --built dist/TTF/SCodeProLig-Regular.ttf
```

## credits

- **[Source Code Pro](https://github.com/adobe-fonts/source-code-pro)** by Paul D. Hunt & Teo Tuominen (Adobe): all the letters
- **[JetBrains Mono](https://github.com/JetBrains/JetBrainsMono)** by the JetBrains Mono Project Authors: the ligature glyphs and rules
- **[Hasklig](https://github.com/i-tu/Hasklig)** and **[SemanticCode](https://github.com/ed359/SemanticCode)**: what i tried first, didn't use their code

## license

[SIL OFL 1.1](OFL-SourceCodePro.txt) ([jetbrains mono's](OFL-JetBrainsMono.txt)). the names "Source" and "JetBrains Mono" are reserved, hence the new name.
