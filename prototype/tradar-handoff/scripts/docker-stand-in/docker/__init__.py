"""Stand-in for the Docker SDK (docker-py), which is not installed here. tradar imports it
when its package loads; `tradar sbom docker` and `tradar cve scan-sbom` run the syft and
grype programs and never call it, so anything that does call it fails loudly."""
from . import errors, models


class DockerClient:  # named only in tradar's type hints
    pass


def from_env(*args, **kwargs):
    raise errors.DockerException("Docker SDK stand-in: the real package is not installed")
