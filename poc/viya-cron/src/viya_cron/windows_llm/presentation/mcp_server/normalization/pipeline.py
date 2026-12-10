"""Adapt a fetched table, then normalize its source-neutral values."""

from .protocols import Encoder, FetchMapper, Policy, RecordsNormalizer
from .types import Records


class NormalizationPipeline[FetchInput]:
    def __init__(
        self,
        *,
        mapper: FetchMapper[FetchInput],
        normalizer: RecordsNormalizer,
        policy: Policy,
        encoder: Encoder,
    ) -> None:
        self._mapper = mapper
        self._normalizer = normalizer
        self._policy = policy
        self._encoder = encoder

    def normalize(self, fetched: FetchInput) -> Records:
        table = self._mapper.map(fetched)
        return self._normalizer.normalize(table, policy=self._policy, encoder=self._encoder)
