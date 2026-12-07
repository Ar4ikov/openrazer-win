"""Single source of truth for the package version."""

__version__ = '1.7.4'

#: The upstream OpenRazer the device database and recipes came from: master at
#: this commit, which carries everything in the 3.12.4 release and newer devices.
UPSTREAM_VERSION = '3.12.4+ea55c1b'

#: The full SHA of that commit, which ``UPSTREAM_VERSION`` ends with the first
#: seven characters of.  ``tools/check_generated.py`` regenerates the data from
#: exactly this commit, so a short hash that might one day turn ambiguous will
#: not do.
UPSTREAM_COMMIT = 'ea55c1b5bda0b4112fcef91dd38395675151af33'
