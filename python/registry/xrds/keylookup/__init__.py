from registry.core.base import RegistryComposite

from . import aws, gcp


class KeyLookup(RegistryComposite):
    CLOUDS = {'aws': aws, 'gcp': gcp}
    OWNS_RESOURCES = False
