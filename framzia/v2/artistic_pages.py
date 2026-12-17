import base64
from html import escape
import json
import posixpath

from .sources import thumbnail
from .store import output_path, relative_path, verified_snapshot


STYLE = """
:root{--paper:#f5f2eb;--ink:#272e28;--muted:#626b60;--line:#d6d5c8;--accent:#355b4d}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font-family:'Trebuchet MS',sans-serif;line-height:1.6}
main{max-width:1320px;margin:auto;padding:clamp(16px,4vw,54px)}h1,h2,h3{font-family:Georgia,serif;line-height:1.16;font-weight:normal}
h1{font-size:clamp(2.2rem,5vw,4.3rem);max-width:20ch;margin:.25em 0}h2{font-size:2rem}h3{font-size:1.35rem}
h1,h2,h3,p,li,code,summary{overflow-wrap:anywhere}.eyebrow{text-transform:uppercase;letter-spacing:.17em;font-size:.72rem;color:var(--accent)}
.status{display:inline-block;border:1px solid var(--line);padding:.2em .65em;border-radius:2px}
.candidate{border-top:2px solid var(--accent);padding-top:1.2rem;margin:2.5rem 0}.wall{position:relative;background:#e9e5da;border:1px solid #d3ccbd;margin:1.5rem 0;width:100%}
.art-slot{position:absolute;margin:0;padding:2px}.art-slot img{display:block;object-fit:contain;width:100%;height:100%}
.notice{padding:.8rem 1rem;border-left:3px solid #8c603b;background:#eee7da;font-size:.9rem}.explanation{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:1.5rem}
.artworks{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(250px,100%),1fr));gap:1.5rem}.artwork{min-width:0;border-top:1px solid var(--line);padding:1rem 0}
.artwork img{width:100%;height:auto;display:block;background:#eeeae2}.artwork h3{margin:.8rem 0}.artwork p{margin:.5rem 0}.artwork .number{color:var(--accent);font-size:.75rem;letter-spacing:.08em}
details{border-top:1px solid var(--line);padding:1rem 0;margin:1.2rem 0}summary{cursor:pointer;font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.8rem;line-height:1.5}
a{color:#244e40;text-underline-offset:.2em}a:focus-visible,summary:focus-visible{outline:3px solid #ae702e;outline-offset:4px}.skip{position:absolute;left:1rem;top:-8rem;background:white;padding:.5rem}.skip:focus{top:1rem}
.alternatives{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(510px,100%),1fr));gap:2rem}.alternatives .candidate{min-width:0}.alternatives h2{font-size:1.6rem}
footer{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--line);color:var(--muted);font-size:.85rem}
@media(max-width:480px){.explanation{gap:.5rem}.artwork{padding:.75rem 0}h2{font-size:1.6rem}}
"""


def image_markup(root, reference, label):
    encoded = base64.b64encode(thumbnail(verified_snapshot(root, reference))).decode("ascii")
    return f'<img src="data:image/jpeg;base64,{encoded}" width="400" height="400" alt="{escape(label, quote=True)}">'


def snapshot_link(root, folder, reference):
    relative = posixpath.relpath(reference["snapshot"], relative_path(root, output_path(root, folder)))
    return f'<a href="{escape(relative, quote=True)}" download>Open original snapshot</a>'


def arrangement(root, view):
    proposal = view["candidate"]["proposal"]
    wall = proposal["layout"]["wall"]
    assignments = {assignment["slot_id"]: assignment for assignment in proposal["assignments"]}
    pieces = []
    for slot in proposal["layout"]["slots"]:
        identity = assignments[slot["slot_id"]]["source_sha256"]
        placement = (f'left:{slot["x_cm"] / wall["width_cm"] * 100:.8f}%;top:{slot["y_cm"] / wall["height_cm"] * 100:.8f}%;'
                     f'width:{slot["outer_frame"]["width_cm"] / wall["width_cm"] * 100:.8f}%;height:{slot["outer_frame"]["height_cm"] / wall["height_cm"] * 100:.8f}%')
        pieces.append(f'<figure class="art-slot" style="{placement}">{image_markup(root, view["images"][identity], "Complete artwork in " + slot["slot_id"])}</figure>')
    return (f'<div class="wall" role="group" aria-label="Whole candidate arrangement" style="aspect-ratio:{wall["width_cm"]}/{wall["height_cm"]}">'
            + "".join(pieces) + '</div><p class="notice">Arrangement study with complete source images. '
            'This comparison is not a measured room mockup, production template or proof of clean artwork masters.</p>')


def paragraph(content):
    return '<p dir="auto">' + escape(content or "Not yet supplied") + '</p>'


def explanation(view):
    curation = view["candidate"]["curation"]
    labels = {"idea": "Artistic idea", "room_relationship": "Why this room", "hierarchy": "Hierarchy and eye movement",
              "coherence": "What holds it together", "tension": "Intentional tension", "distinctiveness": "What makes it distinct"}
    return '<div class="explanation">' + "".join(f'<section><h3>{label}</h3>{paragraph(curation[field])}</section>'
                                                for field, label in labels.items()) + '</div>'


def artwork_details(root, folder, view):
    cards = []
    for index, assignment in enumerate(view["candidate"]["proposal"]["assignments"], 1):
        identity = assignment["source_sha256"]
        role = view["candidate"]["curation"]["roles"][identity]
        observation = view["observations"][identity]
        inspection = observation["observation"]
        cards.append('<article class="artwork">' + image_markup(root, view["images"][identity], f'Complete source artwork {index}')
                     + f'<p class="number">ARTWORK {index} · {escape(observation["source_role"].replace("_", " "))}</p>'
                     + '<h3>Its role in the composition</h3>' + paragraph(role["role"])
                     + '<h3>The replacement challenge</h3>' + paragraph(role["replacement_challenge"])
                     + f'<p>Inspection: <strong>{escape(observation["observation_status"])}</strong></p>'
                     + paragraph(inspection["visual_description"] if inspection else "No recorded direct-image inspection.")
                     + paragraph("; ".join(inspection["uncertainties"]) if inspection and inspection["uncertainties"] else "No uncertainty notes supplied.")
                     + snapshot_link(root, folder, view["images"][identity]) + '</article>')
    return '<div class="artworks">' + "".join(cards) + '</div>'


def json_details(label, document):
    return f'<details><summary>{escape(label)}</summary><pre dir="auto">{escape(json.dumps(document, ensure_ascii=False, indent=2))}</pre></details>'


def candidate_card(root, folder, view):
    candidate = view["candidate"]
    issues = ''.join('<li dir="auto">' + escape(issue) + '</li>' for issue in view["issues"])
    return (f'<article class="candidate"><p class="eyebrow">{escape(candidate["candidate_id"])}</p>'
            f'<h2 dir="auto">{escape(candidate["proposal"]["name"])}</h2>'
            f'<p class="status">Creative decision: {escape(view["decision_status"])}</p>'
            + paragraph(candidate["proposal"]["rationale"]) + arrangement(root, view) + explanation(view)
            + '<h3>Inspection and review gaps</h3>'
            + (f'<ul>{issues}</ul>' if issues else '<p>Recorded inspections and reasoning are present. Only explicit exact-version decisions authorize artistic approval.</p>')
            + artwork_details(root, folder, view)
            + json_details("Provisional source and product facts — separate approval required", view["source_product"])
            + json_details("Current feedback and decision history", view["history"])
            + json_details("Exact review token, image identities and provenance", {
                "review_hash": view["review_hash"], "candidate_version": view["candidate_version"],
                "content_fingerprint": view["content_fingerprint"], "observation_versions": view["observation_versions"],
                "images": view["images"], "origin": view["origin"]}) + '</article>')


def page_document(title, introduction, body):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta name="robots" content="noindex,nofollow"><title>{escape(title)} · Framzia</title><style>{STYLE}</style></head>'
            '<body><a class="skip" href="#artistic-review">Skip to artwork comparison</a><main id="artistic-review">'
            '<p class="eyebrow">FRAMZIA / ARTISTIC STUDIES</p>' + f'<h1>{escape(title)}</h1>'
            + paragraph(introduction) + body
            + '<footer>Local owner review. Inspection records describe the inspector’s stated evidence; code cannot prove taste, '
            'inspection, product truth or consent. Creative approval does not approve sources, products, mockups, articles or publication.</footer>'
            '</main></body></html>').encode("utf-8")


def review_page(root, folder, view):
    return page_document("An artwork conversation", "Review the whole composition, then the contribution of each exact artwork.",
                         candidate_card(root, folder, view))


def comparison_page(root, folder, manifest, views):
    body = '<div class="alternatives">' + ''.join(candidate_card(root, folder, view) for view in views) + '</div>'
    return page_document(manifest["title"], manifest["reason"], body)
