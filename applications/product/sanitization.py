"""Safe display of historic rich-text product descriptions."""

import nh3
from django.utils.safestring import mark_safe


_DESCRIPTION_CLEANER = nh3.Cleaner(
    tags={'p', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'h2', 'h3', 'h4',
          'ul', 'ol', 'li', 'blockquote', 'a', 'table', 'thead', 'tbody',
          'tr', 'th', 'td', 'figure', 'figcaption', 'img', 'hr'},
    clean_content_tags={'script', 'style', 'iframe', 'object', 'svg', 'math'},
    attributes={'a': {'href', 'title'}, 'img': {'src', 'alt', 'title'},
                'th': {'colspan', 'rowspan'}, 'td': {'colspan', 'rowspan'}},
    url_schemes={'http', 'https', 'mailto'},
    link_rel='noopener noreferrer',
)


def sanitize_description(html):
    return mark_safe(_DESCRIPTION_CLEANER.clean(html or ''))
