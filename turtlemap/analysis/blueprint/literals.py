import json

from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.code_shapes import is_literal_expression
from turtlemap.analysis.blueprint.text import LITERAL_LIMIT, shorten
from turtlemap.languages.language import Language


def literal_text(expression: m.Expr, language: Language) -> str | None:
    if not is_literal_expression(expression):
        return None
    text = language.text(expression)
    if not isinstance(expression, m.Literal):
        return text if len(text) <= LITERAL_LIMIT else None
    if isinstance(expression.value, str):
        text = json.dumps(expression.value, ensure_ascii=False)
    elif expression.value is Ellipsis:
        text = "..."
    return shorten(text, LITERAL_LIMIT)
