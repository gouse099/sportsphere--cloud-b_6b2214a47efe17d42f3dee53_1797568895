"""Amazon SNS notification publisher with in-app notification persistence and audit log fallback."""

from __future__ import annotations

from typing import Any, Dict, Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from sportsphere.services.storage import BaseRepository


class SNSService:
    """Publishes real-time event, ticket, and admin alerts to Amazon SNS and records in-app notifications."""

    def __init__(
        self,
        repo: BaseRepository,
        topic_arn: Optional[str] = None,
        region_name: str = "us-east-1",
        endpoint_url: Optional[str] = None,
    ):
        self.repo = repo
        self.topic_arn = topic_arn
        self.region_name = region_name
        self.endpoint_url = endpoint_url
        self._client = None
        if self.topic_arn:
            self._client = boto3.client("sns", region_name=region_name, endpoint_url=endpoint_url)

    @property
    def is_aws_enabled(self) -> bool:
        return bool(self.topic_arn and self._client is not None)

    def status_info(self) -> Dict[str, Any]:
        return {
            "mode": "aws_sns" if self.is_aws_enabled else "local_simulation",
            "topic_arn": self.topic_arn or "Not configured (logging locally to AuditLogs)",
            "region": self.region_name,
        }

    def publish(
        self,
        subject: str,
        message: str,
        event_type: str,
        actor: str,
        metadata: Optional[Dict[str, Any]] = None,
        target_user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Publish an alert to Amazon SNS (when configured), store in-app notification, and record audit trail."""
        meta = dict(metadata or {})
        delivery_status = "simulated_local"
        message_id = None
        error_msg = None

        if self.is_aws_enabled:
            try:
                response = self._client.publish(
                    TopicArn=self.topic_arn,
                    Subject=subject[:100],
                    Message=message,
                    MessageAttributes={
                        "event_type": {
                            "DataType": "String",
                            "StringValue": event_type,
                        }
                    },
                )
                message_id = response.get("MessageId")
                delivery_status = "delivered_sns"
            except (BotoCoreError, ClientError) as exc:
                delivery_status = "sns_error_fallback"
                error_msg = str(exc)

        if target_user_id:
            self.repo.create_notification(
                {
                    "user_id": target_user_id,
                    "title": subject,
                    "message": message,
                    "event_type": event_type,
                    "delivery_status": delivery_status,
                    "metadata": meta,
                }
            )

        log_details = {
            "subject": subject,
            "message": message,
            "event_type": event_type,
            "delivery_status": delivery_status,
            "sns_topic_arn": self.topic_arn,
            "sns_message_id": message_id,
            "metadata": meta,
        }
        if error_msg:
            log_details["error"] = error_msg

        return self.repo.log_event(
            category="SNS_NOTIFICATION",
            action=event_type,
            actor=actor,
            details=log_details,
        )
