class DomainError(Exception):
    def __init__(self, status_code, code, message, details=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def not_found():
    return DomainError(404, "NOT_FOUND", "Объект не найден или недоступен.")


def forbidden(message="Действие недоступно для вашей роли."):
    return DomainError(403, "FORBIDDEN", message)


def validation(message):
    return DomainError(422, "VALIDATION_ERROR", message)
