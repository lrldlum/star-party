"""Import stand-in for botocore.client.Config."""


class Config:
    def __init__(self, *_args, **_kwargs) -> None:
        return None
