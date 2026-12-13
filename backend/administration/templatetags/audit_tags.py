"""{% load audit_tags %}: plain names for audit codes, {{ a.ACTION_TYPE|action_label }} and
{{ a.ENTITY_TYPE|entity_label }}."""

from django import template

from administration.audit_display import action_label as _action_label
from administration.audit_display import entity_label as _entity_label

register = template.Library()


@register.filter
def action_label(code: str) -> str:
    return _action_label(code or "")


@register.filter
def entity_label(code: str) -> str:
    return _entity_label(code or "")
