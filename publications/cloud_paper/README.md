# Cloud-computing paper source

The [Markdown manuscript](declassify_cloud_computing_paper.md) is the shared text
source for the [PDF](../../assets/publications/declassify-cloud-computing-paper.pdf)
and [editable DOCX](../../assets/publications/declassify-cloud-computing-paper.docx).
The document is a course-project engineering paper in IEEE conference style,
not an IEEE publication or a claim of conference acceptance. It retains the
earlier ethics paper's careful argumentative voice and navy/red identity while
using a two-column manuscript with no separate cover.

## Build

Use Python 3.12 with the publication-only dependencies in
[`requirements.txt`](requirements.txt), Poppler's `pdftoppm`, and installed
Liberation Serif and Noto Sans fonts:

```sh
python publications/cloud_paper/build_cloud_paper.py
```

The builder makes no network, cloud or model request and does not change runtime
code or state. It writes the canonical PDF/DOCX and the four figure assets.
Body text is 10 pt Times-compatible serif with 12 pt leading; captions and figure
labels are at least 9 pt. The PDF uses
embedded Liberation Serif/Noto Sans subsets. The editable DOCX uses the same
manuscript and high-resolution previews of the vector figures.

[`figures/`](figures/) contains SVG and PDF vector exports, plus 300 dpi PNGs for
Word. Their geometry and observed values are defined in the builder; no image
generation is used. Figure 3 contains two individual measured requests, with no
average, error bar, fitted trend or benchmark claim. Figure 4 shows parallel
admission budgets rather than a sequence between inference and authentication.

## Evidence and scope

The paper cites dated project evidence under `cloud/docs/`, including the actual
model observations, restart and deployment preservation, final application and
relocation tests, live security checks and conditional model-dependency review.
Primary technical and public-authority documentation supplies the general
framework context. The course handout is identified as an unpublished class
source. References use numbered citations and complete URLs.

The text discloses AI assistance, previous-project reuse and the distinction
between saved suggestions, live Qwen drafts, deterministic checks, application
references and the analyst's own recommendation. No user study, independent
human acceptance, general model accuracy, throughput benchmark, image-wide
security or agency authorization is claimed. All exercise records are fictional.

Final render hashes, every-page native visual review, font/page-size checks and
reference-check notes are retained separately in the private publication-review
workspace. They are distinct from the application's runtime validation.
