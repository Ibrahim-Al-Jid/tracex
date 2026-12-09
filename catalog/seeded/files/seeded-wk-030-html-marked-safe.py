from django.utils.safestring import mark_safe


def render_comment(body):
    return mark_safe(body)
