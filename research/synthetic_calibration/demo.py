"""Deterministic generated detector frames and a separate stacking-edge example."""
import numpy as np

from .io import report_directory, write
from .models import optical_flat


def generate(folder):
    report_directory(folder)
    rng = np.random.default_rng(91)
    shape = (256, 320)
    y, x = np.ogrid[:shape[0], :shape[1]]
    mote = (78, 89, 12, 3, 0.28)
    flat = optical_flat(shape, scale=0.62, motes=[mote])
    bias = np.full(shape, 600.)
    dark = bias + 8 + 10*np.exp(-(shape[1]-1-x)/22)
    dark_flat = bias + 0.4
    for sub in range(11):
        field = np.full(shape, 2100.)
        for cy, cx in rng.uniform([8, 8], [248, 312], size=(32, 2)):
            field += 950*np.exp(-0.5*((y-cy)**2+(x-cx)**2)/2)
        folder.joinpath("lights").mkdir(parents=True, exist_ok=True)
        write(folder/"lights"/f"{sub:02}.npy", field*flat+dark+rng.normal(0, 2, shape))
    for name, frame in [("flats", 1700*flat+dark_flat), ("darks", dark),
                        ("darkflats", dark_flat), ("bias", bias)]:
        (folder/name).mkdir(exist_ok=True)
        write(folder/name/"master.npy", frame)
    field = 2100 + 1.6*x + 0.75*y + 0.0013*(x-175)**2 + rng.normal(0, 2, shape)
    for cy in range(24, 242, 33):
        for cx in range(24, 310, 43):
            sx = 1.45 + 1.45*abs(cx-160)/160
            field += 500*np.exp(-0.5*((y-cy)**2/1.45**2+(x-cx)**2/sx**2))
    field[(x < 10+y//18) | (y < 9) | (x > 308) | (y > 244)] = 0
    write(folder/"stack.npy", field)
