from registry.core.base import RegistryComposite

from . import aws


class __KIND__(RegistryComposite):
    CLOUDS = {'aws': aws}
    OWNS_RESOURCES = True  # False for data-source (Lookup) XRDs
