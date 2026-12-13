from registry.core.base import RegistryComposite

from . import aws, common, gcp


class Certificate(RegistryComposite):
    CLOUDS = {'aws': aws, 'gcp': gcp}
    OWNS_RESOURCES = True
    COMMON = common
