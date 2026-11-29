# PyInstaller hook. Replaces the contrib hook, which imports every astropy
# submodule. astropy.visualization.wcsaxes calls pytest.importorskip("matplotlib")
# and that skip is a BaseException, so the stock hook aborts the Mac build.
from PyInstaller.utils.hooks import collect_data_files

hiddenimports = [
    "astropy.io.fits",
    "astropy.io.fits.column",
    "astropy.io.fits.connect",
    "astropy.io.fits.convenience",
    "astropy.io.fits.fitstime",
    "astropy.io.fits.hdu.base",
    "astropy.io.fits.hdu.compressed",
    "astropy.io.fits.hdu.hdulist",
    "astropy.io.fits.hdu.image",
    "astropy.io.fits.hdu.table",
    "astropy.config",
    "astropy.units",
    "astropy.utils",
    "astropy.utils.data",
    "astropy.utils.iers",
]
# Package data (astropy.cfg and the FITS helpers). Skip visualization so the
# matplotlib skip inside that package is never imported.
datas = collect_data_files(
    "astropy",
    excludes=["**/visualization/**", "**/tests/**"],
)
excludedimports = ["astropy.visualization", "matplotlib", "pytest"]
