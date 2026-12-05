"""Validated definitions for scheduled Telegram bot messages."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from services.media_workflows.config import BotUsername, ConfigSection
from services.media_workflows.stores.schedules import CronSchedule

TaskName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
CommandText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]


class TelegramCommandDefinition(ConfigSection):
    name: TaskName
    bot_username: BotUsername
    command: CommandText
    cron: str
    timezone: str = "Asia/Shanghai"
    enabled: bool = True
    timeout: Annotated[int, Field(ge=10, le=300)] = 60
    retry_count: Annotated[int, Field(ge=0, le=3)] = 0
    retry_delay: Annotated[int, Field(ge=10, le=120)] = 30
    notify_enabled: bool = True

    @model_validator(mode="after")
    def valid_cron(self) -> Self:
        CronSchedule(self.cron, self.timezone)
        return self


class TelegramCommandResolution(ConfigSection):
    expected_revision: Annotated[int, Field(ge=1)]
    resolution: Literal["reply_received", "sent_without_reply", "not_sent"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    sent_message_id: Annotated[int, Field(gt=0)] | None = None
    response_received: Annotated[str, StringConstraints(max_length=4096)] | None = None

    @model_validator(mode="after")
    def require_evidence(self) -> Self:
        if (self.resolution == "not_sent") != (self.sent_message_id is None):
            raise ValueError("已发送的结果须提供消息 ID，未发送的结果须省略消息 ID")
        if self.resolution != "reply_received" and self.response_received is not None:
            raise ValueError("仅收到回复的结果可以填写回复内容")
        return self
