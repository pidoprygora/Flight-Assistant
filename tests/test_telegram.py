"""Tests for Telegram client and utilities."""

import sys
sys.path.insert(0, 'src')

from telegram import (
    create_pagination_keyboard,
    parse_update,
    validate_webhook_secret,
)


class TestValidateWebhookSecret:
    def test_valid_secret(self):
        headers = {"x-telegram-bot-api-secret-token": "mysecret123"}
        assert validate_webhook_secret(headers, "mysecret123") is True

    def test_invalid_secret(self):
        headers = {"x-telegram-bot-api-secret-token": "wrongsecret"}
        assert validate_webhook_secret(headers, "mysecret123") is False

    def test_missing_header(self):
        headers = {}
        assert validate_webhook_secret(headers, "mysecret123") is False


class TestParseUpdate:
    def test_parse_message_update(self):
        body = {
            "update_id": 123456789,
            "message": {
                "message_id": 100,
                "from": {
                    "id": 12345678,
                    "first_name": "John",
                    "username": "johndoe",
                },
                "chat": {
                    "id": 12345678,
                    "type": "private",
                },
                "text": "flights from Berlin to Rome",
            }
        }
        
        result = parse_update(body)
        
        assert result["update_id"] == 123456789
        assert result["type"] == "message"
        assert result["chat_id"] == 12345678
        assert result["message_id"] == 100
        assert result["text"] == "flights from Berlin to Rome"
        assert result["from_user"]["first_name"] == "John"

    def test_parse_callback_query_update(self):
        body = {
            "update_id": 123456790,
            "callback_query": {
                "id": "callback123",
                "from": {
                    "id": 12345678,
                    "first_name": "John",
                },
                "message": {
                    "message_id": 101,
                    "chat": {
                        "id": 12345678,
                        "type": "private",
                    },
                },
                "data": "p:n|s:session123",
            }
        }
        
        result = parse_update(body)
        
        assert result["update_id"] == 123456790
        assert result["type"] == "callback_query"
        assert result["callback_query_id"] == "callback123"
        assert result["callback_data"] == "p:n|s:session123"
        assert result["chat_id"] == 12345678
        assert result["message_id"] == 101

    def test_parse_unknown_update(self):
        body = {
            "update_id": 123456791,
        }
        
        result = parse_update(body)
        
        assert result["update_id"] == 123456791
        assert result["type"] is None


class TestCreatePaginationKeyboard:
    def test_first_page(self):
        keyboard = create_pagination_keyboard(
            session_id="session123",
            current_page=1,
            total_pages=5,
        )
        
        buttons = keyboard["inline_keyboard"][0]
        assert len(buttons) == 3
        
        assert buttons[0]["text"] == "◀️"
        assert buttons[1]["text"] == "📄 1/5"
        assert "Next" in buttons[2]["text"]

    def test_middle_page(self):
        keyboard = create_pagination_keyboard(
            session_id="session123",
            current_page=3,
            total_pages=5,
        )
        
        buttons = keyboard["inline_keyboard"][0]
        
        assert "Prev" in buttons[0]["text"]
        assert buttons[1]["text"] == "📄 3/5"
        assert "Next" in buttons[2]["text"]

    def test_last_page(self):
        keyboard = create_pagination_keyboard(
            session_id="session123",
            current_page=5,
            total_pages=5,
        )
        
        buttons = keyboard["inline_keyboard"][0]
        
        assert "Prev" in buttons[0]["text"]
        assert buttons[1]["text"] == "📄 5/5"
        assert buttons[2]["text"] == "▶️"

    def test_single_page(self):
        keyboard = create_pagination_keyboard(
            session_id="session123",
            current_page=1,
            total_pages=1,
        )
        
        buttons = keyboard["inline_keyboard"][0]
        
        assert buttons[0]["text"] == "◀️"
        assert buttons[1]["text"] == "📄 1/1"
        assert buttons[2]["text"] == "▶️"

    def test_callback_data_format(self):
        keyboard = create_pagination_keyboard(
            session_id="abc123",
            current_page=2,
            total_pages=3,
        )
        
        buttons = keyboard["inline_keyboard"][0]
        
        assert "p:" in buttons[0]["callback_data"]
        assert "|s:" in buttons[0]["callback_data"]
        assert len(buttons[0]["callback_data"].encode('utf-8')) < 64
