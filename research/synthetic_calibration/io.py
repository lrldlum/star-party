"""Local data adapters. Output FITS headers are built from scratch."""
from pathlib import Path

import numpy as np
from astropy.io import fits
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, maximum_filter


EXTENSIONS = {".fits", ".fit", ".fts", ".npy"}


def read(path):
    path = Path(path)
    if path.suffix.lower() == ".npy":
        return np.asarray(np.load(path, allow_pickle=False), dtype=float), {}
    data, header = fits.getdata(path, header=True)
    if data.ndim == 3:
        data = np.moveaxis(data, 0, -1)
        if data.shape[-1] == 1:
            data = data[..., 0]
    return data.astype(float), header


def write(path, image):
    path = Path(path)
    if path.suffix.lower() == ".npy":
        with path.open("xb") as output:
            np.save(output, image, allow_pickle=False)
        return
    data = np.moveaxis(image, -1, 0) if image.ndim == 3 else image
    fits.PrimaryHDU(np.asarray(data, dtype=np.float32)).writeto(path)


def report_directory(path):
    path.mkdir(parents=True, exist_ok=True)
    if any(path.iterdir()):
        raise ValueError("Use a fresh, empty output directory")
    return path


def frames(folder):
    if not folder.is_dir():
        return []
    return [read(p) for p in sorted(folder.iterdir()) if p.suffix.lower() in EXTENSIONS]


def luminance(data):
    return np.mean(data, axis=-1) if data.ndim == 3 else data


def star_mask(image):
    plane = luminance(image)
    finite = np.isfinite(plane)
    if not finite.any():
        return ~finite
    filled = np.where(finite, plane, np.nanmedian(plane[finite]))
    local = gaussian_filter(filled, 5)
    signal = filled-local
    sigma = 1.4826*np.median(np.abs(signal-np.median(signal)))
    stars = signal > max(4*sigma, np.finfo(float).eps)
    return ~finite | maximum_filter(stars, size=7)


def display(image, limits):
    low, high = limits
    data = np.clip((image-low)/max(high-low, 1e-12), 0, 1)
    data = np.uint8(np.nan_to_num(np.arcsinh(8*data)/np.arcsinh(8))*255)
    return Image.fromarray(data).convert("RGB")


def comparison(path, panels, *, limits=None, zoom=1):
    if limits is None:
        anchor = panels[0][1]
        pixels = anchor[np.isfinite(anchor)]
        limits = np.percentile(pixels, [1, 99.8]) if pixels.size else (0, 1)
    images = [display(image, limits) for _, image in panels]
    if zoom != 1:
        images = [im.resize((im.width*zoom, im.height*zoom), Image.Resampling.NEAREST)
                  for im in images]
    result = Image.new("RGB", (sum(im.width for im in images),
                              max(im.height for im in images)+22))
    draw = ImageDraw.Draw(result)
    x = 0
    for (name, _), im in zip(panels, images):
        result.paste(im, (x, 22))
        draw.text((x+2, 4), name, fill="white")
        x += im.width
    result.save(path)
