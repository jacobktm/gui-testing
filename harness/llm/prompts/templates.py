from __future__ import annotations

from .base import PromptTemplate

# For selecting from a list of options with a single word answer
SINGLE_WORD_CHOICE = PromptTemplate(
    template="Look at this screenshot of {context}. Which {item} is currently selected or highlighted? Answer with just a single word: {choices}.",
    required={"context", "item", "choices"},
)

# For settings panels with extra instructions
SETTINGS_SELECTION = PromptTemplate(
    template="Look at this screenshot of {app_name} {settings_section}. Which {item_type} is currently selected or highlighted? Answer with just one word: {choices}. {extra_instructions}",
    required={"app_name", "settings_section", "item_type", "choices", "extra_instructions"},
)

# For simple selections without "Look at this screenshot" preamble
SIMPLE_SELECTION = PromptTemplate(
    template="Which {item} is currently selected or highlighted? Answer with just a single word: {choices}. {extra_instructions}",
    required={"item", "choices", "extra_instructions"},
)

# For menus that mark the chosen entry with a marker glyph instead of a
# highlight.  "Selected or highlighted" is the wrong question for a GNOME
# system-menu list: nothing there is highlighted, the chosen row carries a
# bullet to its left, and the visible labels are not the words the CLI uses.
# Asking in the panel's own vocabulary is what makes the answer mean anything
# (see docs/testing.md, "When Two Signals Disagree").
MARKER_SELECTION = PromptTemplate(
    template=(
        "The {context} lists {item} options as: {labels}. "
        "The chosen one is marked with a bullet (\u2022) on the line to the left of its label. "
        "Nothing is highlighted, boxed or filled in, so use the bullet and nothing else. "
        "Answer with just a single word: {choices}."
    ),
    required={"context", "item", "labels", "choices"},
)
