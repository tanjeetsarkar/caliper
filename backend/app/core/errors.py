class CaliperError(Exception):
    """Base class for expected Caliper failures."""


class PolicyViolation(CaliperError):
    pass


class ModelValidationError(CaliperError):
    pass


class SemanticBundleUnavailable(CaliperError):
    pass


class UnsafeFanOutError(CaliperError):
    pass


class UnknownSemanticFieldError(CaliperError):
    pass
