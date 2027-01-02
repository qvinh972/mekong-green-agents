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

"""Unit tests for shipping FAQ tools and deterministic workflow graph routing."""

from typing import Any

import pytest
from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.genai import types

from app.agent import (
    DECLINE_MESSAGE,
    FaqReply,
    QueryClassification,
    build_workflow,
    emit_reply,
    fetch_shipping_faq,
    polite_decline,
    root_agent,
    route_query,
)
from app.tools import SUPPORTED_TOPICS, lookup_shipping_faq


@pytest.mark.parametrize(
    ("topic", "expected_snippet"),
    [
        ("rates", "$5.99"),
        ("  RATES  ", "$12.99"),
        ("tracking", "tracking number"),
        ("Delivery", "3-5 business days"),
        ("returns", "30 days"),
    ],
)
def test_lookup_shipping_faq_valid_topics(topic: str, expected_snippet: str) -> None:
    result = lookup_shipping_faq(topic)
    assert result["status"] == "success"
    assert result["placeholder"] is True
    assert expected_snippet in result["summary"]


@pytest.mark.parametrize("bad_topic", ["", "   ", "\t\n"])
def test_lookup_shipping_faq_empty_input(bad_topic: str) -> None:
    result = lookup_shipping_faq(bad_topic)
    assert result["status"] == "error"
    assert result["error_type"] == "bad_input"
    assert result["supported_topics"] == list(SUPPORTED_TOPICS)
    assert result["placeholder"] is True


def test_lookup_shipping_faq_unknown_topic() -> None:
    result = lookup_shipping_faq("customs")
    assert result["status"] == "no_match"
    assert result["error_type"] == "unknown_topic"
    assert "customs" in result["message"]
    assert result["supported_topics"] == list(SUPPORTED_TOPICS)
    assert result["placeholder"] is True


def test_route_query_shipping() -> None:
    classification = QueryClassification(
        is_shipping=True,
        topics=["rates", "returns"],
        needs_escalation=True,
        has_off_topic_part=True,
        shipping_question="What are your rates and return policy?",
        off_topic_summary="Asked for a weather forecast",
    )
    event = route_query(classification)
    assert event.actions.route == "shipping"
    assert event.output["is_shipping"] is True
    assert event.output["topics"] == ["rates", "returns"]


def test_fetch_shipping_faq_populates_context_and_dedupes() -> None:
    classification = QueryClassification(
        is_shipping=True,
        topics=["rates", "returns", "rates"],
        needs_escalation=True,
        has_off_topic_part=True,
        shipping_question="What are your rates and return policy?",
        off_topic_summary="Asked for a weather forecast",
    )
    prompt = fetch_shipping_faq(classification)
    assert "What are your rates and return policy?" in prompt
    assert "rates, returns" in prompt
    assert "$5.99" in prompt
    assert "30 days" in prompt
    assert prompt.count("- rates:") == 1
    assert "needs_escalation: True" in prompt
    assert "support@example.com" in prompt
    assert "has_off_topic_part: True" in prompt
    assert "Asked for a weather forecast" in prompt


def test_fetch_shipping_faq_without_topics() -> None:
    classification = QueryClassification(
        is_shipping=True,
        topics=[],
        needs_escalation=True,
        shipping_question="My package is lost.",
    )
    prompt = fetch_shipping_faq(classification)
    assert "No specific FAQ topic detected." in prompt
    assert "support@example.com" in prompt


def test_route_query_off_topic() -> None:
    classification = QueryClassification(is_shipping=False)
    event = route_query(classification)
    assert event.actions.route == "off_topic"
    assert event.output["is_shipping"] is False


def test_emit_reply_yields_model_message_and_output() -> None:
    events = list(emit_reply(FaqReply(answer="Standard shipping is $5.99.")))
    assert len(events) == 2
    assert events[0].content is not None
    assert events[0].content.role == "model"
    assert events[0].content.parts[0].text == "Standard shipping is $5.99."
    assert events[1].output == "Standard shipping is $5.99."


def test_polite_decline_yields_fixed_message_and_output() -> None:
    events = list(polite_decline({"is_shipping": False}))
    assert len(events) == 2
    assert events[0].content is not None
    assert events[0].content.role == "model"
    assert events[0].content.parts[0].text == DECLINE_MESSAGE
    assert events[1].output == DECLINE_MESSAGE


def test_root_agent_name_and_graph_valid() -> None:
    assert root_agent.name == "customer_support_agent"


async def _run_stub_workflow(
    classification: dict[str, Any],
    faq_answer: str = "Stub FAQ reply.",
) -> list[Any]:
    faq_called = False

    def stub_classifier(node_input: Any) -> dict[str, Any]:
        del node_input
        return classification

    def stub_faq(node_input: str) -> dict[str, Any]:
        nonlocal faq_called
        faq_called = True
        assert "Customer shipping question:" in node_input
        assert "FAQ data (placeholder sample data):" in node_input
        assert "$12.99" in node_input
        return {"answer": faq_answer}

    wf = build_workflow(
        classifier_node=stub_classifier,
        faq_node=stub_faq,
        name="test_support_workflow",
    )
    runner = InMemoryRunner(app=App(name="test_app", root_agent=wf))
    session = await runner.session_service.create_session(
        app_name="test_app", user_id="u1"
    )
    events = [
        event
        async for event in runner.run_async(
            user_id="u1",
            session_id=session.id,
            new_message=types.Content(
                role="user", parts=[types.Part.from_text(text="test")]
            ),
        )
    ]
    return events, faq_called


@pytest.mark.asyncio
async def test_workflow_routes_shipping_to_faq_and_emits_reply() -> None:
    events, faq_called = await _run_stub_workflow(
        classification={
            "is_shipping": True,
            "topics": ["rates"],
            "needs_escalation": False,
            "has_off_topic_part": False,
            "shipping_question": "How much is express shipping?",
            "off_topic_summary": "",
        },
        faq_answer="Express shipping is $12.99.",
    )
    assert faq_called is True
    outputs = [e.output for e in events if e.output is not None]
    assert "Express shipping is $12.99." in outputs
    texts = [
        p.text
        for e in events
        if e.content and e.content.role == "model" and e.content.parts
        for p in e.content.parts
        if p.text
    ]
    assert "Express shipping is $12.99." in texts


@pytest.mark.asyncio
async def test_workflow_routes_off_topic_to_polite_decline() -> None:
    events, faq_called = await _run_stub_workflow(
        classification={
            "is_shipping": False,
            "topics": [],
            "needs_escalation": False,
            "has_off_topic_part": False,
            "shipping_question": "",
            "off_topic_summary": "",
        },
    )
    assert faq_called is False
    outputs = [e.output for e in events if e.output is not None]
    assert DECLINE_MESSAGE in outputs
    texts = [
        p.text
        for e in events
        if e.content and e.content.role == "model" and e.content.parts
        for p in e.content.parts
        if p.text
    ]
    assert DECLINE_MESSAGE in texts
