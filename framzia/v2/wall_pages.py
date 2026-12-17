from html import escape
import posixpath
from urllib.parse import quote

from .artistic_pages import STYLE, json_details, paragraph, snapshot_link
from .store import output_path, relative_path


WALL_STYLE = """
.composition{margin:2rem 0}.composition img{display:block;width:100%;height:auto;border:1px solid var(--line)}
.composition figcaption{padding:.8rem 0;color:var(--muted)}.review-label{font-size:.85rem;letter-spacing:.05em;color:var(--accent)}
.details-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr));gap:2rem}
.detail-card{margin:0;min-width:0}.detail-card img{display:block;width:100%;height:auto;max-height:650px;object-fit:contain;object-position:left;background:#e9e5da}
.detail-card figcaption{padding:1rem 0}.decision{border-top:2px solid var(--accent);padding-top:1rem}.review-token{display:block;font-size:.75rem;overflow-wrap:anywhere}
"""


def artifact_link(root, folder, reference):
    base = relative_path(root, output_path(root, folder))
    return escape(quote(posixpath.relpath(reference["path"], base), safe="/"), quote=True)


def composition_markup(root, folder, view):
    full = view["artifacts"]["files"]["full.png"]
    source = artifact_link(root, folder, full)
    label = "ILLUSTRATIVE SCALE · Not a measured installation plan" if view["scale"] == "illustrative" else "MEASURED SCALE · Based on the recorded measurement evidence"
    kind = "Template layout study — placeholder slots" if view["stage"] == "template" else "Whole artwork composition"
    return (f'<figure class="composition"><p class="review-label">{escape(label)}</p>'
            f'<a href="{source}" aria-label="Open full composition image"><img src="{source}" alt="{escape(kind)}"></a>'
            f'<figcaption>{escape(kind)}. Background is proportionally fitted without cropping. '
            'The wall projection is declared in output-canvas pixels; pixels do not establish physical scale.</figcaption></figure>')


def detail_markup(root, folder, view):
    template = view["content"]["template"] if view["stage"] == "template" else view["inputs"]["template_content"]["template"]
    assignments = {} if view["stage"] == "template" else {slot["slot_id"]: slot for slot in view["inputs"]["candidate"]["proposal"]["assignments"]}
    cards = []
    for index, slot in enumerate(template["layout"]["slots"], 1):
        source = artifact_link(root, folder, view["artifacts"]["files"][f"detail-{slot['slot_id']}.png"])
        caption = (f'<h3>Artwork {index}</h3><p>{slot["print"]["width_cm"]} × {slot["print"]["height_cm"]} cm print; '
                   f'{slot["outer_frame"]["width_cm"]} × {slot["outer_frame"]["height_cm"]} cm outer frame.</p>')
        if assignments:
            identity = assignments[slot["slot_id"]]["source_sha256"]
            role = view["inputs"]["source_roles"][identity]
            caption += paragraph("Product photo retained as supplied, including existing frames and shadows. Not a clean-master production render."
                                 if role == "product_photo" else "Selected candidate master; inspect the saved source/product approval and evidence.")
            caption += snapshot_link(root, folder, view["inputs"]["images"][identity])
        else:
            caption += '<p>Placeholder only. No artwork selected or approved.</p>'
        cards.append(f'<figure class="detail-card"><a href="{source}"><img src="{source}" alt="Complete frontal detail for artwork {index}"></a>'
                     f'<figcaption>{caption}<p>Frontal detail preserves complete content. The full composition above shows its perspective placement.</p></figcaption></figure>')
    return '<section aria-labelledby="details-title"><h2 id="details-title">Every piece, in detail</h2><div class="details-grid">' + ''.join(cards) + '</div></section>'


def wall_review_page(root, folder, view):
    template = view["content"]["template"] if view["stage"] == "template" else view["inputs"]["template_content"]["template"]
    title = template["name"] if view["stage"] == "template" else view["inputs"]["candidate"]["proposal"]["name"]
    issues = ''.join('<li dir="auto">' + escape(issue) + '</li>' for issue in view["issues"])
    notice = "Provisional preview — resolve the evidence and approval gaps below." if view["issues"] else "Ready for this stage’s exact-version owner decision. This is not full production readiness."
    body = ('<p class="eyebrow">FRAMZIA / WALL STUDIES</p><h1 dir="auto">' + escape(title) + '</h1>'
            + f'<p class="status">{escape(view["stage"].title())} decision: {escape(view["decision_status"])}</p>'
            + paragraph(notice) + composition_markup(root, folder, view)
            + '<section class="decision"><h2>What this review can establish</h2>'
            + paragraph("Template approval covers this exact background, declared layout, finish and projection. It does not approve artwork selections or product facts."
                        if view["stage"] == "template" else "Mockup approval covers this exact rendered selection and its current source, product, creative and template dependencies. Article and publication approvals remain separate.")
            + paragraph(template["layout"]["wall"]["evidence"])
            + ('<h3>Evidence and approval gaps</h3><ul>' + issues + '</ul>' if issues else '<p>No recorded prerequisite blockers for this stage.</p>')
            + '</section>' + detail_markup(root, folder, view)
            + json_details("Background origin, rights and evidence", template["background"])
            + json_details("Exact displayed version and feedback history", {"review_hash": view["review_hash"], "subject_version": view["subject_version"], "history": view["history"]})
            + json_details("Technical provenance and current dependencies", {field: content for field, content in view.items() if field not in ("history", "current_decision")}))
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta name="robots" content="noindex,nofollow"><title>{escape(title)} · Framzia wall review</title><style>{STYLE}{WALL_STYLE}</style></head>'
            '<body><a class="skip" href="#wall-review">Skip to wall review</a><main id="wall-review">' + body
            + '<footer>Local exact-version review. Code does not establish visual taste, measurement truth, usage rights or consent. '
            'Illustrative scale cannot support measured installation claims. Full V2 production readiness remains false.</footer></main></body></html>').encode("utf-8")
