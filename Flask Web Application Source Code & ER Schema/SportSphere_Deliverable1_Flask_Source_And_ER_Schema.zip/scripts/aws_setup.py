"""Idempotent AWS provisioning script for SportSphere (Amazon DynamoDB tables + GSIs + Amazon SNS topic)."""

from __future__ import annotations

import argparse
import os
import sys

import boto3
from botocore.exceptions import ClientError


TABLE_SPECS = [
    {
        "TableName": "SportSphere_Users",
        "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "user_id", "AttributeType": "S"},
            {"AttributeName": "email", "AttributeType": "S"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "email-index",
                "KeySchema": [{"AttributeName": "email", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    },
    {
        "TableName": "SportSphere_Events",
        "KeySchema": [{"AttributeName": "event_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "event_id", "AttributeType": "S"},
            {"AttributeName": "sport", "AttributeType": "S"},
            {"AttributeName": "event_date", "AttributeType": "S"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "sport-date-index",
                "KeySchema": [
                    {"AttributeName": "sport", "KeyType": "HASH"},
                    {"AttributeName": "event_date", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    },
    {
        "TableName": "SportSphere_Tickets",
        "KeySchema": [{"AttributeName": "ticket_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "ticket_id", "AttributeType": "S"},
            {"AttributeName": "user_id", "AttributeType": "S"},
            {"AttributeName": "booked_at", "AttributeType": "S"},
            {"AttributeName": "ticket_code", "AttributeType": "S"},
            {"AttributeName": "verification_token", "AttributeType": "S"},
            {"AttributeName": "event_id", "AttributeType": "S"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "user_id-index",
                "KeySchema": [
                    {"AttributeName": "user_id", "KeyType": "HASH"},
                    {"AttributeName": "booked_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "ticket_code-index",
                "KeySchema": [{"AttributeName": "ticket_code", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "verification_token-index",
                "KeySchema": [{"AttributeName": "verification_token", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "event_id-index",
                "KeySchema": [{"AttributeName": "event_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    },
    {
        "TableName": "SportSphere_Payments",
        "KeySchema": [{"AttributeName": "payment_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "payment_id", "AttributeType": "S"},
            {"AttributeName": "razorpay_order_id", "AttributeType": "S"},
            {"AttributeName": "user_id", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "S"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "razorpay_order_id-index",
                "KeySchema": [{"AttributeName": "razorpay_order_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": "user_id-index",
                "KeySchema": [
                    {"AttributeName": "user_id", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    },
    {
        "TableName": "SportSphere_Notifications",
        "KeySchema": [{"AttributeName": "notification_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [
            {"AttributeName": "notification_id", "AttributeType": "S"},
            {"AttributeName": "user_id", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "S"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "user_id-index",
                "KeySchema": [
                    {"AttributeName": "user_id", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    },
    {
        "TableName": "SportSphere_AuditLogs",
        "KeySchema": [{"AttributeName": "log_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [{"AttributeName": "log_id", "AttributeType": "S"}],
    },
]


def ensure_tables(region: str, endpoint_url: str | None = None) -> None:
    client = boto3.client("dynamodb", region_name=region, endpoint_url=endpoint_url)
    existing = set(client.list_tables().get("TableNames", []))

    for spec in TABLE_SPECS:
        table_name = spec["TableName"]
        if table_name in existing:
            print(f"[OK] DynamoDB table already exists: {table_name}")
            continue

        print(f"[+] Creating DynamoDB table: {table_name}...")
        create_kwargs = {
            "TableName": table_name,
            "KeySchema": spec["KeySchema"],
            "AttributeDefinitions": spec["AttributeDefinitions"],
            "BillingMode": "PAY_PER_REQUEST",
        }
        if "GlobalSecondaryIndexes" in spec:
            create_kwargs["GlobalSecondaryIndexes"] = spec["GlobalSecondaryIndexes"]

        client.create_table(**create_kwargs)
        waiter = client.get_waiter("table_exists")
        waiter.wait(TableName=table_name)
        print(f"[OK] Created and active: {table_name}")


def ensure_sns_topic(region: str, topic_name: str, endpoint_url: str | None = None) -> str:
    sns = boto3.client("sns", region_name=region, endpoint_url=endpoint_url)
    resp = sns.create_topic(Name=topic_name)
    arn = resp["TopicArn"]
    print(f"[OK] SNS Topic ready: {arn}")
    return arn


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision AWS DynamoDB tables and SNS topic for SportSphere.")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--endpoint-url", default=os.environ.get("DYNAMODB_ENDPOINT_URL") or None)
    parser.add_argument("--topic-name", default="SportSphere-Notifications")
    args = parser.parse_args()

    try:
        ensure_tables(args.region, args.endpoint_url)
        arn = ensure_sns_topic(args.region, args.topic_name, args.endpoint_url)
    except ClientError as exc:
        print(f"[ERROR] AWS setup failed: {exc}", file=sys.stderr)
        return 1

    print("\nAdd these to your EC2 .env file:")
    print("USE_AWS=true")
    print(f"AWS_REGION={args.region}")
    print(f"SNS_TOPIC_ARN={arn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
