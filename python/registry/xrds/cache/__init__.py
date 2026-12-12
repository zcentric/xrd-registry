from registry.core.base import RegistryComposite

from . import aws


class Cache(RegistryComposite):
    CLOUDS = {'aws': aws}
    OWNS_RESOURCES = True
