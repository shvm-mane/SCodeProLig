<h1 align="center">SCodeProLig</h1>

<p align="center">
  i gave Source Code Pro its own* ligatures.
</p>

<p align="center">
  <a href="https://github.com/shvm-mane/SCodeProLig/releases/latest"><b>DOWNLOAD</b></a>
</p>

![preview](preview.png)

## what it does

- all 153 of JBM's ligatures (`->` `=>` `!==` `<=` `|>` etc), built the same way JBM does it (`calt`), still monospaced
- 93 are redrawn from SCP's own shapes (arrows, `!=`, `==`, `++`, `::`, `{{`, `&&`...)
- *the other 60 (`<=` `>=` `<>` `|>` `~>` etc) keep JBM's shapes
- zero has the slash (backslash), not the dot
- `===` and `!==` have 3 bars
- all 7 weights + italics, otf / ttf / woff2

## install

1. download `SCodeProLig-otf.zip` from [releases](https://github.com/shvm-mane/SCodeProLig/releases/latest), unzip
2. open all the fonts → install
3. pick **SCodeProLig** in your editor (vs code: `"editor.fontLigatures": true`)

## credits

- **[Source Code Pro](https://github.com/adobe-fonts/source-code-pro)** by Paul D. Hunt & Teo Tuominen (Adobe): the letters
- **[JetBrains Mono](https://github.com/JetBrains/JetBrainsMono)** by the JetBrains Mono Project Authors: the ligatures
- **[Hasklig](https://github.com/i-tu/Hasklig)**, **[SemanticCode](https://github.com/ed359/SemanticCode)**, **[Ligaturizer](https://github.com/ToxicFrog/Ligaturizer)** reference, no code used

## license

[SIL OFL 1.1](OFL-SourceCodePro.txt) ([JetBrains Mono's](OFL-JetBrainsMono.txt)). "Source" and "JetBrains Mono" are reserved names, hence the new name.
