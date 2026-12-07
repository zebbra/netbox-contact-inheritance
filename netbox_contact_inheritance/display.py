"""
Where the All Contacts panel shows: as a card on the detail page, as its own tab, both, or nowhere.

The plugin setting `display` is the default; each user can override it in their preferences.
"""
from django.conf import settings

from netbox.context import current_request

DISPLAY_CHOICES = ('card', 'tab', 'both', 'none')
PREFERENCE = 'plugins.netbox_contact_inheritance.display'


def display_mode(request=None):
    cfg = settings.PLUGINS_CONFIG.get('netbox_contact_inheritance', {})
    default = cfg.get('display', 'card')
    mode = default if default in DISPLAY_CHOICES else 'card'
    request = request or current_request.get()
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated and hasattr(user, 'config'):
        if (pref := user.config.get(PREFERENCE)) in DISPLAY_CHOICES:
            mode = pref
    return mode


def show_card(request=None):
    return display_mode(request) in ('card', 'both')


def show_tab(request=None):
    return display_mode(request) in ('tab', 'both')
