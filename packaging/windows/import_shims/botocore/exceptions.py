"""Import stand-in for botocore.exceptions.ClientError."""


class ClientError(Exception):
    def __init__(self, response=None, operation_name: str = "") -> None:
        self.response = response or {}
        super().__init__(operation_name)
