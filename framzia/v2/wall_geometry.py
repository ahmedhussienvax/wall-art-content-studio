import math
import re

from ..storage import identifier
from .fact_validation import nullable_text
from .validation import envelope, nonempty_text, number_cm, object_fields, validate_layout


MAX_PIXELS = 4_000_000
MAX_INPUT_PIXELS = 24_000_000
MAX_INPUT_BYTES = 64 * 1024 * 1024


def bounded_number(number, label, minimum, maximum):
    number_cm(number, label)
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} must be between {minimum} and {maximum}.")
    return number


def output_shape(preset):
    object_fields(preset, ("width_px", "height_px", "detail_px"), "template output")
    for field, limit in (("width_px", 2400), ("height_px", 2400), ("detail_px", 1600)):
        if type(preset[field]) is not int:
            raise ValueError(f"output.{field} must be an integer.")
        bounded_number(preset[field], f"output.{field}", 256, limit)
    if preset["width_px"] * preset["height_px"] > MAX_PIXELS:
        raise ValueError("Output exceeds the four-million-pixel limit.")


def finish_shape(finish):
    object_fields(finish, ("frame_color", "mat_color", "shadow"), "template finish")
    for field in ("frame_color", "mat_color"):
        if not isinstance(finish[field], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", finish[field]):
            raise ValueError(f"finish.{field} must be a six-digit hexadecimal color.")
    shadow = object_fields(finish["shadow"], ("offset_x_px", "offset_y_px", "blur_px", "opacity"), "shadow")
    for field in ("offset_x_px", "offset_y_px", "blur_px"):
        bounded_number(shadow[field], f"shadow.{field}", 0, 32)
    bounded_number(shadow["opacity"], "shadow.opacity", 0, 0.6)


def projection_shape(projection, preset):
    object_fields(projection, ("kind", "quad"), "wall projection")
    if projection["kind"] not in ("front-facing", "perspective"):
        raise ValueError("Projection must be front-facing or perspective.")
    quad = projection["quad"]
    if not isinstance(quad, list) or len(quad) != 4:
        raise ValueError("Projection quad requires TL, TR, BR, BL points in that order.")
    for point in quad:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError("Every projection point must contain x and y.")
        for axis, limit in enumerate((preset["width_px"] - 1, preset["height_px"] - 1)):
            bounded_number(point[axis], "projection coordinate", 0, limit)
    quad_shape(quad, preset)
    if projection["kind"] == "front-facing" and not (
            quad[0][1] == quad[1][1] and quad[2][1] == quad[3][1]
            and quad[0][0] == quad[3][0] and quad[1][0] == quad[2][0]):
        raise ValueError("Front-facing projection requires an axis-aligned rectangle.")


def quad_shape(quad, preset):
    edges = [(quad[(index + 1) % 4][0] - point[0], quad[(index + 1) % 4][1] - point[1])
             for index, point in enumerate(quad)]
    crosses = [edge[0] * edges[(index + 1) % 4][1] - edge[1] * edges[(index + 1) % 4][0]
               for index, edge in enumerate(edges)]
    lengths = [math.hypot(*edge) for edge in edges]
    area = sum(quad[index][0] * quad[(index + 1) % 4][1] - quad[(index + 1) % 4][0] * quad[index][1]
               for index in range(4)) / 2
    if min(crosses) < 4 or min(lengths) < 16 or max(lengths) / min(lengths) > 8:
        raise ValueError("Projection must be a convex, clockwise, nondegenerate bounded quadrilateral.")
    if area < preset["width_px"] * preset["height_px"] * 0.01:
        raise ValueError("Projected wall is too small for reliable rendering.")
    tl, tr, br, bl = quad
    if not (tl[0] < tr[0] and bl[0] < br[0] and tl[1] < bl[1] and tr[1] < br[1]):
        raise ValueError("Projection points must use TL, TR, BR, BL order without mirroring.")


def plane_size(template):
    wall, preset = template["layout"]["wall"], template["output"]
    scale = min(preset["width_px"] / wall["width_cm"], preset["height_px"] / wall["height_cm"])
    return max(1, round(wall["width_cm"] * scale)), max(1, round(wall["height_cm"] * scale))


def template_shape(template):
    object_fields(template, ("schema_version", "kind", "template_id", "name", "layout", "background",
                             "projection", "finish", "output"), "wall template")
    envelope(template, "wall-template")
    identifier(template["template_id"])
    nonempty_text(template["name"], "template name")
    layout = template["layout"]
    if not isinstance(layout, dict) or not isinstance(layout.get("slots"), list) or not 6 <= len(layout["slots"]) <= 12:
        raise ValueError("Stage 4 templates require every declared count within 6–12 slots.")
    validate_layout(layout)
    for axis in ("width_cm", "height_cm"):
        bounded_number(layout["wall"][axis], f"wall.{axis}", 1, 10000)
    background = object_fields(template["background"], ("path", "origin", "rights", "evidence"), "template background")
    nonempty_text(background["path"], "background.path")
    for field in ("origin", "rights", "evidence"):
        nullable_text(background[field], f"background.{field}")
    output_shape(template["output"])
    finish_shape(template["finish"])
    projection_shape(template["projection"], template["output"])
    quad, wall = template["projection"]["quad"], layout["wall"]
    if template["projection"]["kind"] == "front-facing":
        expected = (quad[1][0] - quad[0][0]) * wall["height_cm"] / wall["width_cm"]
        if abs(expected - (quad[3][1] - quad[0][1])) > 1:
            raise ValueError("Front-facing projection must preserve the declared wall aspect ratio within one pixel.")
    width, height = plane_size(template)
    for slot in layout["slots"]:
        if (slot["print"]["width_cm"] / layout["wall"]["width_cm"] * width < 8
                or slot["print"]["height_cm"] / layout["wall"]["height_cm"] * height < 8):
            raise ValueError("Each print must occupy at least eight pixels per axis on the bounded wall plane.")


def output_resolution_warnings(template):
    warnings = []
    width, height = plane_size(template)
    wall = template["layout"]["wall"]
    px_per_cm_x = width / wall["width_cm"]
    px_per_cm_y = height / wall["height_cm"]
    for slot in template["layout"]["slots"]:
        pw = slot["print"]["width_cm"] * px_per_cm_x
        ph = slot["print"]["height_cm"] * px_per_cm_y
        if pw < 48 or ph < 48:
            warnings.append(
                f"Slot '{slot['slot_id']}' print aperture is relatively small on the rendered wall "
                f"({round(pw)}×{round(ph)} px); fine detail in smaller exports may be reduced."
            )
    return warnings


def validate_template_draft(draft):
    issues = []
    try:
        template_shape(draft)
    except Exception as error:
        issues.append(str(error))
        return {"valid": False, "issues": issues, "warnings": []}
    warnings = output_resolution_warnings(draft)
    return {"valid": True, "issues": [], "warnings": warnings}


def solve_linear(rows):
    rows = [list(row) for row in rows]
    for column in range(8):
        pivot = max(range(column, 8), key=lambda index: abs(rows[index][column]))
        if abs(rows[pivot][column]) < 1e-12:
            raise ValueError("Degenerate planar perspective transform.")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        divisor = rows[column][column]
        rows[column] = [entry / divisor for entry in rows[column]]
        for index in range(8):
            if index != column:
                factor = rows[index][column]
                rows[index] = [entry - factor * base for entry, base in zip(rows[index], rows[column])]
    return tuple(row[8] for row in rows)


def homography(source, destination):
    rows = []
    for (x, y), (u, v) in zip(source, destination):
        rows.extend(([x, y, 1, 0, 0, 0, -u * x, -u * y, u],
                     [0, 0, 0, x, y, 1, -v * x, -v * y, v]))
    return solve_linear(rows)


def project_point(coefficients, point):
    a, b, c, d, e, f, g, h = coefficients
    x, y = point
    denominator = g * x + h * y + 1
    if abs(denominator) < 1e-9:
        raise ValueError("Unbounded planar perspective point.")
    return ((a * x + b * y + c) / denominator, (d * x + e * y + f) / denominator)
