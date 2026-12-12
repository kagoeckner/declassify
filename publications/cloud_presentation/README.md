# Cloud technical presentation

The 16-slide cloud deck continues the original ethics presentation's navy/red, white-card, 16:9 visual style. It uses **Noto Sans**, matching the font actually embedded by the earlier ethics PDF renderer. The new deck contains native editable PowerPoint text, shapes, diagrams and connectors, with source-specific speaker notes. It contains no flattened slide images, screenshots, audio or video.

Final artifacts are [the editable PPTX](../../assets/publications/declassify-cloud-computing-presentation.pptx) and [the matching PDF](../../assets/publications/declassify-cloud-computing-presentation.pdf). [The readable source](presentation_source.md) and [slide/source manifest](slide_manifest.json) are generated from the same builder content.

## Rebuild

Use Python 3.12 or newer with `python-pptx==1.0.2`. This document-building dependency is separate from the application environment; no application dependencies are changed.

```sh
python -m venv /tmp/declassify-presentation-tools
/tmp/declassify-presentation-tools/bin/pip install python-pptx==1.0.2
/tmp/declassify-presentation-tools/bin/python publications/cloud_presentation/build_presentation.py
```

Install the Noto Sans font and LibreOffice, then export the actual PPTX. Use a fresh writable profile and font cache. Example, from the repository root:

```sh
mkdir -p /tmp/declassify-presentation-cache
XDG_CACHE_HOME=/tmp/declassify-presentation-cache libreoffice \
  -env:UserInstallation=file:///tmp/declassify-presentation-profile \
  --headless --convert-to 'pdf:impress_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"false"}}' \
  --outdir assets/publications \
  assets/publications/declassify-cloud-computing-presentation.pptx
```

LibreOffice version/font substitution can change line wrapping. Check every exported slide at normal presentation size after rebuilding. The PDF preserves searchable text and working hyperlinks; it is not asserted to meet PDF/UA. Tagging is disabled to avoid the renderer's invalid structure-tree warnings, also seen in the original ethics PDF. The deck's small source/footer text is supplementary; readable reference labels are on slide 16 and complete links are in speaker notes. Evidence URLs pin the actual December 12 integration source commit rather than a changing branch.

## Scope and disclosure

The technical claims come from the repository's implemented source and dated evidence. The 349.00-second relocation test is distinct from the earlier 325.36-second run. The two model times are individual observations, not a benchmark. The deck retains unaccepted broader model quality and known dependency findings. It makes no agency authorization, customer acceptance or general security certification claim.

OpenAI ChatGPT/Codex assisted extensively with construction, source review, writing and layout of these academic materials. The AI-use slide distinguishes saved initial suggestions from private live Qwen inference. Kyle Goeckner-Wald remains responsible for verification and the final work.
