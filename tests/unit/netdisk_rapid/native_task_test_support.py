from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore


class FailSecondNativeChildStore(AsyncInMemoryNetdiskRapidStore):
    def __init__(self) -> None:
        super().__init__()
        self.created_task_count = 0
        self.batch_secret_ref: str | None = None

    async def create_batch(self, record):
        self.batch_secret_ref = record.source_secret_ref
        return await super().create_batch(record)

    async def create_task(self, record):
        self.created_task_count += 1
        if self.created_task_count == 2:
            raise RuntimeError("native child write failed password=multi-pw")
        return await super().create_task(record)
