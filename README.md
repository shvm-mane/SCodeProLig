<h1 align="center">SCodeProLig</h1>

<p align="center">
  Source Code Pro <code>+</code> Fira Code ligatures
</p>

<p align="center">
  <a href="https://github.com/shvm-mane/SCodeProLig/releases/latest"><b>DOWNLOAD</b></a>
</p>

![preview](preview.png)

## what it does

- all of Fira Code's ligatures (`->` `=>` `!==` `<=` `|>` `<$>` `www` etc), same `calt` rules as Fira Code, still monospaced
- redrawn in SCP's style (built from SCP's own outlines, every weight): arrows, `==` `===` `!=` `!==`, `++`, `//`, `::`, `<*>`, plus the letter ones: `&&` `%%` `??` `www` `<$>` `#(` `<!--` etc
- not redrawn: `<=` `>=` `<>` `|>` `<|` and the `~` waves (`~>` `~~` `<~`) are geometric shapes, so they keep Fira's, scaled and weight-matched
- zero has the slash, not the dot
- all 7 weights + italics, otf / ttf / woff2

checked against Fira Code on 40k+ strings, ligature output is identical.

## install

1. download `SCodeProLig-otf.zip` from [releases](https://github.com/shvm-mane/SCodeProLig/releases/latest), unzip
2. open all the fonts → install
3. pick **SCodeProLig** in your editor (vs code: `"editor.fontLigatures": true`)

## credits

- **[Source Code Pro](https://github.com/adobe-fonts/source-code-pro)** by Paul D. Hunt & Teo Tuominen (Adobe): the letters
- **[Fira Code](https://github.com/tonsky/FiraCode)** by Nikita Prokopov & the Fira Code Project Authors: the ligatures
- v1 used [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono)'s ligatures instead, still in the old releases
- **[Hasklig](https://github.com/i-tu/Hasklig)**, **[SemanticCode](https://github.com/ed359/SemanticCode)**, **[Ligaturizer](https://github.com/ToxicFrog/Ligaturizer)** reference, no code used

## license

[SIL OFL 1.1](OFL-SourceCodePro.txt) ([Fira Code's](OFL-FiraCode.txt)). "Source" is a reserved name, hence the new name.
