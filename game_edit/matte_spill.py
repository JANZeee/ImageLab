"""Recover a reserved magenta backing contribution on the boundary of a bound RGBA layer."""

from PIL import Image, ImageChops, ImageFilter, ImageOps

METHOD = "reserved_magenta_boundary_v1"


def _excess(image):
    r, g, b = image.convert("RGB").split()
    return ImageChops.subtract(ImageChops.darker(r, b), g)


def _erode(mask, radius):
    return ImageOps.expand(mask, radius, fill=0).filter(ImageFilter.MinFilter(2 * radius + 1)).crop(
        (radius, radius, mask.width + radius, mask.height + radius))


def candidate(layer, background):
    """Return the predicted patch, its allowed changes and an independent measurement band.

    Both a nearby neutral opaque interior and a lack of continuing purple interior
    are required. A thin feature with no identifiable interior is left alone.
    """
    alpha = layer.getchannel("A")
    radius = min(5, max(2, round(layer.height * .012)))
    support = alpha.point([0] + [255] * 255)
    interior = _erode(support, radius)
    band = ImageChops.subtract(support, interior)
    stable = ImageChops.multiply(interior, alpha.point([0] * 224 + [255] * 32))
    excess = _excess(layer)
    colored = excess.point([0] * 16 + [255] * 240)
    # Sample a little farther into the figure than the candidate band. This
    # protects purple cloth extending inward, even when its outside edge is soft.
    reach = 2 * (radius + 2) + 1
    purple_nearby = ImageChops.multiply(stable, colored).filter(ImageFilter.MaxFilter(reach))
    neutral_nearby = ImageChops.multiply(stable, excess.point([255] * 9 + [0] * 247)).filter(ImageFilter.MaxFilter(reach))
    eligible = ImageChops.multiply(ImageChops.subtract(band, purple_nearby), neutral_nearby)
    eligible = ImageChops.multiply(eligible, ImageChops.multiply(colored, background.getchannel("A")))
    eligible = eligible.point([0] * 255 + [255])
    # In the encoded PNG's channel space, remove an estimated fraction s of the
    # backing by adding alpha*s*(background-key) to the composited channels.
    # Keep a small chroma allowance for native body color; never alter the alpha.
    spill = ImageChops.multiply(alpha, excess.point([max(0, n - 8) for n in range(256)]))
    spill = ImageChops.multiply(spill, eligible)
    expected = Image.alpha_composite(background, layer)
    r, g, b, a = expected.split()
    br, bg, bb = background.convert("RGB").split()
    result = Image.merge("RGBA", (
        ImageChops.subtract(r, ImageChops.multiply(spill, ImageOps.invert(br))),
        ImageChops.add(g, ImageChops.multiply(spill, bg)),
        ImageChops.subtract(b, ImageChops.multiply(spill, ImageOps.invert(bb))), a,
    ))
    return result, eligible, band, radius


def displayed_key_pixels(image, band):
    """Count visibly magenta pixels in a fixed pixel band, independent of repair eligibility."""
    return ImageChops.multiply(_excess(image).point([0] * 24 + [255] * 232), band).histogram()[255]
