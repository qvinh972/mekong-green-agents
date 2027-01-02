# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Local shipping FAQ tools for the customer support training prototype."""

from typing import Any

# PLACEHOLDER SAMPLE DATA — replace with real company shipping policies.
SUPPORT_EMAIL_PLACEHOLDER = "support@example.com"

SHIPPING_FAQ: dict[str, dict[str, Any]] = {
    "rates": {
        "summary": "Standard shipping is $5.99, express shipping is $12.99, and standard shipping is free on orders over $50.",
        "details": {
            "standard": "$5.99",
            "express": "$12.99",
            "free_standard_threshold": "Orders over $50",
        },
        "placeholder": True,
    },
    "tracking": {
        "summary": "To track an order, enter your tracking number on our website's tracking page.",
        "details": {
            "how_to_track": "Enter the tracking number on our website's tracking page.",
        },
        "placeholder": True,
    },
    "delivery": {
        "summary": "Standard delivery takes 3-5 business days, and express delivery takes 1-2 business days.",
        "details": {
            "standard": "3-5 business days",
            "express": "1-2 business days",
        },
        "placeholder": True,
    },
    "returns": {
        "summary": "Returns are free within 30 days as long as the item is in its original condition.",
        "details": {
            "window": "30 days",
            "cost": "Free",
            "condition": "Original condition",
        },
        "placeholder": True,
    },
}

SUPPORTED_TOPICS: tuple[str, ...] = tuple(SHIPPING_FAQ.keys())


def lookup_shipping_faq(topic: str) -> dict[str, Any]:
    """Looks up placeholder shipping FAQ policy information for a given topic.

    Supported topics are: rates, tracking, delivery, and returns.

    Args:
        topic: The shipping topic to retrieve FAQ information for.

    Returns:
        A dictionary containing the lookup status, FAQ details when found, or
        a structured error message when the input is empty or unsupported.
    """
    if not isinstance(topic, str) or not topic.strip():
        return {
            "status": "error",
            "error_type": "bad_input",
            "message": (
                "Topic is empty. Provide one of: "
                f"{', '.join(SUPPORTED_TOPICS)}."
            ),
            "supported_topics": list(SUPPORTED_TOPICS),
            "placeholder": True,
        }

    normalized = topic.strip().lower()
    entry = SHIPPING_FAQ.get(normalized)
    if entry is None:
        return {
            "status": "no_match",
            "error_type": "unknown_topic",
            "message": (
                f"No FAQ entry for '{normalized}'. Supported topics: "
                f"{', '.join(SUPPORTED_TOPICS)}."
            ),
            "supported_topics": list(SUPPORTED_TOPICS),
            "placeholder": True,
        }

    return {
        "status": "success",
        "topic": normalized,
        "summary": entry["summary"],
        "details": entry["details"],
        "support_email": SUPPORT_EMAIL_PLACEHOLDER,
        "placeholder": True,
    }
