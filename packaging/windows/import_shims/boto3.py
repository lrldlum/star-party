"""Import stand-in. Host mode uses local files and never calls boto3.client."""


def client(*_args, **_kwargs):
    raise RuntimeError("boto3 is not installed; Star Party Host uses local storage")
