from registry.core.base import RegistryComposite

from . import aws, guardrails


class __KIND__(RegistryComposite):
    CLOUDS = {'aws': aws}
    GUARDRAILS = guardrails.GUARDRAILS
    OWNS_RESOURCES = True  # False for data-source (Lookup) XRDs
