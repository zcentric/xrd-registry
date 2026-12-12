from registry.core.base import RegistryComposite

from . import aws


class NetworkLookup(RegistryComposite):
    CLOUDS = {'aws': aws}
    OWNS_RESOURCES = False
