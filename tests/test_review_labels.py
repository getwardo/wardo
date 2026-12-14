"""The morning review shows its suggested action as words, never as the model's raw value ("follow_up")."""
from typing import get_args

from assistant.features.review import action_label
from assistant.llm.schemas import TopicReview


def test_every_action_has_a_label():
    actions = get_args(TopicReview.model_fields["action"].annotation)
    assert actions  # the Literal is read, not an empty tuple
    for a in actions:
        label = action_label(a)
        assert label and label != a and "_" not in label, a


def test_examples():
    assert action_label("follow_up") == "send a reminder"
    assert action_label("close") == "close it"
