"""Minimal one-decision-at-a-time questioning contract."""

from .gate import PlanningQuestion, next_question

DEFAULT_QUESTION_BUDGET = 5

__all__ = ["DEFAULT_QUESTION_BUDGET", "PlanningQuestion", "next_question"]
