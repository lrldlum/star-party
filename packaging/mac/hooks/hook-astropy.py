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
    "astropy.io.fits.hdu.hdulist",
    "astropy.io.fits.hdu.image",
    "astropy.io.fits.hdu.table",
    "astropy.utils.data",
]
datas = collect_data_files("astropy.io", includes=["**/*"])
excludedimports = ["astropy.visualization", "matplotlib", "pytest"]
