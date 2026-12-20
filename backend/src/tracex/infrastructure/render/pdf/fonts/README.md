# The faces the report PDF is set in

Five font files, embedded whole in every report the renderer writes. They are here because the page used to be set in
the base-14 faces every PDF reader already has, and those carry no non-Latin script: an Arabic project name was printed
as question marks, and every width on the page came from an estimate of half an em per character rather than from a
font, so a line of wide letters could run past the margin. The renderer reads these files at run time - their cmap for
coverage, their hmtx for advances - so no metric in it is typed from memory.

They are redistributable and embeddable under the licence in `LICENSE` beside them, which is the licence file that
shipped with the release. Read that file, not this one, for the terms.

## Where each file came from

Upstream: the DejaVu fonts project, https://dejavu-fonts.github.io/, repository `dejavu-fonts/dejavu-fonts`, release tag
`version_2_37` (published 2016-07-30T10:56:01Z).

| File | Bytes | SHA-256 | Downloaded from |
| --- | --- | --- | --- |
| `DejaVuSans.ttf` | 757,076 | `7da195a74c55bef988d0d48f9508bd5d849425c1770dba5d7bfc6ce9ed848954` | `dejavu-sans-ttf-2.37.zip` |
| `DejaVuSans-Bold.ttf` | 705,684 | `e6476c1b80502924294eed40894c5b18e06c181444ca953e5334262df9c27724` | `dejavu-fonts-ttf-2.37.zip` |
| `DejaVuSansMono.ttf` | 340,712 | `b4a6c3e4faab8773f4ff761d56451646409f29abedd68f05d38c2df667d3c582` | `dejavu-fonts-ttf-2.37.zip` |

The two archives, as observed on the release page https://github.com/dejavu-fonts/dejavu-fonts/releases/tag/version_2_37
and downloaded by their direct asset URLs:

- `dejavu-sans-ttf-2.37.zip` - 417,746 bytes, SHA-256 `5c6e497a2f36552cb5ffb112c413a6af39c0f3c47653662b90b4fa6499822fd7`,
  https://github.com/dejavu-fonts/dejavu-fonts/releases/download/version_2_37/dejavu-sans-ttf-2.37.zip . It carries the
  regular sans face only, which is why the other two come from the wider archive.
- `dejavu-fonts-ttf-2.37.zip` - 5,522,795 bytes, SHA-256 `7576310b219e04159d35ff61dd4a4ec4cdba4f35c00e002a136f00e96a908b0a`,
  https://github.com/dejavu-fonts/dejavu-fonts/releases/download/version_2_37/dejavu-fonts-ttf-2.37.zip . It carries all
  seven weights and the monospace faces.

The regular face in the two archives is byte-identical, which is why the narrower download is cited for it: the same
bytes for a tenth of the transfer.

The licence text is upstream's own `LICENSE`, taken from the release archive (8,816 bytes, SHA-256
`7a083b136e64d064794c3419751e5c7dd10d2f64c108fe5ba161eae5e5958a93`) and confirmed identical to the repository's copy
at the tag, https://raw.githubusercontent.com/dejavu-fonts/dejavu-fonts/version_2_37/LICENSE . It carries three notices:
Bitstream Vera (c) 2003 Bitstream, Inc., the Arev copyright (c) 2006 Tavmjong Bah for the glyphs imported from Arev, and
the AMSFonts notice for the math face. Both font notices grant, without payment, the rights to use, copy, merge, publish
and distribute the font, and to modify it provided a modified font is renamed; they require the notices to travel with
every copy, and they forbid selling the typefaces by themselves. Nothing in either restricts embedding a font in a
document.

## The CJK pair

| File | Bytes | SHA-256 | Downloaded from |
| --- | --- | --- | --- |
| `NotoSansSC-Regular.otf` | 8,331,336 | `faa6c9df652116dde789d351359f3d7e5d2285a2b2a1f04a2d7244df706d5ea9` | `18_NotoSansSC.zip` |
| `NotoSansKR-Regular.otf` | 4,644,748 | `69975a0ac8472717870aefeab0a4d52739308d90856b9955313b2ad5e0148d68` | `17_NotoSansKR.zip` |

Upstream: the Noto CJK project, repository `notofonts/noto-cjk`, release tag `Sans2.004` (published 2022-01-27),
release page https://github.com/notofonts/noto-cjk/releases/tag/Sans2.004 . Each zip carries seven weights and these two
files are the Regular from each, downloaded by direct asset URL:

- `18_NotoSansSC.zip` - 50,077,940 bytes, SHA-256 `4d107c09ada479d3e48b6e78c83835773cbd9214bf6e12cdb7b60f8e068292ec`,
  https://github.com/notofonts/noto-cjk/releases/download/Sans2.004/18_NotoSansSC.zip
- `17_NotoSansKR.zip` - 26,036,461 bytes, SHA-256 `ac7eeb4e2b0d41de8ff31b2d6e1e2a41caf253fd5cefb380bfa1f40f1747b612`,
  https://github.com/notofonts/noto-cjk/releases/download/Sans2.004/17_NotoSansKR.zip

Licence: SIL Open Font License 1.1, whose own preamble states the fonts "can be bundled, embedded, redistributed". The
licence text is `LICENSE-Noto.txt` beside the two faces, taken from the release archive (4,301 bytes, SHA-256
`6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2`); it is identical in both zips. The copyright and
trademark notices, read from each file's own name table rather than from the family's reputation: "(c) 2014-2021 Adobe
(http://www.adobe.com/)." and "Noto is a trademark of Google Inc." Neither face is modified, so no reserved-font-name
condition applies.

Why two faces and not one: no single face under the size the batch allowed draws all three CJK languages. Measured
against a sample of 21 non-ASCII characters spanning Japanese, Simplified Chinese and Korean, SC draws 16 of 21 and
misses the five Hangul syllables; KR draws 19 of 21 and misses two simplified-only characters (U+8BC1, U+9A8C); together
they draw 21 of 21. The only single face that drew 21 of 21 in the same test was NotoSansMonoCJKjp-Regular.otf at
16,424,156 bytes, nearly twice the pair.

## What they cover, measured from the files

`DejaVuSans.ttf` maps 5,918 characters: Latin, Latin-1, Greek, Cyrillic, punctuation including the em dash and the curly
quotes, the Arabic block and its presentation forms (so an Arabic name is drawn joined and right to left rather than as
question marks), and Hebrew. It carries no CJK, which is what the Noto pair above is for: the renderer tries the
faces in order, so Latin and Arabic stay in the DejaVu faces and an ideograph or a Hangul syllable is drawn from the
first Noto face that carries it.

## Adding a face

Any `.ttf` or `.otf` file dropped into this directory is appended to all three stacks as a fallback: characters the
DejaVu faces carry are still set in them, and anything else is looked up in the new file. That is the whole of adding
script coverage - there is no list to edit and no code to change - but the file's licence has to be one that permits
redistribution in this repository and embedding in a document, and its terms and provenance belong in this README with
it. Nothing is ever subsetted: a subset is a modified font, which the licences above allow only under a rename, and it
would also mean the bytes in the repository are no longer the bytes upstream published.
