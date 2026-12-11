"""Source-bound generative catalog; independent model composition is explicit."""

from .catalog import CatalogError, build_model_catalog, catalog_digest, validate_catalog

__all__ = ["CatalogError", "build_model_catalog", "catalog_digest", "validate_catalog"]
