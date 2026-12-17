"""Synthetic, real-file V2 editorial fixtures; never real approval evidence."""
from copy import deepcopy
import json
from pathlib import Path

import stage4_support


BATCH = stage4_support.BATCH
EVIDENCE = "SYNTHETIC ONLY Stage 5 QA; no real inspection, product fact, destination or owner consent."
REVIEWER = "SYNTHETIC ONLY Stage 5 QA"


class EditorialFixture(stage4_support.WallFixture):
    def prepare_editorial(self, count=6, prepare_drafts=True):
        self.prepare_template(count)
        self.submit_template()
        self.prepare_candidate()
        self.ready_master_candidate()
        self.render_result = self.render()
        self.wall_decide("mockups", self.wall_review("mockups"))
        self.write_json(self.root / "workflow_config.json", {
            "article_languages": ["ar", "en"], "target_market": "Egypt",
            "site_url": "https://framzia.com", "sales_mode": "individual_products",
            "brand_voice": EVIDENCE, "allow_artwork_reuse": True})
        self.article_folder = (self.v2_root / BATCH / "articles" /
                               self.candidates[0]["candidate_id"] / self.template["template_id"])
        if not prepare_drafts:
            return None
        self.brief_result = self.article_command("brief")
        for language in ("ar", "en"):
            self.write_article(language, count)
        return self.brief_result

    def article_arguments(self, operation, *arguments, language=None):
        request = ("articles", operation, BATCH, self.candidates[0]["candidate_id"],
                   self.template["template_id"], *arguments)
        return (*request, "--language", language) if language else request

    def article_command(self, operation, *arguments, language=None):
        return self.command(*self.article_arguments(operation, *arguments, language=language))

    def article_failure(self, operation, *arguments, language=None, expected=1):
        return self.cli(*self.article_arguments(operation, *arguments, language=language), expected=expected)

    def failed_audit(self, language):
        return json.loads(self.article_failure("audit", language=language))

    def draft(self, language, filename="article.md"):
        return self.article_folder / "drafts" / language / filename

    def write_article(self, language, count):
        arabic = language == "ar"
        title = f"اختبار تجريبي لتنسيق {count} لوحات في مصر" if arabic else f"Synthetic {count} artwork gallery wall in Egypt"
        slug = f"synthetic-stage5-{count}-{language}"
        metadata = {
            "language": language, "title": title, "seo_title": title,
            "meta_description": (f"اختبار فقط لتنسيق {count} لوحات تجريبية في غرفة معيشة مصرية، مع روابط منفردة وتوضيح أن المقاس الكلي تخيلي وغير صالح للتركيب."
                                 if arabic else f"SYNTHETIC ONLY: Explore {count} test artworks for an Egypt living room, individual product links and an illustrative layout without installation claims."),
            "slug": slug, "canonical_url": f"https://framzia.com/{language}/journal/{slug}",
            "og_image_url": f"https://framzia.com/media/{slug}.jpg",
            "image_alt": (f"اختبار فقط: {count} لوحات تجريبية بعلامة أرجوانية يسارا وخضراء يمينا على جدار تخيلي"
                          if arabic else f"SYNTHETIC ONLY: {count} asymmetric magenta-left lime-right artworks on an illustrative wall"),
            "intent": "اختبار لتنسيق لوحات في مصر" if arabic else "SYNTHETIC ONLY gallery wall styling in Egypt",
        }
        intro = ("هذه مقالة اختبار فقط وليست نصا تجاريا. العلامة الأرجوانية على يسار كل لوحة والخضراء على يمينها. هذا الترتيب تخيلي وليس قياسا للتركيب؛ راجع قياسات الغرفة الفعلية."
                 if arabic else "SYNTHETIC ONLY test article, not commercial copy. Each artwork has a magenta left edge and lime right edge. This layout is illustrative, not an installation measurement; check actual room measurements.")
        heading = "اللوحات التجريبية والروابط الفردية" if arabic else "Synthetic artworks and individual links"
        links = "\n".join(f"- [{'لوحة تجريبية' if arabic else 'SYNTHETIC ONLY artwork'} {index + 1}](https://framzia.com/product/synthetic-stage3-{index})"
                          for index in range(count))
        ending = ("وزع الاهتمام بين القطع مع ترك فراغ واضح حول المجموعة. هذه إرشادات أسلوبية تجريبية فقط؛ روابط المنتجات والحقائق والأدلة مصطنعة للاختبار."
                  if arabic else "Let the separate pieces support one composition with visible space around the group. This is a synthetic styling exercise; product destinations, facts and decision evidence are test data.")
        self.write_json(self.draft(language, "metadata.json"), metadata)
        self.draft(language).write_text(f"# {title}\n\n{EVIDENCE}\n\n{intro}\n\n## {heading}\n\n{links}\n\n## {'الفكرة الأسلوبية' if arabic else 'Styling rationale'}\n\n{ending}\n", encoding="utf-8")
        return metadata

    def submit_articles(self):
        return {language: self.article_command("submit", language=language) for language in ("ar", "en")}

    def article_decide(self, language, review=None, outcome="approve", evidence=EVIDENCE, expected=0):
        view = review or self.article_command("review", language=language)
        arguments = (outcome, "--expected-hash", view["review_hash"], "--reviewer", REVIEWER, "--evidence", evidence)
        if expected:
            return self.article_failure("decide", *arguments, language=language, expected=expected)
        return self.article_command("decide", *arguments, language=language)

    def approve_articles(self):
        self.submit_articles()
        return {language: self.article_decide(language) for language in ("ar", "en")}

    def edit_metadata(self, language, **changes):
        metadata = self.read_json(self.draft(language, "metadata.json"))
        metadata.update(deepcopy(changes))
        self.write_json(self.draft(language, "metadata.json"), metadata)
        return metadata

    def append_text(self, language, content="SYNTHETIC ONLY revised wording."):
        path = self.draft(language)
        path.write_text(path.read_text(encoding="utf-8") + "\n\n" + content + "\n", encoding="utf-8")

    def current_head(self, stream, language=None):
        folder = self.article_folder / stream
        if language:
            folder /= language
        return folder / "current.json"

    def artifact_path(self, result, *keys):
        """Resolve a reported path without encoding assumptions about its folder."""
        for key in keys:
            if result.get(key):
                path = Path(result[key])
                return path if path.is_absolute() else self.root / path
        raise AssertionError(f"Result omitted expected artifact path {keys}: {result}")
