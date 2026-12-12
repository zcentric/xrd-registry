from registry.core.base import RegistryComposite

from . import aws


class Bucket(RegistryComposite):
    CLOUDS = {'aws': aws}
    OWNS_RESOURCES = True
