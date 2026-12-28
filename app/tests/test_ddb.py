"""Use a DynamoDB stub to check conditional writes without an AWS account."""

from unittest.mock import Mock

import boto3
from botocore.exceptions import ClientError

from app.src import db


def test_dynamodb_collision_and_resubmission_preserve_items(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "urls")
    fake_table = Mock()
    session = Mock()
    session.resource.return_value.Table.return_value = fake_table
    monkeypatch.setattr(boto3.session, "Session", lambda: session)
    items = {}

    def put_item(Item, ConditionExpression):
        assert ConditionExpression == "attribute_not_exists(id)"
        if Item["id"] in items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        items[Item["id"]] = Item

    def get_item(Key, ConsistentRead):
        assert ConsistentRead
        return {"Item": items[Key["id"]]}

    fake_table.put_item.side_effect = put_item
    fake_table.get_item.side_effect = get_item
    backend = db._init_dynamodb()
    original = backend["create"]("https://example.com")
    items[original] = {"id": original, "url": "https://old.example", "clicks": 17}
    alternative = backend["create"]("https://example.com")
    assert alternative != original
    items[alternative]["clicks"] = 3
    assert backend["create"]("https://example.com") == alternative
    assert items[original]["clicks"] == 17
    assert items[alternative]["clicks"] == 3
