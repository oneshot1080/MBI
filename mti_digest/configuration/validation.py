"""Configuration error types."""

from mti_digest.errors import ConfigError


class ConfigSchemaError(ConfigError):
    """The TOML document has an unsupported shape or key."""


class ConfigValueError(ConfigError):
    """A typed configuration value is invalid."""


SchemaValidationError = ConfigSchemaError
SemanticValidationError = ConfigValueError
