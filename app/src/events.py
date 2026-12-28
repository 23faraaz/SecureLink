"""Publish minimal SQS events for click analytics."""

from datetime import datetime, timezone
from functools import lru_cache
import json
import logging
import os
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_sqs():
    """Reuse one SQS client and bound retries on the redirect path."""
    return boto3.session.Session().client(
        "sqs",
        endpoint_url=os.getenv("SQS_ENDPOINT_URL") or None,
        config=Config(
            connect_timeout=1,
            read_timeout=1,
            retries={"mode": "standard", "total_max_attempts": 2},
        ),
    )


def publish_click_event(short_code: str):
    """Publish minimal analytics data while allowing redirects during an outage."""
    queue_url = os.getenv("SQS_QUEUE_URL")
    if not queue_url:
        return
    # The SDK retries this payload with the same ID so the worker can deduplicate it.
    event = {
        "event_id": str(uuid4()),
        "short_code": short_code,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    try:
        _get_sqs().send_message(QueueUrl=queue_url, MessageBody=json.dumps(event))
    except (BotoCoreError, ClientError, ValueError):
        logger.warning("Click event publication failed")
