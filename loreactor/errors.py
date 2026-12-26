"""Stable error codes for both Python and CLI callers."""


class LoreactorError(Exception):
    def __init__(self, code, **details):
        self.code = code
        self.details = details
        super().__init__(code)

    def as_dict(self):
        return {"code": self.code, **self.details}
