class NotFoundError(Exception):
    pass


class DuplicateError(Exception):
    pass


class DataError(Exception):
    pass


class ConflictError(Exception):
    pass


class ServiceBusyError(Exception):
    """Temporary capacity limit. The request can be retried unchanged."""


class Defect(Exception):
    pass
