# Framzia SEO strategy and operating contract

Framzia articles begin with an approved artwork set, its visible design relationships, verified products and useful room-styling advice. Arabic and English editions both address Egypt. CharmAdvisor supplied technical SEO ideas only; its question-keyword discovery, keyword bank and medical workflow are not part of this engine.

The engine prepares reviewable local articles and exports. A local check does not establish that a CMS has installed the tags, that Google has indexed a page, or that a page passes field Core Web Vitals.

[Stage 7 snapshots and handoffs](docs/v2/STAGE7_USAGE.md) preserve the exact bilingual drafts, approvals and local export bytes during recovery. Restoring a package does not publish it, verify live destinations or grant new consent. Recheck selected dependencies through the existing readiness and language-review commands before continuing editorial work.

## The 18 requested rules

| Rule | Engine behavior | Live-site responsibility |
| --- | --- | --- |
| Canonical tags | Required explicit HTTPS destination, matching slug; emitted in each HTML head | Verify the real route and any SEO-plugin output; each edition needs its own destination |
| Meta descriptions | Required per edition, emitted and checked; length is an advisory warning | Check actual head markup and avoid duplicate plugin tags |
| Meta titles | Required per edition and emitted as one title element | Review displayed search snippets; Google may rewrite them |
| One H1 | Exactly one article H1, matching the article title | Prevent the CMS template from adding a second H1 |
| Heading hierarchy | Reject skipped levels; article sections follow the H1 | Audit the full deployed page including theme headings |
| Image alt text | Require a descriptive localized description of the approved set image | Preserve it on media upload and in rendered markup |
| Schema markup | Emit BlogPosting JSON-LD using article facts and the supplied image destination | Inspect actual output; do not add invented ratings, offers, authors or product claims |
| Internal links | Require actual links to all selected products; validate declared internal references | Verify destinations and choose relevant existing styling/category pages |
| Broken links | Explicit bounded HTTP checks report healthy, redirected, broken or unknown | Repair confirmed 404/410 destinations; review redirects; timeouts/403/429 remain uncertain |
| Compress images | Export responsive WebP derivatives and a letterboxed JPEG social image; retain the original | Upload the derivatives, preserve their dimensions/srcset and serve with appropriate caching |
| Core Web Vitals | Explicit image dimensions, responsive sizes, prioritized hero and lightweight HTML; interpret actual saved PSI data | Measure LCP, INP and CLS on the deployed site; diagnose theme, scripts, caching and hosting from measurements |
| Mobile responsiveness | Responsive article CSS, RTL Arabic/LTR English, intrinsic image sizing | Browser-test the production theme and checkout separately |
| HTTPS | Require HTTPS metadata/assets; audit public transport/redirect behavior | Configure valid TLS and consistent permanent HTTP-to-HTTPS redirects at the host/CDN |
| Clean URL slugs | Suggest and validate readable Unicode slugs | Preserve existing destinations; use an explicit redirect migration for changed published URLs |
| og:image | Required public HTTPS URL; emit Open Graph/Twitter tags; generate a 1200 x 630 image | Upload the matching generated image and confirm the supplied URL actually serves it |
| Search Console | Audit outputs distinguish this account-level requirement from local checks | Verify domain ownership, submit the real sitemap and inspect published URLs |
| Backlink strategy | Set-based resource and prospect plan below | Owner-authorized editorial outreach and measurement |
| Remove noindex | Protected previews retain noindex; approved public export HTML is indexable; audit meta and HTTP headers | Remove accidental blocking only from approved public pages; preserve maintenance, private and draft protection |

## Article inputs

For legacy sets, `brief` creates `articles/ar/` and `articles/en/` in the current set version after mockup approval. Each contains `article-brief.json` and an initially incomplete `metadata.json`; the agent writes `article.md`.

For selected V2 candidates and templates, use [Stage 5](docs/v2/STAGE5_USAGE.md): `v2 articles brief BATCH CANDIDATE TEMPLATE` binds the exact V2 render, product facts, source/creative/template authority and scale limitations. Its drafts are under `work/v2/BATCH/articles/CANDIDATE/TEMPLATE/drafts/ar/` and `en/`. Preparatory briefs may report missing approvals; current upstream authority is required for article approval and export. Repeat preparation preserves article/metadata drafts, and changed shared inputs require explicit `--refresh`.

Required metadata fields are `language`, `title`, `seo_title`, `meta_description`, `slug`, `canonical_url`, `og_image_url`, `image_alt` and `intent`. `intent` describes the set's visual style, room use or styling purpose. It does not have to be a question. Optional `internal_links` entries use `url` and `anchor`. Add `author` only for an actual identified author.

[Stage 6 automation](docs/v2/STAGE6_USAGE.md) can queue selected language drafts through a configured OpenCode runtime after current upstream approval and real canonical/social-image destinations are available. Runtime output is validated and submitted for separate language review. The local review app preserves exact-version decisions and loaded preview requirements; it does not approve content, invent destinations or publish to a CMS automatically.

Fill canonical and social-image destinations from the website's intended routes and media mapping. Templates leave these blank to avoid inventing URLs. Before hosting, they are declared destinations, not proof of reachability. Do not copy a fixture URL into real metadata.

Use one `#` heading, followed by `##` and, where appropriate, `###`. Supported content is headings, paragraphs, lists and inline links. Use the engine's approved mockup image; additional unregistered inline images are not supported. Match the H1 to `metadata.title`. Describe actual visual relationships and the verified selected dimensions without inventing materials, prices, stock, delivery promises or bundle availability.

Record the shared editorial concept, language, batch, set, working title and draft path in `work/TOPICS.md`. Check existing articles before repeating a style angle. Arabic/English counterparts deliberately share their concept; distinct sets should offer distinct useful advice.

## Commands

Run from the Framzia project directory. The commands below operate on legacy sets; replace `BATCH` and `SET` with the identifiers in workflow status. For V2, the [Stage 5 guide](docs/v2/STAGE5_USAGE.md) gives `v2 articles` commands with batch, candidate, template and separate language arguments. V2 adds immutable language submission before review and explicit approve/reject/request-changes decisions.

```powershell
python workflow.py brief BATCH SET
python workflow.py seo set BATCH SET
python workflow.py preview BATCH SET --language ar
python workflow.py preview BATCH SET --language en
python workflow.py review BATCH SET article --language ar
```

The review command returns the exact `content_hash` and the source files to inspect. Show the resulting preview and metadata to the owner. Only after their explicit approval of that edition, record the actual evidence:

```powershell
python workflow.py approve BATCH SET article --language ar --expected-hash HASH_FROM_REVIEW --reviewer User --evidence "Actual approval text or review reference"
```

Repeat review and approval for English. `set` and `mockup` approvals also require `--expected-hash`, obtained from `review BATCH SET set` or `review BATCH SET mockup`. An approval of one edition never implies approval of the other.

```powershell
python workflow.py export BATCH SET
python workflow.py links check https://framzia.com/actual-product-url
python workflow.py seo page https://framzia.com/actual-article-url
python workflow.py seo extract https://framzia.com/actual-article-url
python workflow.py seo slug "Warm neutral gallery wall"
python workflow.py site audit https://framzia.com
python workflow.py site vitals path/to/actual-pagespeed-response.json
python workflow.py image optimize source.png derivative.webp --width 1600
```

The URL examples name placeholders deliberately; use real verified URLs. Network helpers are explicit read-only commands and do not run automatically while recording article approval. `links check` uses HEAD requests; servers refusing HEAD remain unknown. A link check cannot determine whether a successful page represents the correct product: inspect the destination as well, especially while maintenance mode is active.

Reports separate pass/fail findings from warnings and deferred checks. A failed article audit blocks its approval/export. Missing metadata, unsafe links, missing product references and invalid headings must be fixed in editable drafts, followed by a new review. No command records approval on behalf of the user or publishes to WordPress.

## Export and approval dependencies

An English wording edit invalidates English approval; an Arabic wording edit invalidates Arabic approval. Shared set, mockup, configuration and relevant output-code changes invalidate affected article approvals. Canonical changes can affect both editions because alternate-language links are shared. Previous decision records remain historical.

Exports require current set, mockup and both article approvals. The output folder is keyed by the article fingerprints and contains separate language HTML/metadata, image derivatives and a manifest. An altered existing export is rejected. Do not upload a preview: previews intentionally carry `noindex,nofollow`. The public export is a local delivery artifact; the engine does not upload it.

V2 export additionally checks selected source/product, creative, template and mockup authority, the submitted edition and current editable draft, exact review presentation and committed decision history. It copies the reviewed full/detail media and derivatives into `ar/` and `en/` packages and records the intended social-image URL/file mapping in `media.json`. Scale notices remain in both review and public HTML. A shared-input refresh requires both affected editions to be submitted and reviewed again; ordinary language wording/metadata edits remain independent. Either canonical destination materially affects both editions' alternate-language links.

The legacy approval hash format includes the review board and rendering dependencies. Legacy records remain on disk and may require fresh review. Legacy single-language behavior remains available when `article_languages` is absent, but does not qualify as a bilingual SEO export. V2 requires Arabic and English for Egypt and currently supports individual product links.

## Website launch and Search Console

The public homepage retrieved on 2026-09-26 returned HTTP 200 from a WordPress CMP Coming Soon Maintenance page. It had `noindex,nofollow`, an empty Open Graph description and a maintenance-theme social image. A follow-up on 2026-09-27 confirmed a 301 HTTP-to-HTTPS redirect, maintenance HTML at robots.txt, and a valid sitemap index at `https://framzia.com/sitemap_index.xml` with six sitemap references. This is evidence of maintenance mode, not a diagnosis of the future storefront. A fresh audit should be taken at launch.

1. Confirm the final domain, preferred www/non-www host, article routes and Arabic/English routes in WordPress. Install the reviewed content in a draft/staging workflow using the actual CMS fields; resolve duplicate SEO-plugin output.
2. Finish the storefront and obtain its launch approval. Then disable maintenance protection for public pages, check WordPress's search visibility setting, page-level robots settings, `robots.txt` and `X-Robots-Tag`. Keep private/draft protection.
3. In the owner's Google Search Console account, add the `framzia.com` Domain property. Copy Google's actual verification TXT value into the domain's DNS, wait for propagation, and use Verify in that account. No value is supplied or invented by this engine.
4. Confirm that the generated public sitemap contains only canonical, indexable URLs that respond successfully. Submit its actual URL in Search Console; do not submit a guessed sitemap path.
5. Use URL Inspection for representative Arabic/English articles and products. Compare user-declared and Google-selected canonicals after indexing. Record dates and unresolved states; a successful live test is not proof of indexing.
6. Measure representative mobile pages. Interpret field LCP/INP/CLS separately from Lighthouse lab results and origin-level data. Missing field data means unavailable. Check image transfer sizes, layout shifts, third-party scripts, caching and server response before changing the production theme or host.

Live account verification, CMS changes and domain/CDN configuration need access to those systems. This repository contains the local engine, not the deployed WordPress theme or server configuration.

## Backlink plan for artwork sets

Prepare resources that another site would have a useful reason to cite:

- A measured gallery-wall spacing and sizing guide, with original diagrams and verified Framzia print sizes.
- Room styling examples showing approved arrangements, original photography or approved mockups, and clear explanation of color and composition. Legacy arrangements and V2 6–12-piece layouts each need their own current approvals and honest scale labels.
- Arabic and English small-room styling references for homes in Egypt, with useful visual examples and honest scale labels.
- Designer case studies created with participant permission and attribution, using real completed work.

Build a reviewed prospect list of relevant interior designers, architects, home-decor editors, Egyptian lifestyle publications and complementary furniture/lighting businesses. Record the actual URL, relevant resource, editorial fit, proposed contribution, contact source and status. Verify each prospect before outreach; no fictional partners or purchased-link promises.

Prioritize a few strong resources and contextual editorial placements. Offer useful original visuals or documented styling expertise. Request accurate attribution where someone legitimately reuses the work. Avoid mass messages, reciprocal-link quotas and keyword-heavy anchor demands. Paid placements must use appropriate sponsorship disclosure/link treatment.

Outreach requires a separate instruction. Track earned referring pages, referral visits, relevant inquiries and article/product engagement from available analytics; no ranking or traffic uplift is guaranteed.

## Reference guidance

- https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls
- https://developers.google.com/search/docs/appearance/title-link
- https://developers.google.com/search/docs/appearance/snippet
- https://developers.google.com/search/docs/appearance/google-images
- https://developers.google.com/search/docs/appearance/structured-data/article
- https://developers.google.com/search/docs/appearance/core-web-vitals
- https://developers.google.com/search/docs/crawling-indexing/block-indexing
- https://support.google.com/webmasters/answer/9008080
