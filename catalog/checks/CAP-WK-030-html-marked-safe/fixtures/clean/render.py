from django.utils.html import escape


def render_comment(body):
    return escape(body)
