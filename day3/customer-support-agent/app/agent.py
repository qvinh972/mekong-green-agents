# ruff: noqa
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

"""ADK 2.0 graph workflow for shipping customer support."""

from collections.abc import Generator
from typing import Any, Literal

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.events.event import Event
from google.adk.models import Gemini
from google.adk.workflow import DEFAULT_ROUTE, START, Workflow
from google.genai import types
from pydantic import BaseModel, Field

from app.tools import SUPPORT_EMAIL_PLACEHOLDER, SUPPORTED_TOPICS, lookup_shipping_faq

MODEL = "gemini-4-hydrogen"

ShippingTopic = Literal["rates", "tracking", "delivery", "returns"]

# Fixed polite refusal returned by the deterministic off-topic node.
# PLACEHOLDER support email — replace with your company's real contact.
DECLINE_MESSAGE = (
    "Thanks for reaching out! I can only help with shipping questions—"
    "specifically rates, tracking, delivery times, and returns. Please let me "
    f"know if you have a question about any of those, or contact "
    f"{SUPPORT_EMAIL_PLACEHOLDER} for other inquiries."
)


class QueryClassification(BaseModel):
    """Structured classification of an incoming customer message."""

    is_shipping: bool = Field(
        description=(
            "True if any part of the message asks about shipping "
            "(rates, tracking, delivery, or returns), including lost/damaged "
            "packages, shipping-related refunds, or mixed queries."
        )
    )
    topics: list[ShippingTopic] = Field(
        default_factory=list,
        description="Matching shipping topics from: rates, tracking, delivery, returns.",
    )
    needs_escalation: bool = Field(
        default=False,
        description=(
            "True if the message involves lost or damaged packages, refund "
            "disputes, or personal/sensitive customer data."
        ),
    )
    has_off_topic_part: bool = Field(
        default=False,
        description="True if the message also includes unrelated non-shipping requests.",
    )
    shipping_question: str = Field(
        default="",
        description=(
            "The shipping portion of the customer's message, without repeating "
            "raw sensitive personal data (such as card numbers, SSNs, or passwords). "
            "Empty string when is_shipping is False."
        ),
    )
    off_topic_summary: str = Field(
        default="",
        description=(
            "Brief summary of any unrelated non-shipping request in a mixed query. "
            "Empty string when there is no off-topic part."
        ),
    )


class FaqReply(BaseModel):
    """Structured final response from the shipping FAQ agent."""

    answer: str = Field(
        description=(
            "Friendly, concise plain-text customer support reply. Use bullet "
            "points when answering multiple questions."
        )
    )


CLASSIFIER_INSTRUCTION = f"""You are a routing classifier for a shipping company's customer support.
Analyze the customer's message and populate the QueryClassification schema:
- Set `is_shipping=True` if ANY part of the message asks about shipping: rates, tracking, delivery times, or returns.
- Also set `is_shipping=True` and `needs_escalation=True` if the message involves lost or damaged packages, refund disputes, or personal/sensitive data (e.g., credit card numbers, SSNs, passwords, account/address changes) tied to shipping/orders.
- If the message contains ONLY unrelated requests (e.g., coding, weather, general trivia, or non-shipping topics), set `is_shipping=False` and leave `topics` and `shipping_question` empty.
- For mixed queries (part shipping, part unrelated), set `is_shipping=True`, `has_off_topic_part=True`, capture the shipping questions in `shipping_question`, and briefly summarize the unrelated part in `off_topic_summary`.
- List every matching topic in `topics` using only: {", ".join(SUPPORTED_TOPICS)}.
- Never copy raw sensitive personal data (credit card numbers, SSNs, passwords, bank numbers) into `shipping_question` or `off_topic_summary`; summarize safely instead.
"""

FAQ_INSTRUCTION = f"""You are a friendly, concise customer support representative for a shipping company.
This is a training prototype; the FAQ policy data provided in the prompt is placeholder sample data.

Instructions:
1. Answer using ONLY the FAQ policy data provided in the message. Never invent prices, delivery windows, tracking steps, or return rules.
2. Answer all shipping sub-questions in a single friendly, concise plain-text reply. Use bullet points when covering multiple questions. Do not include JSON formatting in the text.
3. If `has_off_topic_part` is true, answer the shipping part first and politely decline the unrelated request in the same reply.
4. If `needs_escalation` is true (lost or damaged packages, refund disputes, or personal/sensitive data), direct the customer to {SUPPORT_EMAIL_PLACEHOLDER} (placeholder) and never ask for, store, or repeat sensitive personal information.
5. If no FAQ entry matches the customer's question, list the supported topics ({", ".join(SUPPORTED_TOPICS)}) or direct the customer to {SUPPORT_EMAIL_PLACEHOLDER}.
"""


def _build_model() -> Gemini:
    return Gemini(
        model=MODEL,
        retry_options=types.HttpRetryOptions(attempts=3),
    )


def _coerce_classification(
    node_input: QueryClassification | dict[str, Any],
) -> QueryClassification:
    return (
        node_input
        if isinstance(node_input, QueryClassification)
        else QueryClassification.model_validate(node_input)
    )


def route_query(node_input: QueryClassification | dict[str, Any]) -> Event:
    """Routes the classified query to either FAQ lookup or polite decline."""
    classification = _coerce_classification(node_input)
    route = "shipping" if classification.is_shipping else "off_topic"
    return Event(output=classification.model_dump(), route=route)


def fetch_shipping_faq(node_input: QueryClassification | dict[str, Any]) -> str:
    """Looks up placeholder FAQ entries for all detected shipping topics."""
    classification = _coerce_classification(node_input)

    seen: set[str] = set()
    unique_topics: list[str] = []
    for topic in classification.topics:
        normalized = topic.strip().lower()
        if normalized not in seen:
            seen.add(normalized)
            unique_topics.append(normalized)

    topics_str = ", ".join(unique_topics) if unique_topics else "none"
    prompt_lines = [
        f"Customer shipping question: {classification.shipping_question or 'General shipping inquiry'}",
        f"Detected topics: {topics_str}",
        f"needs_escalation: {classification.needs_escalation}",
        f"has_off_topic_part: {classification.has_off_topic_part}",
    ]
    if classification.has_off_topic_part and classification.off_topic_summary:
        prompt_lines.append(
            f"Unrelated part to politely decline: {classification.off_topic_summary}"
        )

    prompt_lines.append("FAQ data (placeholder sample data):")
    if unique_topics:
        for topic in unique_topics:
            result = lookup_shipping_faq(topic)
            if result["status"] == "success":
                prompt_lines.append(f"- {topic}: {result['summary']}")
            else:
                prompt_lines.append(f"- {topic}: {result['message']}")
    else:
        prompt_lines.append(
            f"- No specific FAQ topic detected. Supported topics: {', '.join(SUPPORTED_TOPICS)}."
        )

    if classification.needs_escalation:
        prompt_lines.append(
            f"Escalation contact (placeholder): {SUPPORT_EMAIL_PLACEHOLDER}"
        )

    return "\n".join(prompt_lines)


def emit_reply(
    node_input: FaqReply | dict[str, Any],
) -> Generator[Event, None, None]:
    """Emits the FAQ agent's answer as both a user-facing model message and node output."""
    if isinstance(node_input, FaqReply):
        text = node_input.answer
    elif isinstance(node_input, dict):
        text = str(node_input.get("answer", ""))
    else:
        text = str(node_input)

    yield Event(
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=text)],
        )
    )
    yield Event(output=text)


def polite_decline(node_input: Any) -> Generator[Event, None, None]:
    """Emits the fixed polite decline message for off-topic queries."""
    del node_input
    yield Event(
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=DECLINE_MESSAGE)],
        )
    )
    yield Event(output=DECLINE_MESSAGE)


def build_workflow(
    *,
    classifier_node: Any = None,
    faq_node: Any = None,
    name: str = "customer_support_agent",
) -> Workflow:
    """Builds the customer support graph Workflow.

    Allows injecting stub classifier/FAQ nodes in unit tests without duplicating
    graph topology.
    """
    classifier = classifier_node or LlmAgent(
        name="classifier",
        model=_build_model(),
        instruction=CLASSIFIER_INSTRUCTION,
        output_schema=QueryClassification,
    )
    shipping_faq_agent = faq_node or LlmAgent(
        name="shipping_faq_agent",
        model=_build_model(),
        instruction=FAQ_INSTRUCTION,
        output_schema=FaqReply,
    )

    return Workflow(
        name=name,
        description=(
            "Classifies incoming customer queries as shipping-related "
            "(rates, tracking, delivery, returns) or off-topic, looks up "
            "shipping FAQ data in a deterministic node, answers with an FAQ "
            "agent, and declines off-topic queries."
        ),
        edges=[
            (
                START,
                classifier,
                route_query,
                {
                    "shipping": fetch_shipping_faq,
                    "off_topic": polite_decline,
                    DEFAULT_ROUTE: polite_decline,
                },
            ),
            (fetch_shipping_faq, shipping_faq_agent, emit_reply),
        ],
    )


# Keep root_agent name in sync with create_params.root_agent_name in
# agents-cli-manifest.yaml.
root_agent = build_workflow(name="customer_support_agent")

app = App(
    root_agent=root_agent,
    name="app",
)
