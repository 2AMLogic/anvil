# anvil:deck — Reference Details

Extended background, design rationale, and format details for the `deck` skill. The primary skill contract lives in [SKILL.md](../SKILL.md).

## Version layout & `.latest` symlinks

- **Body filename (`deck.md`)**: retained instead of slug-echo `<thread>.md` because `marp` invocations, `templates/deck.md.j2`, and consumer share/CI scripts expect `deck.md`.
- **Migrating older layouts**: flat `<thread>.{N}/` dirs authored pre-#382 are migrated under `<thread>/` by `anvil:project-migrate`.
- **`.latest` convenience symlinks**: consumers may maintain `<thread>.latest` / `<thread>.latest.{review,design,audit}` symlinks (`anvil/lib/snippets/version_layout.md`); discovery globs (`<thread>.{N}.*/`) ignore them.

## Source-of-truth materials taxonomy (`<thread>/refs/`)

Coexists with generic `refs/` and `assets/` (disambiguated by filename + extension, no manifest in v0):
- `cv.pdf` / `cv.md`, `founder-bio.md` — founder/team claims (Slide 10).
- `transcript-*.md` — founder quotes, "Why now" / "Problem" framing.
- `filing-*.pdf`, `paper-*.pdf` — public filings, S-1s, cited research papers.
- `email-loi-*.md`, `loi-*.md`, `quote-*.md` — traction letters and customer quotes (Slide 8).
- `image-*.{png,jpg}` — cleared-for-deck reference imagery for back-checks (coexists with `<thread>/assets/`).
- Markdown/text/JSON are read directly; PDFs and images are presence-only signals in v0 (deferred to #167).

## Pre-flight & post-render lint details

- **Pre-flight overflow lint (`anvil.lib.marp_lint`)**: catches "figure + 4 bullets + footer", `_class: ask` H1+H2+bullets, dense lists/tables/code. Does not catch font-fallback or semantic overflow. Escape hatch: `<!-- anvil-lint-disable: slide-content-overflow -->` (downgrades to `info`; document rationale in `speaker-notes.md`). Ported brand themes declare geometry via `/* @anvil-capacity ... */` (`brand-theme-porting.md`).
- **Post-render auto-shrink detector (`anvil.skills.deck.lib.auto_shrink_detector`, optional `[auto_shrink]` extra)**: flags Marp CSS `fit-to-frame` shrink via a 2-of-3 composite over per-class bottom margin, top margin, and content area (skipping singleton classes). Graceful-skips when `Pillow`/`numpy` or `deck.pdf` is missing.
- **Post-render text-layer-completeness gate (`anvil.skills.deck.lib.text_layer_completeness`, #983)**: runs `pdftotext` and confirms each slide's last checkable source line appears on its rendered PDF page (works on singletons too). Escape hatch: `<!-- anvil-lint-disable: text-layer-completeness -->`.

## Asset generation & Marp format details

- **Deterministic paths**: Mermaid (`figures/src/*.mmd` → SVG/PNG via `mmdc`), Matplotlib (`figures/src/*.py` + `*.csv` → PNG), and consumer-provided imagery in `<thread>/assets/`.
- **Generative imagery (`deck-imagegen`)**: opt-in via `imagery_policy: generative-eligible` (or `.anvil/config.json` `deck.imagegen.default_policy`, still overridable per thread); writes `<thread>.{N}/assets/generated/<slot>.png` + `_prompts.json` (`prompt_journal.py`, `imagegen.py`, `placeholder_backend.py`, `deck-imagegen-onboarding.md`). `deck-design` runs an additive-ness pass (#547); `imagegen_phrases.py` holds `ALLOWED_ATTRIBUTION_PHRASES` and `FORBIDDEN_DOCUMENTARY_PHRASES`.
- **Format comparison**: Marp markdown is primary (plaintext diffable, `---` slides, clean PDF/PPTX export, CSS themes). PowerPoint binary is export-only (`--pptx`), Beamer LaTeX is consumer-override-only, HTML frameworks have uneven PDF export.
- **Math & inline HTML**: `math: mathjax` and `html: true` are pinned in `templates/deck.md.j2` and `anvil/lib/marp/config.yml`. Inline ```` ```mermaid ```` blocks render as raw monospace in PDF, so diagrams must pre-render to PNG (`assets/marp-renderer.md`).
- **Imagery style presets**: `assets/imagery-style-presets.md`.
