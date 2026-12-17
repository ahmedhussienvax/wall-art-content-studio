"""Real-file synthetic fixtures shared by Stage 4 tests and visual verification."""
from copy import deepcopy
import hashlib

from PIL import Image, ImageDraw

import test_v2_stage3 as stage3


BATCH = stage3.BATCH
EVIDENCE = "SYNTHETIC ONLY Stage 4 fixture; no actual inspection, product facts or owner consent."
REVIEWER = "SYNTHETIC ONLY Stage 4 QA"


class WallFixture(stage3.V2Stage3Tests):
    # This helper module is not discovered as a test module. Reuse public-CLI
    # fixture methods without importing its TestCase into the Stage 4 test module.
    def add_photo(self, index):
        width, height = ((180, 240), (240, 180), (180, 240), (240, 240))[index % 4]
        image = Image.new("RGBA", (width, height), ((index * 23) % 180 + 20, 65, 145, 255))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 19, height - 1), fill="magenta")
        draw.rectangle((width - 20, 0, width - 1, height - 1), fill="lime")
        draw.rectangle((25, 0, width - 26, 14), fill="cyan")
        draw.rectangle((25, height - 15, width - 26, height - 1), fill="yellow")
        draw.ellipse((width // 3, height // 3, width // 2, height // 2), fill="white")
        if index == 3:
            draw.rectangle((width // 3, height // 3, width * 2 // 3, height * 2 // 3), fill=(0, 0, 0, 0))
        name = f"stage4-marker-{index}.jpg" if index == 2 else f"stage4-marker-{index}.png"
        path = self.batch / name
        if index == 2:
            exif = Image.Exif()
            exif[274] = 6
            image.convert("RGB").transpose(Image.Transpose.ROTATE_90).save(path, quality=98, subsampling=0, exif=exif)
        else:
            image.save(path)
        self.photo_names.append(name)
        self.identities.append(hashlib.sha256(path.read_bytes()).hexdigest())

    def prepare_template(self, count=6):
        prepared = self.command("templates", "prepare", BATCH, "--count", count)
        path = self.root / prepared["draft_path"]
        template = self.read_json(path)
        template["name"] = f"SYNTHETIC ONLY Stage 4 wall for {count} markers"
        template["output"] = {"width_px": 720, "height_px": 520, "detail_px": 320}
        template["projection"] = {"kind": "front-facing", "quad": [[60, 40], [660, 40], [660, 480], [60, 480]]}
        template["finish"] = {"frame_color": "#242b25", "mat_color": "#f5f1e8",
                              "shadow": {"offset_x_px": 3, "offset_y_px": 4, "blur_px": 2, "opacity": 0.2}}
        template["background"].update({"origin": EVIDENCE, "rights": "SYNTHETIC ONLY generated test background", "evidence": EVIDENCE})
        layout = template["layout"]
        layout["wall"] = {"width_cm": 300, "height_cm": 220, "scale": "illustrative", "evidence": EVIDENCE}
        for index, slot in enumerate(layout["slots"]):
            width, height = ((30, 40), (40, 30), (24, 24))[index % 3]
            slot.update({"x_cm": 15 + index % 4 * 68, "y_cm": 15 + index // 4 * 65,
                         "print": {"width_cm": width, "height_cm": height},
                         "outer_frame": {"width_cm": width + 8, "height_cm": height + 8},
                         "mat_cm": dict.fromkeys(("left", "right", "top", "bottom"), 2),
                         "frame_cm": dict.fromkeys(("left", "right", "top", "bottom"), 2)})
        self.template_path, self.template = path, template
        return template

    def submit_template(self):
        self.write_json(self.template_path, self.template)
        return self.command("templates", "submit", BATCH, self.template_path.relative_to(self.root))

    def prepare_candidate(self):
        count = len(self.template["layout"]["slots"])
        candidate = self.make_candidate(f"stage4-{count}", list(range(count)))
        candidate["proposal"]["layout"] = deepcopy(self.template["layout"])
        for assignment, slot in zip(candidate["proposal"]["assignments"], self.template["layout"]["slots"]):
            assignment["slot_id"] = slot["slot_id"]
        for product in candidate["proposal"]["products"].values():
            product["supported_print_sizes_cm"] = [{"width_cm": width, "height_cm": height} for width, height in ((30, 40), (40, 30), (24, 24))]
        self.candidates = [candidate]
        self.submit_candidates()
        return candidate

    def render(self):
        return self.command("mockups", "render", BATCH, self.candidates[0]["candidate_id"], self.template["template_id"])

    def wall_review(self, stage):
        arguments = (self.template["template_id"],) if stage == "templates" else (self.candidates[0]["candidate_id"], self.template["template_id"])
        return self.command(stage, "review", BATCH, *arguments)

    def wall_decide(self, stage, view, decision="approve", evidence=EVIDENCE, expected=0):
        identifiers = (self.template["template_id"],) if stage == "templates" else (self.candidates[0]["candidate_id"], self.template["template_id"])
        arguments = (stage, "decide", BATCH, *identifiers, decision, "--expected-hash", view["review_hash"],
                     "--reviewer", REVIEWER, "--evidence", evidence)
        return self.command(*arguments) if expected == 0 else self.cli(*arguments, expected=expected)

    def ready_master_candidate(self):
        count = len(self.template["layout"]["slots"])
        masters = self.root / "masters"
        masters.mkdir(exist_ok=True)
        selected = []
        for index in range(count):
            # Distinct bytes represent a separate synthetic master, never a crop
            # or inferred clean substitute for an actual product photograph.
            image = Image.new("RGB", (180, 240), (30 + index * 15, 110, 90))
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, 0, 19, 239), fill="magenta")
            draw.rectangle((160, 0, 179, 239), fill="lime")
            image.save(masters / self.photo_names[index], format="PNG")
            selected.append(hashlib.sha256((masters / self.photo_names[index]).read_bytes()).hexdigest())
        self.command("sources", BATCH, "--masters", masters.name)
        facts = self.command("facts", "prepare", BATCH)
        path = self.root / facts["draft_path"]
        draft = self.read_json(path)
        for index, identity in enumerate(self.identities[:count]):
            row = next(row for row in draft["products"] if row["source_sha256"] == identity)
            slot = self.template["layout"]["slots"][index]
            row["supported_print_sizes_cm"] = [deepcopy(slot["print"])]
            row["physical_variants"] = [{key: deepcopy(slot[key]) for key in ("print", "outer_frame", "mat_cm", "frame_cm")}]
            row["evidence"] = {group: {"text": EVIDENCE, "observed_at": "2026-09-30"}
                               for group in ("identity", "destination", "print_sizes", "physical")}
        self.write_json(path, draft)
        self.command("facts", "submit", BATCH, path.relative_to(self.root))
        for identity in self.identities[:count]:
            for stage in ("source", "product"):
                review = self.command("review", BATCH, stage, identity)
                self.command("decide", BATCH, stage, identity, "approve", "--expected-hash", review["review_hash"],
                             "--reviewer", REVIEWER, "--evidence", EVIDENCE)
        prepared = self.command("observations", "prepare", BATCH, "--identities", *selected)
        path = self.root / prepared["draft_path"]
        observation_draft = self.read_json(path)
        for row in observation_draft["observations"]:
            row.update({"inspector": REVIEWER, "method": "direct_image_view", "inspected_at": "2026-09-30", "evidence": EVIDENCE,
                        "visual_description": EVIDENCE + " Asymmetric magenta left and lime right markers.",
                        "interpretation": EVIDENCE, "disposition": "include", "uncertainties": [], "exclusion_reason": None})
        self.write_json(path, observation_draft)
        self.command("observations", "submit", BATCH, path.relative_to(self.root))
        candidate = self.candidates[0]
        proposal = candidate["proposal"]
        for index, assignment in enumerate(proposal["assignments"]):
            old, identity = assignment["source_sha256"], selected[index]
            assignment["source_sha256"] = identity
            proposal["sources"][identity] = {"sha256": identity, "source_kind": "artwork_master", "review_status": "unreviewed"}
            proposal["observations"][identity] = EVIDENCE
            candidate["curation"]["roles"][identity] = candidate["curation"]["roles"].pop(old)
        self.submit_candidates()
        self.approve_candidate()
        self.wall_decide("templates", self.wall_review("templates"))
        return selected
