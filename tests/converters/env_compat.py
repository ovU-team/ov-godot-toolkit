"""Environment variables the converter tests read, with the retired names still accepted (UNB-209).

Protects: a test run that still sets a retired variable keeps selecting the same fixtures, with one warning per
variable on standard error, until the old names are dropped.
Truth: the retired names are the ones in the ovU lane guide before UNB-209; the replacements are the ones UNB-209 names.
"""
import os
import sys

# New name -> retired names read when the new one is unset.
RETIRED_NAMES = {
    "OVU_TERRAIN_FIXTURES": ("SLI007_FIXTURES",),
    "OVU_ASSET_FIXTURES": ("SLI008_FIXTURES",),
    "OVU_WORLD_PACKAGE_FIXTURES": ("SLI005_FIXTURES",),
    "OVU_WORLD_PACKAGE_GENERATED": ("SLI005_GENERATED",),
    "OVU_CONSUMER_PROJECT_ROOT": ("SLI008_PROJECT_ROOT", "SLI007_PROJECT_ROOT", "SLI009_PROJECT_ROOT"),
}
_warned: set = set()


def env_value(name: str):
    """Value of `name`, else of the first set retired name (warning once), else None."""
    value = os.environ.get(name)
    if value:
        return value
    for old in RETIRED_NAMES.get(name, ()):
        value = os.environ.get(old)
        if value:
            if old not in _warned:
                _warned.add(old)
                print(f"warning: {old} is retired; set {name} instead", file=sys.stderr)
            return value
    return None
