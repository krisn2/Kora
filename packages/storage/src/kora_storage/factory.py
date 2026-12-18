"""StorageBundle factory supporting MongoDB+Redis or in-memory dev fallback."""

from typing import Any

from pymongo import AsyncMongoClient
from redis.asyncio import Redis
from kora_shared.config import Settings

from kora_storage.crypto import CredentialCipher
from kora_storage.memory.repos import create_memory_storage
from kora_storage.memory.state import (
    MemoryCallSessionStore,
    MemoryOneTimeTokenStore,
    MemoryRateLimiter,
    MemoryTtsAudioCache,
)
from kora_storage.mongo.repos import (
    MongoAdminRepository,
    MongoAgentRepository,
    MongoCallRepository,
    MongoComplianceRepository,
    MongoFeatureFlagRepository,
    MongoIntegrationRepository,
    MongoKnowledgeBaseRepository,
    MongoLeadRepository,
    MongoOnboardingRepository,
    MongoOrgRepository,
    MongoUserRepository,
    MongoWebhookOutboxRepository,
    MongoWorkflowRepository,
    create_mongo_client,
    ensure_mongo_indexes,
)
from kora_storage.protocols import StorageBundle
from kora_storage.redis_state.state import (
    RedisCallSessionStore,
    RedisOneTimeTokenStore,
    RedisRateLimiter,
    RedisTtsAudioCache,
)


class ManagedStorageBundle(StorageBundle):
    """StorageBundle with lifecycle hooks for MongoDB and Redis clients."""

    def __init__(
        self,
        *,
        mongo_client: AsyncMongoClient[dict[str, Any]] | None = None,
        mongo_db_name: str = "kora",
        redis_client: Redis | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.mongo_client = mongo_client
        self.mongo_db_name = mongo_db_name
        self.redis_client = redis_client

    async def ensure_indexes(self) -> None:
        if self.mongo_client is not None:
            await ensure_mongo_indexes(self.mongo_client[self.mongo_db_name])

    async def close(self) -> None:
        if self.redis_client is not None:
            await self.redis_client.aclose()
        if self.mongo_client is not None:
            await self.mongo_client.close()


def create_storage_bundle(settings: Settings) -> StorageBundle:
    """Build StorageBundle from settings (Mongo+Redis or Memory fallback)."""
    if settings.storage_backend == "memory":
        bundle = create_memory_storage(settings.credential_encryption_key)
        if settings.redis_url:
            redis_mem_client = Redis.from_url(settings.redis_url, decode_responses=False)
            bundle.sessions = RedisCallSessionStore(redis_mem_client)
            bundle.tts_cache = RedisTtsAudioCache(redis_mem_client)
            bundle.rate_limiter = RedisRateLimiter(redis_mem_client)
            bundle.test_call_tokens = RedisOneTimeTokenStore(redis_mem_client)
        return bundle

    mongo_client = create_mongo_client(settings.mongodb_uri)
    db = mongo_client[settings.mongodb_db]
    cipher = CredentialCipher(settings.credential_encryption_key)

    redis_client: Redis | None = None
    if settings.redis_url:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=False)
        sessions: Any = RedisCallSessionStore(redis_client)
        tts_cache: Any = RedisTtsAudioCache(redis_client)
        rate_limiter: Any = RedisRateLimiter(redis_client)
        test_call_tokens: Any = RedisOneTimeTokenStore(redis_client)
    else:
        sessions = MemoryCallSessionStore()
        tts_cache = MemoryTtsAudioCache()
        rate_limiter = MemoryRateLimiter()
        test_call_tokens = MemoryOneTimeTokenStore()

    return ManagedStorageBundle(
        mongo_client=mongo_client,
        mongo_db_name=settings.mongodb_db,
        redis_client=redis_client,
        users=MongoUserRepository(db),
        orgs=MongoOrgRepository(db),
        agents=MongoAgentRepository(db),
        calls=MongoCallRepository(db),
        compliance=MongoComplianceRepository(db),
        leads=MongoLeadRepository(db),
        knowledge_base=MongoKnowledgeBaseRepository(db),
        workflows=MongoWorkflowRepository(db),
        webhook_outbox=MongoWebhookOutboxRepository(db),
        integrations=MongoIntegrationRepository(db, cipher),
        feature_flags=MongoFeatureFlagRepository(db),
        onboarding=MongoOnboardingRepository(db),
        admin=MongoAdminRepository(db),
        sessions=sessions,
        tts_cache=tts_cache,
        rate_limiter=rate_limiter,
        test_call_tokens=test_call_tokens,
    )

