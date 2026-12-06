"""Clear-sky forecast for a party site: weather, seeing, and a go/no-go score.

Open-Meteo supplies the hourly weather. 7Timer!'s ASTRO product supplies seeing,
transparency and lifted index. Moon, twilight and target altitude are computed
locally with astropy (no ephemeris download). See docs/sky_data_licenses.md.
"""
