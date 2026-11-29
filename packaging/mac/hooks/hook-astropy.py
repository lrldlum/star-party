# PyInstaller hook. Replaces the contrib hook, which imports every astropy
# submodule. astropy.visualization.wcsaxes calls pytest.importorskip("matplotlib")
# and that skip is a BaseException, so the stock hook aborts the Mac build.
# constants and units are imported by name (codata2022, iau2015, ...), so they
# are collected explicitly. visualization is not.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hiddenimports = []
for _package in (
    "astropy.constants",
    "astropy.units",
    "astropy.utils",
    "astropy.io.fits",
    "astropy.config",
):
    hiddenimports += collect_submodules(_package)

datas = collect_data_files(
    "astropy",
    excludes=["**/visualization/**", "**/tests/**"],
)
# The unit parser opens generic_parsetab.py from disk (ply), not as an import.
datas += collect_data_files("astropy.units.format", include_py_files=True)
excludedimports = ["astropy.visualization", "matplotlib", "pytest"]
