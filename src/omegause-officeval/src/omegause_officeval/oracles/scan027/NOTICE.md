# OfficeVal 027 search layer

`transcript.json` contains a transcription of the A4 reflow of the scan released with [OmegaUse-OfficeVal](https://huggingface.co/datasets/baidu-frontier-research/OmegaUse-OfficeVal) at dataset revision `c4c2a62a5911f7a4aebf3435c6dbf48458d40b9e`. The source PDF has SHA-256 `4f9fda45ce601f9859a10f1d39d63e7cf50d5af2e4865dfb71911fda66e8028e`. Apple Vision produced the initial text and normalized boxes. Review against the page images corrected the page-six question number and a page-two chart tick. The search layer may retain OCR errors. See `assets/TRANSCRIPT-LICENSE.txt`.

`ScanSerif-Regular.ttf` and `ScanSerif-Bold.ttf` contain only the glyphs required by the search layer. They derive from the regular and bold Simplified Chinese faces of Noto Serif CJK in Debian's `fonts-noto-cjk` package. FontTools converted the outlines to TrueType. See `assets/FONT-OFL.txt`.
