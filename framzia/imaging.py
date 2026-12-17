import math

from PIL import Image, ImageDraw, ImageOps

TEMPLATE_VERSION = "neutral-wall-v1"


def artwork_image(path):
    with Image.open(path) as source:
        upright = ImageOps.exif_transpose(source).convert("RGBA")
    background = Image.new("RGBA", upright.size, "white")
    background.alpha_composite(upright)
    return background.convert("RGB")


def contact_sheets(batch_path, inventory, destination):
    for offset in range(0, len(inventory), 20):
        page = inventory[offset:offset + 20]
        canvas = Image.new("RGB", (1200, math.ceil(len(page) / 4) * 290), "#f4f1eb")
        drawing = ImageDraw.Draw(canvas)
        for index, artwork in enumerate(page):
            tile = ImageOps.contain(artwork_image(batch_path / artwork["filename"]), (270, 240))
            left, top = (index % 4) * 300, (index // 4) * 290
            canvas.paste(tile, (left + (300 - tile.width) // 2, top + 5))
            drawing.text((left + 10, top + 250), artwork["artwork_id"], fill="black")
        canvas.save(destination / f"contact-{offset // 20 + 1:02d}.jpg", quality=90)


def frame_image(path, dimensions):
    width, height = dimensions
    artwork = artwork_image(path)
    framed = Image.new("RGB", (width + 36, height + 36), "#272521")
    drawing = ImageDraw.Draw(framed)
    drawing.rectangle((8, 8, width + 27, height + 27), fill="#fffdf7")
    fitted = ImageOps.contain(artwork, (width, height))
    framed.paste(fitted, (18 + (width - fitted.width) // 2, 18 + (height - fitted.height) // 2))
    return framed


def arrangement(batch_path, inventory, proposal):
    lookup = {artwork["artwork_id"]: artwork for artwork in inventory}
    pieces = proposal["pieces"]
    scale = min(13, (2300 - 36 * len(pieces)) / (sum(piece["width_cm"] for piece in pieces) + proposal["spacing_cm"] * (len(pieces) - 1)),
                750 / max(piece["height_cm"] for piece in pieces))
    frames = [frame_image(batch_path / lookup[piece["artwork_id"]]["filename"],
                          (round(piece["width_cm"] * scale), round(piece["height_cm"] * scale)))
              for piece in pieces]
    spacing = round(proposal["spacing_cm"] * scale)
    total_width = sum(frame.width for frame in frames) + spacing * (len(frames) - 1)
    if total_width > 2320:
        raise ValueError("Arrangement exceeds template width; reduce spacing or use another layout.")
    canvas = Image.new("RGB", (2400, 1400), "#f0ede6")
    drawing = ImageDraw.Draw(canvas)
    drawing.rectangle((0, 1190, 2400, 1400), fill="#c8b69e")
    drawing.line((0, 1190, 2400, 1190), fill="#ded7ca", width=12)
    left = (2400 - total_width) // 2
    for frame in frames:
        top = 650 - frame.height // 2
        drawing.rectangle((left + 9, top + 10, left + frame.width + 9, top + frame.height + 10), fill="#d2ccc1")
        canvas.paste(frame, (left, top))
        left += frame.width + spacing
    drawing.text((40, 1320), "Framzia | Front-facing wall visualization | " + proposal["set_id"], fill="#403a33")
    return canvas


def review_board(batch_path, inventory, proposal):
    lookup = {artwork["artwork_id"]: artwork for artwork in inventory}
    canvas = Image.new("RGB", (len(proposal["pieces"]) * 360, 500), "#f4f1eb")
    drawing = ImageDraw.Draw(canvas)
    for index, piece in enumerate(proposal["pieces"]):
        artwork = artwork_image(batch_path / lookup[piece["artwork_id"]]["filename"])
        fitted = ImageOps.contain(artwork, (330, 390))
        canvas.paste(fitted, (index * 360 + (360 - fitted.width) // 2, 20 + (390 - fitted.height) // 2))
        drawing.text((index * 360 + 15, 425), piece["artwork_id"], fill="black")
        drawing.text((index * 360 + 15, 450), f"{piece['width_cm']} x {piece['height_cm']} cm (proposed)", fill="black")
    return canvas
