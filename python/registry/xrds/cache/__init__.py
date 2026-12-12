from registry.core.base import RegistryComposite

from . import aws, common, gcp


class Cache(RegistryComposite):
    CLOUDS = {'aws': aws, 'gcp': gcp}
    COMMON = common
    OWNS_RESOURCES = True
