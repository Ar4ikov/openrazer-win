"""Single source of truth for the package version."""

__version__ = '1.8.0'

#: The upstream OpenRazer the device database and recipes came from: master at
#: this commit, which carries everything in the 3.12.4 release and newer devices.
UPSTREAM_VERSION = '3.12.4+d2ef627'

#: The full SHA of that commit, which ``UPSTREAM_VERSION`` ends with the first
#: seven characters of.  ``tools/check_generated.py`` regenerates the data from
#: exactly this commit, so a short hash that might one day turn ambiguous will
#: not do.
UPSTREAM_COMMIT = 'd2ef6275b0a4b8accc30df10993dd0c2ed7f26dd'
