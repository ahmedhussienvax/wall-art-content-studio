import io

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageOps, UnidentifiedImageError

from .wall_geometry import MAX_INPUT_BYTES, MAX_INPUT_PIXELS, homography, plane_size, project_point


RENDERER_VERSION = "framzia-wall-v1"


def decode_raster(content):
    if len(content) > MAX_INPUT_BYTES:
        raise ValueError("Raster input exceeds the 64 MiB limit.")
    try:
        with Image.open(io.BytesIO(content)) as opened:
            if opened.width * opened.height > MAX_INPUT_PIXELS or max(opened.size) > 12000:
                raise ValueError("Raster input exceeds 24 million pixels or 12000 pixels per side.")
            if getattr(opened, "n_frames", 1) != 1:
                raise ValueError("Room and artwork inputs must be single-frame raster images.")
            opened.load()
            oriented = ImageOps.exif_transpose(opened).convert("RGBA")
            canvas = Image.new("RGBA", oriented.size, "white")
            canvas.alpha_composite(oriented)
            return canvas.convert("RGB")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError(f"Cannot decode bounded local raster: {error}") from error


def png_bytes(image):
    encoded = io.BytesIO()
    image.save(encoded, format="PNG", optimize=False, compress_level=6)
    return encoded.getvalue()


def slot_boxes(slot, size):
    scale_x = size[0] / slot["outer_frame"]["width_cm"]
    scale_y = size[1] / slot["outer_frame"]["height_cm"]
    frame, mat = slot["frame_cm"], slot["mat_cm"]
    mat_box = (round(frame["left"] * scale_x), round(frame["top"] * scale_y),
               size[0] - round(frame["right"] * scale_x), size[1] - round(frame["bottom"] * scale_y))
    print_box = (round((frame["left"] + mat["left"]) * scale_x), round((frame["top"] + mat["top"]) * scale_y),
                 size[0] - round((frame["right"] + mat["right"]) * scale_x),
                 size[1] - round((frame["bottom"] + mat["bottom"]) * scale_y))
    return mat_box, print_box


def framed_artwork(template, slot, artwork):
    outer, detail = slot["outer_frame"], template["output"]["detail_px"]
    factor = detail / max(outer.values())
    size = (max(1, round(outer["width_cm"] * factor)), max(1, round(outer["height_cm"] * factor)))
    finish = template["finish"]
    framed = Image.new("RGB", size, finish["frame_color"])
    mat_box, print_box = slot_boxes(slot, size)
    framed.paste(ImageColor.getrgb(finish["mat_color"]), mat_box)
    framed.paste((255, 255, 255), print_box)
    width, height = print_box[2] - print_box[0], print_box[3] - print_box[1]
    if min(width, height) < 1:
        raise ValueError("Template detail resolution cannot represent this print aperture.")
    fitted = ImageOps.contain(artwork, (width, height), Image.Resampling.LANCZOS)
    framed.paste(fitted, (print_box[0] + (width - fitted.width) // 2, print_box[1] + (height - fitted.height) // 2))
    return framed


def slot_placeholder(slot):
    image = Image.new("RGB", (480, 480), "#e8e3d5")
    draw = ImageDraw.Draw(image)
    draw.line((40, 40, 440, 440), fill="#b3b8a6", width=2)
    draw.line((440, 40, 40, 440), fill="#b3b8a6", width=2)
    draw.rectangle((24, 212, 456, 274), fill="#e8e3d5")
    draw.text((36, 224), f"SLOT {slot['slot_id']}", fill="#355b4d", font_size=20)
    draw.text((36, 251), f"{slot['print']['width_cm']} x {slot['print']['height_cm']} cm", fill="#355b4d", font_size=14)
    return image


def wall_plane(template, artworks):
    size = plane_size(template)
    plane = Image.new("RGBA", size)
    wall = template["layout"]["wall"]
    details, placements = {}, {}
    for slot in template["layout"]["slots"]:
        source = decode_raster(artworks[slot["slot_id"]]) if (artworks and slot["slot_id"] in artworks) else slot_placeholder(slot)
        framed = framed_artwork(template, slot, source)
        x = round(slot["x_cm"] / wall["width_cm"] * size[0])
        y = round(slot["y_cm"] / wall["height_cm"] * size[1])
        right = round((slot["x_cm"] + slot["outer_frame"]["width_cm"]) / wall["width_cm"] * size[0])
        bottom = round((slot["y_cm"] + slot["outer_frame"]["height_cm"]) / wall["height_cm"] * size[1])
        plane.paste(framed.resize((right - x, bottom - y), Image.Resampling.LANCZOS), (x, y))
        details[slot["slot_id"]] = png_bytes(framed)
        placements[slot["slot_id"]] = [(x, y), (right, y), (right, bottom), (x, bottom)]
    return plane, details, placements


def projected_layer(template, plane):
    size = (template["output"]["width_px"], template["output"]["height_px"])
    corners = [(0, 0), (plane.width, 0), (plane.width, plane.height), (0, plane.height)]
    quad = template["projection"]["quad"]
    backward = homography(quad, corners)
    transformed = plane.transform(size, Image.Transform.PERSPECTIVE, backward, Image.Resampling.BICUBIC)
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).polygon([tuple(point) for point in quad], fill=255)
    transformed.putalpha(ImageChops.multiply(transformed.getchannel("A"), mask))
    return transformed, homography(corners, quad)


def apply_shadow(canvas, layer, shadow):
    alpha = layer.getchannel("A").filter(ImageFilter.GaussianBlur(shadow["blur_px"]))
    alpha = alpha.point(lambda opacity: round(opacity * shadow["opacity"]))
    shade = Image.new("RGBA", layer.size, "black")
    shade.putalpha(alpha)
    canvas.alpha_composite(shade, (round(shadow["offset_x_px"]), round(shadow["offset_y_px"])))
    canvas.alpha_composite(layer)


def compose_wall(template, background, artworks):
    size = (template["output"]["width_px"], template["output"]["height_px"])
    canvas = Image.new("RGBA", size, "#ede9df")
    fitted = ImageOps.contain(decode_raster(background), size, Image.Resampling.LANCZOS)
    canvas.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    plane, details, placements = wall_plane(template, artworks)
    layer, forward = projected_layer(template, plane)
    apply_shadow(canvas, layer, template["finish"]["shadow"])
    geometry = {slot_id: [list(project_point(forward, point)) for point in corners]
                for slot_id, corners in placements.items()}
    return {"full": png_bytes(canvas.convert("RGB")), "details": details, "projected_slots": geometry,
            "plane_size": list(plane.size), "background_fit": {"width_px": fitted.width, "height_px": fitted.height,
            "x_px": (size[0] - fitted.width) // 2, "y_px": (size[1] - fitted.height) // 2}}
