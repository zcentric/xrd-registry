from registry.core.base import RegistryComposite

from . import aws, common


class Bucket(RegistryComposite):
    CLOUDS = {'aws': aws}
    OWNS_RESOURCES = True
    COMMON = common
