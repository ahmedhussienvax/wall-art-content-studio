# Framzia Owner Setup Worksheet (Sanitized Template)

Fill this template using the [owner setup handbook](../USER_HANDBOOK.md).
Replace bracketed prompts with your answers. Write **unavailable** for missing items.
Never enter passwords or API keys here.

Prepared by: [operator name]
Updated on: [YYYY-MM-DD]

## 1. Model Account and Allowance

| Item | Your Answer |
|---|---|
| Provider / Account to use | [provider name; no credentials] |
| Native runtime backend | [opencode / antigravity] |
| Exact model identifier | [OpenCode provider/model, or native Antigravity model ID] |
| Signed in locally | [yes / not yet] |
| Usage policy | [calls-only / reported-cost] |
| Maximum total calls for this workspace | [integer, e.g. 20] |
| Maximum calls per run | [integer, e.g. 5] |
| Maximum reported USD cost | [positive amount, or null for calls-only] |
| Batches the runtime may work on | [e.g. Batch_001] |
| Runtime permission | [explicit authorization text; execution remains disabled by default] |

## 2. Pilot Batches and Original Artwork

| Item | First Batch | Second Batch |
|---|---|---|
| Batch name | [Batch_001] | [Batch_002] |
| Product-photo folder | [path relative to root] | [path relative to root] |
| Clean-artwork folder | [path relative to root] | [path relative to root] |
| Catalogue / supplier document | [path or URL if available] | [path or URL if available] |

## 3. Product Facts and Measurements

Repeat this record for every selected artwork. Keep unsupported facts unavailable.

| Item | Your Answer |
|---|---|
| Batch and product-photo filename | [batch; exact filename] |
| Product ID and displayed name | [verified identity] |
| Actual HTTPS Framzia product destination | [verified URL, or unavailable] |
| Clean artwork-only original | [local path; no crop inferred from a framed photo] |
| Supported print sizes | [width × height in cm, preserving orientation] |
| Outer frame sizes for each print variant | [width × height in cm] |
| Mat widths | [left, right, top, bottom in cm] |
| Frame widths | [left, right, top, bottom in cm] |
| Optional material / finish facts | [verified facts, or unavailable] |
| Evidence and observation date | [source/reference and YYYY-MM-DD for identity, destination, sizes and physical measurements] |

## 4. Room Styles and Layouts

| Item | First Room Style | Second Room Style |
|---|---|---|
| Room use and styling intent | [room; intended visual relationship] | [room; intended visual relationship] |
| Local room/background image | [path; origin and usage rights] | [path; origin and usage rights] |
| Measured wall size | [width × height cm, or unavailable] | [width × height cm, or unavailable] |
| Preferred piece count | [6–12] | [6–12] |
| Layout / spacing preferences | [rows, hierarchy and minimum gap cm] | [rows, hierarchy and minimum gap cm] |
| Projection | [front-facing or perspective; measured references if available] | [front-facing or perspective; measured references if available] |
| Scale limitations | [illustrative unless exact supporting measurements are supplied] | [illustrative unless exact supporting measurements are supplied] |

## 5. Article and Image Destinations

Repeat for every selected arrangement. Both language destinations must be explicit and distinct.

| Item | Your Answer |
|---|---|
| Batch / candidate / template | [saved selection IDs, or ask the agent] |
| Arabic canonical URL | [actual intended HTTPS destination] |
| English canonical URL | [actual intended HTTPS destination] |
| Arabic social-image URL | [actual intended HTTPS media destination] |
| English social-image URL | [actual intended HTTPS media destination] |
| Editorial voice / room styling intent | [preferences; no invented product claims] |
| Reviewer / optional identified author | [actual names or unavailable] |

## 6. Backup and Restore Locations

| Item | Your Answer |
|---|---|
| Local snapshot destination | [new safe destination; preserve originals] |
| Separate backup storage | [operator-controlled location, or unavailable] |
| Restore-test destination | [new destination; never replace the current workspace] |
| Retained-artifact verification evidence | [dated verification/reference, or not yet performed] |
| Post-restore image probe | [not yet performed, or fresh exact-configuration probe reference] |

## 7. Reviewer and Pilot Scope

| Item | Your Answer |
|---|---|
| Actual owner/reviewer | [name] |
| Two distinct intended pilot batch selections | [batch/candidate/template IDs, or ask the agent] |
| Allowed model / finite usage policy | [explicit exact authorization and limits] |
| Remaining unavailable inputs | [list] |
| Exact-version review decisions | [record later, only after inspecting each displayed version] |

Completing this worksheet supplies inputs. It does not approve an artwork set,
template, mockup, Arabic/English edition, publication or real pilot acceptance.
